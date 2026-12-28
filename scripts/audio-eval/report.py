"""Turns the cached per clip results into results/report.md, summary.csv, manifest.csv and the
listening examples. Called by run.py."""
import csv
import itertools
import json
from pathlib import Path

import numpy as np

import data
import filters
import rules

RESULTS = Path(__file__).parent / "results"
WORK = data.WORK
LISTEN = data.ROOT / "listen"
MEASURES = ["sim_other", "sim_same", "error", "sig", "bak", "ovr", "lsd_low", "lsd_high", "si_sdr",
            "recall", "false_alarm", "speech_cut", "rejected"]
SIM_SAME, SNR_DB = "sim same", "SNR dB"  # column titles used in more than one table
MARKERS = "<!-- findings: written by hand, kept by report.py -->", "<!-- end findings -->"


def cached(item: str, condition: str) -> dict:
    return json.loads((WORK / "metrics" / f"{item}__{condition}.json").read_text())


def load_rows(manifest: list[dict]) -> list[dict]:
    rows, truth = [], {}
    for entry in manifest:
        results = cached(entry["item"], entry["condition"])
        item = entry["item"]
        if item not in truth:  # speech samples of the clean, unfiltered clip
            clean = np.load(WORK / "audio" / f"{item}__clean__none.npy")
            truth[item] = filters.audio_prep._sample_mask(filters.speech_frames(clean), len(clean))
        for variant in filters.VARIANTS:
            result = results[variant]
            audio = np.load(WORK / "audio" / f"{item}__{entry['condition']}__{variant}.npy")
            common = {
                "set": entry["set"], "speaker": entry["speaker"], "item": entry["item"],
                "condition": entry["condition"], "level": entry["snr"] or "clean", "variant": variant,
                "snr_db": results["none"]["snr_db"], "recall": result["recall"],
                "false_alarm": result["false_alarm"], "speech_s": result["speech_s"],
                # Share of the clean speech that the trimming (with its 0.3 s padding) removes.
                "speech_cut": float((truth[item] & ~filters.kept_mask(audio)).sum() / max(truth[item].sum(), 1)),
                "rejected": float(result["speech_s"] < filters.audio_prep.MIN_SPEECH_SECONDS),
                "delay": result["delay"],
            }
            for stage, values in result["stages"].items():
                rows.append({**common, "stage": stage, **values})
    return rows


def table(header: list[str], lines: list[list]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(str(v) for v in line) + " |" for line in lines]
    return "\n".join(out)


def mean(rows, set_, level, variant, measure, stage, digits=3) -> str:
    values = list(rules.speaker_means(rows, set_, level, variant, measure, stage).values())
    return f"{np.mean(values):.{digits}f}" if values else "-"


def measure_tables(rows: list[dict]) -> list[str]:
    parts = []
    columns = {
        ("A", "pipeline"): [("sim other", "sim_other", 3), (SIM_SAME, "sim_same", 3), ("WER %", "error", 1),
                            ("SIG", "sig", 2), ("BAK", "bak", 2), ("OVRL", "ovr", 2)],
        ("B", "pipeline"): [(SIM_SAME, "sim_same", 3), ("CER %", "error", 1), ("SIG", "sig", 2),
                            ("BAK", "bak", 2), ("OVRL", "ovr", 2)],
        ("A", "filter"): [("sim other", "sim_other", 3), (SIM_SAME, "sim_same", 3),
                          ("LSD <4k dB", "lsd_low", 2), ("LSD >4k dB", "lsd_high", 2), ("SI-SDR dB", "si_sdr", 1)],
        ("B", "filter"): [(SIM_SAME, "sim_same", 3), ("LSD <4k dB", "lsd_low", 2),
                          ("LSD >4k dB", "lsd_high", 2), ("SI-SDR dB", "si_sdr", 1)],
    }
    titles = {"A": "healthy (A)", "B": "disordered (B)"}
    for (set_, stage), cols in columns.items():
        name = "after the production pipeline" if stage == "pipeline" else "filter only, untrimmed"
        lines = []
        for level in rules.LEVELS[set_]:
            for variant in filters.VARIANTS:
                if stage == "filter" and level == "clean" and variant == "none":
                    continue  # compared with itself
                lines.append([level, variant] + [mean(rows, set_, level, variant, m, stage, d) for _, m, d in cols])
        parts.append(f"### Set {titles[set_]}, {name}\n\nMean over speakers.\n\n"
                     + table([SNR_DB, "variant"] + [c[0] for c in cols], lines))
    return parts


def difference_table(rows: list[dict]) -> str:
    def cell(d, digits):
        return "-" if d is None else f"{d['mean']:+.{digits}f} [{d['low']:+.{digits}f}, {d['high']:+.{digits}f}]"

    lines = []
    for set_ in ("A", "B"):
        for level in rules.LEVELS[set_]:
            for variant in rules.FILTERS:
                measure = "sim_other" if set_ == "A" else "sim_same"
                similarity = rules.paired(rows, set_, level, variant, measure)
                lines.append([set_, level, variant, similarity["n"], cell(similarity, 3),
                              cell(rules.paired(rows, set_, level, variant, "error"), 1),
                              cell(rules.paired(rows, set_, level, variant, "ovr"), 2)])
    return table(["set", SNR_DB, "variant", "n", "similarity (A: other, B: same)", "WER / CER points",
                  "DNSMOS OVRL"], lines)


def word(value: bool | None) -> str:
    if value is None:
        return "-"
    return "pass" if value else "FAIL"


def gated_filters(rows: list[dict], gated: list[str]) -> list[str]:
    """For every filter in `gated`: choose a snr_db threshold and check it on other speakers."""
    out = []
    for variant in gated:
        train, test = rules.split_speakers(rows)
        threshold = rules.choose_threshold(train, variant)
        if threshold is None:
            out.append(f"{variant}: no threshold keeps rule 1 on the first half of the speakers.")
            continue
        result = rules.decide(rules.gate(test, variant, threshold), variant)
        out.append(f"{variant}: filter if snr_db < {threshold:.0f}. On the other half of the speakers: "
                   + ", ".join(f"rule {r} {word(result[r][0])}" for r in (1, 2, 3)) + "\n\n"
                   + "\n".join(f"- rule {r}: {t} {'ok' if ok else 'FAIL'}"
                               for r in (1, 2, 3) for t, ok in result[r][1]))
    return out


def decision(rows: list[dict]) -> str:
    out, lines, details, gated = [], [], [], []
    for variant in rules.FILTERS:
        main, second = rules.decide(rows, variant), rules.decide(rows, variant, "filter")
        if variant == "dfn_prod":  # it filters inside the pipeline: there is no "filter only" stage
            second = {1: (None, []), 2: (None, [])}
        lines.append([variant, *(word(main[r][0]) for r in (1, 2, 3)),
                      *(word(second[r][0]) for r in (1, 2)),
                      "yes" if all(main[r][0] for r in (1, 2, 3)) else "no"])
        details.append(f"**{variant}** (pipeline)\n\n" + "\n".join(
            f"- rule {r}: {text} {'ok' if ok else 'FAIL'}" for r in (1, 2, 3) for text, ok in main[r][1]))
        if not main[1][0] and main[2][0] and main[3][0]:
            gated.append(variant)
    out.append(table(["variant", "rule 1 clean", "rule 2 noisy", "rule 3 words", "rule 1 (filter only)",
                      "rule 2 (filter only)", "recommended"], lines))
    out += details
    out.append("### Gated filters (only for filters that fail rule 1 and pass 2 and 3)")
    if not gated:
        out.append("No filter is in that case, so no gate was evaluated.")
    out += gated_filters(rows, gated)
    return "\n\n".join(out)


def production_note(manifest: list[dict]) -> str:
    results = [cached(e["item"], e["condition"])["dfn_prod"] for e in manifest]
    denoised = sum(r["denoised"] for r in results)
    guard = sum(r["guard"] for r in results)
    return (f"`dfn_prod` was added after the decision: the noise removal as built into `audio_prep.py` (after "
            f"trimming, at most 12 dB). It was used in {denoised} of {len(results)} clip conditions; the speech "
            f"level guard discarded the result in {guard}, other failures or no speech: "
            f"{len(results) - denoised - guard}. Its \"filter only\" numbers below equal `none`.")


def tail_table(rows: list[dict]) -> str:
    """The rule uses the median: these are the recordings it hides (clean audio, same clip)."""
    lines = []
    for set_ in ("A", "B"):
        for variant in rules.FILTERS:
            own = [r for r in rows if (r["set"], r["level"], r["variant"], r["stage"])
                   == (set_, "clean", variant, "pipeline")]
            worst = min(own, key=lambda r: r["sim_same"])
            lines.append([set_, variant, f"{sum(r['sim_same'] < 0.95 for r in own)}/{len(own)}",
                          sum(r["sim_same"] < 0.9 for r in own), f"{worst['sim_same']:.2f}", worst["item"][2:]])
    return table(["set", "variant", "clips below 0.95", "below 0.90", "lowest", "lowest clip"], lines)


def snr_table(rows: list[dict]) -> str:
    """How well does the snr_db of the unfiltered pipeline separate clean from noisy clips?"""
    lines = []
    for set_ in ("A", "B"):
        own = [r for r in rows if r["set"] == set_ and r["variant"] == "none" and r["stage"] == "filter"]
        clean = [r["snr_db"] for r in own if r["level"] == "clean" and r["snr_db"] is not None]
        for level in rules.LEVELS[set_]:
            chosen = [r for r in own if r["level"] == level]
            values = [r["snr_db"] for r in chosen if r["snr_db"] is not None]
            # Share of (clean, this level) pairs where the clean clip has the higher snr_db (AUC).
            auc = "-" if level == "clean" or not values else f"{np.mean(np.subtract.outer(clean, values) > 0):.2f}"
            p = np.percentile(values, [0, 10, 50, 90, 100]) if values else [float('nan')] * 5
            lines.append([set_, level, len(chosen), len(chosen) - len(values), *(f"{v:.0f}" for v in p), auc])
    return table(["set", "added SNR dB", "clips", "no snr_db", "min", "p10", "median", "p90", "max",
                  "AUC vs clean"], lines)


def detection_table(rows: list[dict]) -> str:
    lines = []
    for set_ in ("A", "B"):
        for level in rules.LEVELS[set_]:
            for variant in filters.VARIANTS:
                chosen = [r for r in rows if (r["set"], r["level"], r["variant"], r["stage"])
                          == (set_, level, variant, "filter")]
                cut = [r["speech_cut"] for r in chosen]
                lines.append([set_, level, variant, mean(rows, set_, level, variant, "recall", "filter"),
                              mean(rows, set_, level, variant, "false_alarm", "filter"),
                              f"{np.mean(cut):.1%}", f"{max(cut):.0%}",
                              f"{sum(int(r['rejected']) for r in chosen)}/{len(chosen)}" if set_ == "A" else "-",
                              sum(r["speech_s"] == 0 for r in chosen)])
    return table(["set", SNR_DB, "variant", "recall", "false alarm", "speech cut off (mean)",
                  "speech cut off (max)", "rejected (<3 s)", "no speech at all"], lines)


def detection_on_disordered(clips: list) -> tuple[str, list[dict]]:
    """Production speech detection on the clean SVD sentences: how much of the sentence survives?"""
    rate = filters.RATE
    result = []
    for clip in (c for c in clips if c.set == "B"):
        audio = filters.decode(clip.audio, clip.rate)
        power = filters.audio_prep._frame_power(audio)
        level = 10 * np.log10(np.maximum(power, 1e-12))
        noise, top = np.percentile(level, [10, 99])
        kept = filters.kept_mask(audio)
        cached_none = cached(clip.item, "clean")["none"]
        words = cached_none["words"]
        span = (int(words[0][0] * rate), int(words[-1][1] * rate)) if words else (0, len(audio))
        # Reference without any model: everything at most 35 dB below the loud parts is voice.
        loud = filters.audio_prep._sample_mask(level > top - 35, len(audio))
        noise_like = np.random.default_rng(0).standard_normal(rate).astype(np.float32) * 10 ** (-70 / 20)
        padded = np.concatenate([noise_like, audio, noise_like])
        kept_padded = filters.kept_mask(padded)[rate:-rate]
        terms = {"noise+9 or +35%": noise + min(9.0, 0.35 * (top - noise)), "top-40": top - 40, "-60": -60.0}
        used = max(terms, key=terms.get)
        result.append({
            "id": clip.item[2:], "speaker": clip.speaker, "group": clip.group, "seconds": len(audio) / rate,
            "kept_s": kept.sum() / rate, "span_kept": float(kept[span[0]:span[1]].mean()) if words else 0.0,
            "lost": float((loud & ~kept).sum() / loud.sum()),
            "lost_padded": float((loud & ~kept_padded).sum() / loud.sum()),
            "noise": noise, "top": top, "threshold": terms[used], "term": used,
            "quiet_share": float(np.mean(level < top - 35)), "cer": cached_none["stages"].get(
                "pipeline", {}).get("error"), "text": cached_none["untrimmed_text"].strip(),
        })
    outliers = [r for r in result if r["span_kept"] < 0.9 or r["lost"] > 0.1]
    lines = [[r["id"], r["speaker"], r["group"], f"{r['seconds']:.1f}", f"{r['kept_s']:.1f}",
              f"{r['span_kept']:.0%}", f"{r['lost']:.0%}", f"{r['lost_padded']:.0%}", f"{r['noise']:.0f}",
              f"{r['top']:.0f}", f"{r['threshold']:.0f} ({r['term']})", f"{r['quiet_share']:.0%}"]
             for r in outliers]
    spans, lost = [r["span_kept"] for r in result], [r["lost"] for r in result]
    text = (f"{len(result)} recordings. Kept part of the span first word to last word (Whisper): median "
            f"{np.median(spans):.0%}, minimum {min(spans):.0%}. Voiced audio lost (energy reference, frames at "
            f"most 35 dB below the 99th percentile): median {np.median(lost):.1%}, maximum {max(lost):.0%}. "
            f"Outliers (span kept < 90 % or lost > 10 %): {len(outliers)}.\n\n")
    text += table(["recording", "speaker", "pathology", "s", "kept s", "span kept", "lost", "lost with 1 s "
                   "of -70 dBFS noise at both ends", "p10 dBFS", "p99 dBFS", "threshold dBFS (term)", "quiet frames"], lines)
    return text, result


def scale_table(clips: list) -> str:
    """Same speaker and different speaker similarity of healthy clean clips (no filter)."""
    stored = [cached(c.item, "clean")["none"] for c in clips if c.set == "A"]
    test = np.array([s["embedding"] for s in stored])
    other = np.array([s["reference_embedding"] for s in stored])
    scores = test @ other.T
    same = np.diag(scores)
    different = scores[~np.eye(len(scores), dtype=bool)]
    lines = [[name, len(v), *(f"{x:.2f}" for x in np.percentile(v, [0, 5, 50, 95, 100]))]
             for name, v in (("same speaker", same), ("different speaker", different))]
    return table(["pairs", "n", "min", "p5", "median", "p95", "max"], lines)


def summary(rows: list[dict]) -> None:
    with open(RESULTS / "summary.csv", "w", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["set", "snr_db", "variant", "stage", "measure", "speakers", "mean", "median"])
        for set_ in ("A", "B"):
            for level, variant, stage, measure in itertools.product(
                    rules.LEVELS[set_], filters.VARIANTS, ("pipeline", "filter"), MEASURES):
                v = list(rules.speaker_means(rows, set_, level, variant, measure, stage).values())
                if v:
                    writer.writerow([set_, level, variant, stage, measure, len(v),
                                     f"{np.mean(v):.4f}", f"{np.median(v):.4f}"])


def examples(clips: list) -> list:
    """2 healthy and 4 disordered speakers (4 different pathologies)."""
    chosen = [c for c in clips if c.set == "A"][:2]
    groups = set()
    for clip in (c for c in clips if c.set == "B"):
        if clip.group not in groups and len(groups) < 4:
            groups.add(clip.group)
            chosen.append(clip)
    return chosen


def listen(clips: list, manifest: list[dict]) -> None:
    """Before/after examples: 2 healthy and 4 disordered speakers (4 different pathologies)."""
    import wave

    chosen = examples(clips)
    LISTEN.mkdir(parents=True, exist_ok=True)
    for old in LISTEN.glob("*__*.wav"):  # only files that this function wrote before
        old.unlink()
    index = ["Before/after examples. 'none' = no filter. Audio after the production trimming and gain.",
             "sim = speaker similarity to the clean, unfiltered clip (1.0 = same)", ""]
    for clip in chosen:
        for level in ("clean", 10):
            entry = next(e for e in manifest if e["item"] == clip.item and (e["snr"] or "clean") == level)
            for variant in filters.VARIANTS:
                name = f"{clip.item}__{entry['condition']}__{variant}"
                audio = np.load(WORK / "audio" / f"{name}.npy")
                piped, _ = filters.pipeline(audio, denoise=variant == "dfn_prod")
                audio = audio if piped is None else piped
                with wave.open(str(LISTEN / f"{name}.wav"), "wb") as wav:
                    wav.setnchannels(1)
                    wav.setsampwidth(2)
                    wav.setframerate(filters.RATE)
                    wav.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
                stage = cached(clip.item, entry["condition"])[variant]["stages"].get("pipeline", {})
                index.append(f"{name}.wav  {clip.group or 'healthy'}  sim={stage.get('sim_same', float('nan')):.2f}")
            index.append("")
    (LISTEN / "index.txt").write_text("\n".join(index) + "\n")


def runtime_table() -> str:
    path = WORK / "timing.json"
    if not path.exists():
        return "Not measured yet: `uv run python run.py --timing`."
    timing = json.loads(path.read_text())
    return (f"Seconds for 30 s of audio, 2 threads allowed, median of 5 runs on {timing['machine']}.\n\n"
            + table(["step", "seconds"], [[k, f"{v:.2f}"] for k, v in timing["seconds"].items()]))


def write(clips: list, manifest: list[dict], full: bool = True) -> None:
    RESULTS.mkdir(exist_ok=True)
    rows = load_rows(manifest)
    summary(rows)
    with open(RESULTS / "manifest.csv", "w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(manifest[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(manifest)
    detection_text, detection_rows = detection_on_disordered(clips)
    (WORK / "detection_b.json").write_text(json.dumps(detection_rows, indent=1, default=float))
    delays = table(["variant", "largest |delay| in samples (24 kHz)", "clips with |delay| > 1"], [
        [v, max(abs(r["delay"]) for r in rows if r["variant"] == v),
         sum(abs(r["delay"]) > 1 for r in rows if r["variant"] == v and r["stage"] == "filter")]
        for v in filters.VARIANTS])
    path = RESULTS / "report.md"
    old = path.read_text() if path.exists() else ""
    findings = old.split(MARKERS[0])[1].split(MARKERS[1])[0] if MARKERS[0] in old else "\n"
    speakers = {s: len({c.speaker for c in clips if c.set == s}) for s in ("A", "B")}
    parts = [
        "# Noise removal before voice cloning: benchmark report",
        f"Set A: {speakers['A']} healthy speakers. Set B: {sum(c.set == 'B' for c in clips)} recordings of "
        f"{speakers['B']} speakers with voice disorders. {len(manifest)} clip conditions."
        + ("" if full else " **Smoke run, not the full data.**"),
        MARKERS[0] + findings + MARKERS[1],
        "## Scale of the speaker similarity (healthy, clean)", scale_table(clips),
        "## Decision rule", production_note(manifest), decision(rows),
        "## Clean audio: how much single voices change", tail_table(rows),
        "## Paired differences against `none` (pipeline)", "Mean over speakers with bootstrap 95 % interval.",
        difference_table(rows),
        "## Measures", *measure_tables(rows),
        "## Speech detection against the clean signal",
        "recall and false alarm compare 10 ms frames; \"speech cut off\" is what the trimming really removes.",
        detection_table(rows),
        "## Speech detection on clean disordered voices", detection_text,
        "## snr_db of the unfiltered pipeline", snr_table(rows),
        "## Alignment of the filter outputs", delays,
        "## Processing time", runtime_table(),
    ]
    path.write_text("\n\n".join(parts) + "\n")
    listen(clips, manifest)
    print(f"written: {path}", flush=True)
