"""Loads the public data and builds the test sets (clean and noisy clips).

All downloaded files are untrusted data: zip members are read in memory (never extracted),
and only members with the expected name are read.
"""
import csv
import io
import re
import struct
import wave
import zipfile
from dataclasses import dataclass
from pathlib import Path

import av
import numpy as np
import pyarrow.parquet as pq

ROOT = Path.home() / ".cache" / "myecho-audio-eval"
WORK = ROOT / "work" / "v2"  # cached audio and numbers
SEED = 1234
NOISES = {"street": "STRAFFIC", "cafeteria": "PCAFETER", "living": "DLIVING"}
LEVELS_A = [20, 10, 5]  # SNR in dB
LEVELS_B = [20, 10]
ACTIVE_DBFS = -26.0  # every clean clip is set to this speech level before mixing
MAX_MEMBER_BYTES = 20_000_000


@dataclass
class Clip:
    item: str  # unique id, e.g. "A_10433" or "B_937"
    set: str  # "A" healthy, "B" disordered
    speaker: str
    audio: np.ndarray  # clean, float32 mono, native rate
    rate: int
    text: str
    group: str = ""  # pathology (set B)
    reference: np.ndarray | None = None  # another clean clip of the same speaker (set A)


def parse_nsp(data: bytes) -> tuple[np.ndarray, int]:
    """Reads a Kay NSP file: FORM DS16, a HEDR/HDR8 chunk with the rate, SDA_ with int16 samples."""
    if len(data) < 12 or data[:8] != b"FORMDS16":
        raise ValueError("not an NSP file")
    position, rate, samples = 12, 0, None
    while position + 8 <= len(data):
        name = data[position:position + 4]
        size = struct.unpack_from("<I", data, position + 4)[0]
        body = data[position + 8:position + 8 + size]
        if len(body) != size:
            raise ValueError("NSP chunk is longer than the file")
        if name in (b"HEDR", b"HDR8"):
            if size < 24:
                raise ValueError("NSP header chunk is too short")
            rate = struct.unpack_from("<I", body, 20)[0]  # after the 20 byte date
        elif name == b"SDA_":
            samples = np.frombuffer(body[:size - size % 2], dtype="<i2").astype(np.float32) / 32768
        position += 8 + size + size % 2
    if not 8000 <= rate <= 192_000 or samples is None or not len(samples):
        raise ValueError("NSP file without sample rate or samples")
    return samples, rate


def resample(audio: np.ndarray, rate: int, new_rate: int) -> np.ndarray:
    if rate == new_rate:
        return audio
    resampler = av.AudioResampler(format="flt", layout="mono", rate=new_rate)
    frame = av.AudioFrame.from_ndarray(audio.astype(np.float32)[None, :], format="flt", layout="mono")
    frame.sample_rate = rate
    frames = resampler.resample(frame) + resampler.resample(None)
    return np.concatenate([f.to_ndarray()[0] for f in frames])


def _decode_bytes(data: bytes, rate: int) -> np.ndarray:
    resampler = av.AudioResampler(format="flt", layout="mono", rate=rate)
    out = []
    with av.open(io.BytesIO(data)) as container:
        for frame in container.decode(audio=0):
            out += [f.to_ndarray()[0] for f in resampler.resample(frame)]
    out += [f.to_ndarray()[0] for f in resampler.resample(None)]
    return np.concatenate(out)


def active_level_db(audio: np.ndarray, rate: int) -> float:
    """Level of the speech parts: 20 ms frames at most 30 dB below the loud frames."""
    size = rate // 50
    frames = audio[:len(audio) // size * size].reshape(-1, size).astype(np.float64)
    power = np.mean(frames ** 2, axis=1)
    level = 10 * np.log10(power + 1e-12)
    return float(10 * np.log10(power[level > np.percentile(level, 99) - 30].mean()))


def set_level(audio: np.ndarray, rate: int) -> np.ndarray:
    return audio * np.float32(10 ** ((ACTIVE_DBFS - active_level_db(audio, rate)) / 20))


def mix(clean: np.ndarray, noise: np.ndarray, snr_db: float, rate: int) -> np.ndarray:
    """Adds noise so that (speech-active level of clean) - (level of the noise) = snr_db."""
    noise_db = 10 * np.log10(np.mean(np.square(noise, dtype=np.float64)) + 1e-12)
    gain = 10 ** ((active_level_db(clean, rate) - snr_db - noise_db) / 20)
    return (clean + noise * gain).astype(np.float32)


def load_healthy() -> list[Clip]:
    """One 10-20 s clip per MLS speaker and a second clip of the same speaker as reference."""
    rows = pq.read_table(ROOT / "mls" / "german_1h.parquet").to_pylist()
    by_speaker: dict[str, list] = {}
    for row in rows:
        if 10 <= row["audio_duration"] <= 20:
            by_speaker.setdefault(str(row["speaker_id"]), []).append(row)
    rng = np.random.default_rng(SEED)
    clips = []
    for speaker in sorted(by_speaker):
        options = sorted(by_speaker[speaker], key=lambda r: r["id"])
        if len(options) < 2:
            continue
        first, second = rng.choice(len(options), 2, replace=False)
        audio, reference = (
            set_level(_decode_bytes(options[i]["audio"]["bytes"], 16_000), 16_000) for i in (first, second)
        )
        clips.append(Clip(f"A_{speaker}", "A", speaker, audio, 16_000, options[first]["transcript"],
                          reference=reference))
    return clips


SENTENCE = "guten morgen wie geht es ihnen"


def load_disordered() -> list[Clip]:
    """Every SVD sentence recording (not the EGG signal). The same recording can be in two zips."""
    clips: dict[str, Clip] = {}
    for path in sorted((ROOT / "svd").glob("*.zip")):
        with zipfile.ZipFile(path) as archive:
            table = archive.read("overview.csv").decode("utf-8", errors="replace")
            speakers = {row["AufnahmeID"]: row["SprecherID"] for row in csv.DictReader(io.StringIO(table))}
            for info in archive.infolist():
                match = re.fullmatch(r"(\d+)/sentences/\1-phrase\.nsp", info.filename)
                if not match or info.file_size > MAX_MEMBER_BYTES or match[1] in clips:
                    continue
                audio, rate = parse_nsp(archive.read(info))
                clips[match[1]] = Clip(f"B_{match[1]}", "B", speakers[match[1]], set_level(audio, rate),
                                       rate, SENTENCE, group=path.stem)
    return [clips[key] for key in sorted(clips, key=int)]


def load_noises() -> dict[str, np.ndarray]:
    noises = {}
    for name, folder in NOISES.items():
        with zipfile.ZipFile(ROOT / "demand" / f"{folder}_16k.zip") as archive:
            data = archive.read(f"{folder}/ch01.wav")
        with wave.open(io.BytesIO(data)) as wav:
            assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (16_000, 1, 2)
            noises[name] = np.frombuffer(wav.readframes(wav.getnframes()), "<i2").astype(np.float32) / 32768
    return noises


def conditions(clips: list[Clip]) -> list[dict]:
    """The manifest: one row per clip and condition. The noise offset depends only on clip and noise,
    so the SNR levels of one clip use the same noise segment."""
    rng = np.random.default_rng(SEED)
    speakers_b = sorted({c.speaker for c in clips if c.set == "B"}, key=int)
    rows = []
    for clip in clips:
        rows.append({"item": clip.item, "set": clip.set, "speaker": clip.speaker, "group": clip.group,
                     "condition": "clean", "noise": "", "snr": "", "offset_s": ""})
        if clip.set == "A":
            noises, levels = list(NOISES), LEVELS_A
        else:  # one noise per speaker, rotating
            noises, levels = [list(NOISES)[speakers_b.index(clip.speaker) % len(NOISES)]], LEVELS_B
        for noise in noises:
            offset = round(float(rng.uniform(0, 280)), 3)  # DEMAND files are 300 s long
            for snr in levels:
                rows.append({**rows[-1], "condition": f"{noise}_{snr}", "noise": noise, "snr": snr,
                             "offset_s": offset})
    return rows


def noisy_audio(clip: Clip, row: dict, noises: dict[str, np.ndarray]) -> np.ndarray:
    if not row["noise"]:
        return clip.audio
    needed = int(np.ceil(len(clip.audio) / clip.rate * 16_000)) + 16
    start = int(row["offset_s"] * 16_000)
    noise = resample(noises[row["noise"]][start:start + needed], 16_000, clip.rate)[:len(clip.audio)]
    assert len(noise) == len(clip.audio)
    return mix(clip.audio, noise, row["snr"], clip.rate)
