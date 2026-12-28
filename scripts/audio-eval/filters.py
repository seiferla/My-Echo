"""The noise filter variants and the production pipeline from backend/.

Every variant starts from the same signal: the production decoder (70 Hz high-pass, mono 24 kHz).
The filters get the full untrimmed audio. Their delay is removed, so the output is sample aligned.
"""
import io
import os
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from unittest.mock import patch

import av
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
import audio_decode  # noqa: E402
import audio_prep  # noqa: E402
from data import ROOT, resample  # noqa: E402

RATE = audio_prep.SAMPLE_RATE
DEEP_FILTER = ROOT / "deep-filter" / "deep-filter"
# afftdn_floor is exploratory: it was added after a probe showed that noise tracking (tn=1) removes almost
# nothing. It gets the noise floor measured in the clip instead (see noise_floor_db).
# dfn_prod was added after the decision: the noise removal inside the production pipeline (audio_prep.py).
VARIANTS = ["none", "afftdn_mild", "afftdn", "dfn_mild", "dfn_full", "afftdn_floor", "dfn_prod"]
AFFTDN = {"afftdn_mild": "nr=6:tn=1", "afftdn": "nr=12:tn=1", "afftdn_floor": "nr=12:nf={floor:.1f}"}
DFN = {"dfn_mild": ["--atten-lim-db", "12"], "dfn_full": []}


def write_wav(path: str, audio: np.ndarray, rate: int) -> None:
    """32 bit float WAV, so nothing clips before the filter."""
    data = np.asarray(audio, dtype="<f4").tobytes()
    header = b"RIFF" + (36 + len(data)).to_bytes(4, "little") + b"WAVEfmt " + (16).to_bytes(4, "little")
    header += b"".join(v.to_bytes(n, "little") for v, n in ((3, 2), (1, 2), (rate, 4), (rate * 4, 4), (4, 2), (32, 2)))
    Path(path).write_bytes(header + b"data" + len(data).to_bytes(4, "little") + data)


def decode(audio: np.ndarray, rate: int) -> np.ndarray:
    """What the backend does with an upload: audio_decode.py (here without the extra process)."""
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "input.wav")
        write_wav(path, audio, rate)
        out = io.BytesIO()
        audio_decode.decode(path, out)
    return np.frombuffer(out.getvalue(), dtype="<f4").copy()


def _afftdn(audio: np.ndarray, options: str) -> np.ndarray:
    frame = av.AudioFrame.from_ndarray(audio.astype(np.float32)[None, :], format="flt", layout="mono")
    frame.sample_rate = RATE
    frame.pts = 0
    graph = av.filter.Graph()
    source = graph.add_abuffer(sample_rate=RATE, format="flt", layout="mono")
    denoise = graph.add("afftdn", options)
    convert = graph.add("aformat", f"sample_fmts=flt:sample_rates={RATE}:channel_layouts=mono")
    sink = graph.add("abuffersink")
    source.link_to(denoise)
    denoise.link_to(convert)
    convert.link_to(sink)
    graph.configure()
    graph.push(frame)
    graph.push(None)
    out = []
    while True:
        try:
            out.append(graph.pull().to_ndarray()[0])
        except (av.error.BlockingIOError, av.error.EOFError):
            return np.concatenate(out)


def read_wav16(path: str) -> tuple[np.ndarray, int]:
    with wave.open(path, "rb") as wav:
        assert wav.getsampwidth() == 2 and wav.getnchannels() == 1
        data = wav.readframes(wav.getnframes())
        return np.frombuffer(data, "<i2").astype(np.float32) / 32768, wav.getframerate()


def _deep_filter(audio: np.ndarray, options: list[str], threads: int) -> np.ndarray:
    """DeepFilterNet3 works on 48 kHz files. -D removes its delay."""
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "input.wav")
        # The binary reads 16 bit PCM. Scale down first if needed, so nothing clips.
        upsampled = resample(audio, RATE, 48_000)
        scale = max(1.0, float(np.max(np.abs(upsampled))) / 0.99)
        with wave.open(path, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(48_000)
            wav.writeframes(np.round(upsampled / scale * 32767).astype("<i2").tobytes())
        out = os.path.join(folder, "out")
        subprocess.run([str(DEEP_FILTER), "-D", *options, "-o", out, path], check=True, capture_output=True,
                       timeout=300, env={"RAYON_NUM_THREADS": str(threads)})
        result, rate = read_wav16(os.path.join(out, "input.wav"))
    return resample(result * np.float32(scale), rate, RATE)


def delay(reference: np.ndarray, output: np.ndarray, max_lag: int = 4800) -> int:
    """Samples by which `output` is later than `reference` (peak of the cross-correlation)."""
    size = 1 << int(np.ceil(np.log2(len(reference) + len(output))))
    spectrum = np.fft.rfft(output, size) * np.conj(np.fft.rfft(reference, size))
    correlation = np.fft.irfft(spectrum, size)
    lags = np.arange(-max_lag, max_lag + 1)
    return int(lags[np.argmax(correlation[lags])])


def compensate(output: np.ndarray, lag: int, length: int) -> np.ndarray:
    """Removes a delay of `lag` samples and returns exactly `length` samples."""
    shifted = output[lag:] if lag >= 0 else np.concatenate([np.zeros(-lag, output.dtype), output])
    return np.pad(shifted[:length], (0, max(0, length - len(shifted))))


# Delay in samples at 24 kHz, measured with delay() (test_eval.py checks it). afftdn is 25 ms late;
# deep-filter -D removes its delay itself, but returns 30 ms less audio.
DELAY = {"afftdn_mild": 600, "afftdn": 600, "afftdn_floor": 600, "dfn_mild": 0, "dfn_full": 0}
_TAIL = 2400  # zeros after the input, so that no filter loses the end of the recording


def noise_floor_db(audio: np.ndarray) -> float:
    """Level of the frames without speech, in the range that afftdn accepts for nf."""
    power = audio_prep._frame_power(audio)
    speech = speech_frames(audio)
    noise = power[~speech] if speech.any() else power
    return float(np.clip(10 * np.log10(max(noise.mean(), 1e-12)), -80, -20))


def apply(variant: str, audio: np.ndarray, threads: int = 1) -> np.ndarray:
    if variant in ("none", "dfn_prod"):  # dfn_prod filters inside pipeline()
        return audio
    padded = np.pad(audio, (0, _TAIL))
    if variant in AFFTDN:
        out = _afftdn(padded, AFFTDN[variant].format(floor=noise_floor_db(audio)))
    else:
        out = _deep_filter(padded, DFN[variant], threads)
    return compensate(out, DELAY[variant], len(audio))


def speech_frames(audio: np.ndarray) -> np.ndarray:
    """Production speech detection: one flag per 10 ms step."""
    return audio_prep._speech_frames(audio_prep._frame_power(audio))


def kept_mask(audio: np.ndarray) -> np.ndarray:
    """True for every sample that the production trimming keeps."""
    mask = audio_prep._sample_mask(speech_frames(audio), len(audio))
    kept = np.zeros(len(audio), dtype=bool)
    for start, end in audio_prep._kept_segments(mask):
        kept[start:end] = True
    return kept


def pipeline(audio: np.ndarray, denoise: bool = False):
    """The production preparation (trim, cut, noise removal, gain) for one already decoded file.
    Without `denoise` its noise removal is off.

    Returns (samples, PreparedSample), or (None, None) if no speech at all was found. The 3 s
    minimum is switched off here, so short sentences can be scored; callers check speech_seconds.
    """
    with patch.dict(os.environ, {"VOICE_DENOISE": "on" if denoise else "off"}), \
            patch.object(audio_prep, "_DEEP_FILTER", str(DEEP_FILTER)), \
            patch.object(audio_prep, "decode", return_value=audio), \
            patch.object(audio_prep, "MIN_SPEECH_SECONDS", 0.001):
        try:
            sample = audio_prep._prepare([b""])
        except audio_prep.SampleError:
            return None, None
    with wave.open(io.BytesIO(sample.wav), "rb") as wav:
        data = wav.readframes(wav.getnframes())
    return np.frombuffer(data, "<i2").astype(np.float32) / 32767, sample
