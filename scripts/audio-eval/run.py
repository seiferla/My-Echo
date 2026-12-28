"""Filters every clip, computes the measures and writes the report.

Usage: python run.py [--speakers N] [--workers N] [--timing]
Results per clip are cached in ~/.cache/myecho-audio-eval/work: a second run only does what is missing.
Delete that folder after a change to the filters or measures.
"""
import os

os.environ["HF_HUB_OFFLINE"] = "1"  # models come from local files only
os.environ["OMP_NUM_THREADS"] = "1"  # one thread per worker process

import argparse  # noqa: E402
import json  # noqa: E402
import logging  # noqa: E402
import time  # noqa: E402
from concurrent.futures import ProcessPoolExecutor, as_completed  # noqa: E402

import numpy as np  # noqa: E402

import data  # noqa: E402
import filters  # noqa: E402

WORK = data.WORK
_models = {}
_references = {}  # per worker process: one entry per clip


def models() -> dict:
    if not _models:
        import torch

        import metrics

        torch.set_num_threads(1)
        _models.update(speaker=metrics.Speaker(), dnsmos=metrics.Dnsmos(), whisper=metrics.Recogniser())
    return _models


def save(path, value) -> None:
    part = path.with_name(path.name + ".part")
    if isinstance(value, np.ndarray):
        with open(part, "wb") as file:
            np.save(file, value)
    else:
        part.write_text(json.dumps(value))
    os.replace(part, path)


def filtered(name: str, variant: str, base: np.ndarray) -> np.ndarray:
    path = WORK / "audio" / f"{name}__{variant}.npy"
    if path.exists():
        return np.load(path)
    audio = filters.apply(variant, base).astype(np.float32)
    save(path, audio)
    return audio


def references(clip: data.Clip) -> dict:
    """The clean signals without filter: what all measures are compared with."""
    m = models()
    base = filters.decode(clip.audio, clip.rate)
    piped, _ = filters.pipeline(base)
    if piped is None:
        piped = base  # no speech found even on the clean clip: compare with the untrimmed clip
    result = {"base": base, "speech": filters.speech_frames(base),
              "same": {"filter": m["speaker"].embed(base, filters.RATE),
                       "pipeline": m["speaker"].embed(piped, filters.RATE)}}
    result["mask"] = filters.audio_prep._sample_mask(result["speech"], len(base))
    if not result["mask"].any():  # LSD then uses all samples
        result["mask"][:] = True
    if clip.reference is not None:
        other = filters.decode(clip.reference, clip.rate)
        other_piped, _ = filters.pipeline(other)
        result["other"] = {"filter": m["speaker"].embed(other, filters.RATE),
                           "pipeline": m["speaker"].embed(other if other_piped is None else other_piped,
                                                          filters.RATE)}
    return result


def score(clip: data.Clip, stage: str, signal: np.ndarray, ref: dict, words: bool) -> dict:
    """The measures of one stage."""
    import metrics

    m = models()
    values = {}
    vector = m["speaker"].embed(signal, filters.RATE)
    values["sim_same"] = float(vector @ ref["same"][stage])
    if "other" in ref:
        values["sim_other"] = float(vector @ ref["other"][stage])
    if stage == "filter":
        top = min(clip.rate, filters.RATE) / 2
        values["lsd_low"], values["lsd_high"] = metrics.log_spectral_distance(
            ref["base"], signal, ref["mask"], filters.RATE, top)
        values["si_sdr"] = metrics.si_sdr(ref["base"], signal)
    else:
        values.update(m["dnsmos"].score(signal, filters.RATE))
        if words:
            text, _ = m["whisper"].transcribe(signal, filters.RATE)
            values["error"] = metrics.error_rate(clip.text, text, characters=clip.set == "B")
            values["text"] = text
    return values


def measure(clip: data.Clip, row: dict, variant: str, audio: np.ndarray, ref: dict, words: bool) -> dict:
    """Both stages: the filtered untrimmed audio, and after the production trimming and gain."""
    import metrics

    m = models()
    warnings = []
    handler = logging.Handler()
    handler.emit = lambda record: warnings.append(record.getMessage())
    logging.getLogger("myecho.audio").addHandler(handler)
    try:
        piped, sample = filters.pipeline(audio, denoise=variant == "dfn_prod")
    finally:
        logging.getLogger("myecho.audio").removeHandler(handler)
    frames = filters.speech_frames(audio)
    recall, false_alarm = metrics.recall_false_alarm(ref["speech"], frames)
    result = {"recall": recall, "false_alarm": false_alarm,
              "speech_s": sample.speech_seconds if sample else 0.0,
              "snr_db": sample.snr_db if sample else None,
              "delay": filters.delay(ref["base"], audio), "stages": {}}
    if variant == "dfn_prod":
        result["denoised"] = bool(sample and sample.denoised)
        result["guard"] = any("too quiet" in message for message in warnings)
    for stage, signal in (("filter", audio), ("pipeline", piped)):
        if signal is None:
            continue  # the pipeline found no speech: nothing to score
        result["stages"][stage] = score(clip, stage, signal, ref, words)
    if variant == "none" and row["condition"] == "clean":
        # Stored once: embeddings for the same / different speaker scale, and the word times.
        result["embedding"] = ref["same"]["filter"].tolist()
        if "other" in ref:
            result["reference_embedding"] = ref["other"]["filter"].tolist()
        result["untrimmed_text"], result["words"] = m["whisper"].transcribe(audio, filters.RATE, word_times=True)
    return result


def process(clip: data.Clip, row: dict, words: bool) -> int:
    """All variants of one clip in one condition. Returns the number of new results."""
    name = f"{clip.item}__{row['condition']}"
    path = WORK / "metrics" / f"{name}.json"
    results = json.loads(path.read_text()) if path.exists() else {}
    missing = [v for v in filters.VARIANTS if v not in results]
    if not missing:
        return 0
    if clip.item not in _references:
        _references[clip.item] = references(clip)
    base = filters.decode(data.noisy_audio(clip, row, data.load_noises()), clip.rate)
    for variant in missing:
        audio = filtered(name, variant, base)
        results[variant] = measure(clip, row, variant, audio, _references[clip.item], words)
    save(path, results)
    return len(missing)


def with_words(manifest: list[dict]) -> set[tuple[str, str]]:
    """(item, condition) for which words are recognised. Whisper is the slowest step, so set A uses only
    one noise type per speaker (rotating). The same clips for every variant; set B uses all."""
    speakers = sorted({r["speaker"] for r in manifest if r["set"] == "A"})
    names = list(data.NOISES)
    return {(r["item"], r["condition"]) for r in manifest
            if r["set"] == "B" or not r["noise"] or r["noise"] == names[speakers.index(r["speaker"]) % len(names)]}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--speakers", type=int, help="smoke run: only this many speakers per set")
    parser.add_argument("--workers", type=int, default=min(4, max(1, os.cpu_count() // 2)))
    parser.add_argument("--timing", action="store_true", help="measure the processing times again")
    args = parser.parse_args()
    for folder in ("audio", "metrics"):
        (WORK / folder).mkdir(parents=True, exist_ok=True)

    sets = [data.load_healthy(), data.load_disordered()]
    manifest = data.conditions(sets[0] + sets[1])  # always the full one, so a smoke run uses the same offsets
    if args.speakers:
        sets = [[c for c in clips if c.speaker in sorted({x.speaker for x in clips})[:args.speakers]]
                for clips in sets]
    clips = sets[0] + sets[1]
    by_item = {c.item: c for c in clips}
    words = with_words(manifest)
    rows = [r for r in manifest if r["item"] in by_item]
    start = time.time()
    with ProcessPoolExecutor(args.workers) as pool:
        jobs = {pool.submit(process, by_item[r["item"]], r, (r["item"], r["condition"]) in words):
                f"{r['item']} {r['condition']}" for r in rows}
        for number, job in enumerate(as_completed(jobs), 1):
            print(f"{number}/{len(jobs)} {jobs[job]}: {job.result()} new, {time.time() - start:.0f} s", flush=True)

    import report
    import timing

    if args.timing or not (WORK / "timing.json").exists():
        timing.measure(WORK)  # the workers are finished: nothing else runs
    report.write(clips, rows, full=not args.speakers)


if __name__ == "__main__":
    main()
