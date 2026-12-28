"""Prepares an uploaded voice sample before it is sent to Mistral for voice cloning.

Mistral accepts only MP3 or WAV with at most 30 s. This module decodes the upload (audio_decode.py),
shortens long pauses, cuts the length and sets the level.

Privacy: the audio is never kept and never logged. The temp file for the decoder is deleted right away.
The voice may be breathy, weak or creaky, so nothing here changes the timbre:
no compressor, no noise removal. Only a 70 Hz high-pass and one constant gain.
"""
import asyncio
import io
import logging
import os
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass

import numpy as np
from opentelemetry import trace

from audio_decode import EXIT_UNREADABLE, SAMPLE_RATE

logger = logging.getLogger("myecho.audio")
_tracer = trace.get_tracer("myecho.audio")

MAX_SECONDS = 25.0
MIN_SPEECH_SECONDS = 3.0
PAD_SECONDS = 0.3
DECODE_TIMEOUT = 20.0
TARGET_SPEECH_DBFS = -20.0
PEAK_LIMIT_DBFS = -1.5

_DECODER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "audio_decode.py")

_WIN = SAMPLE_RATE * 30 // 1000  # analysis window: 30 ms
_HOP = SAMPLE_RATE * 10 // 1000  # step: 10 ms
_MIN_RUN_FRAMES = 5  # shorter "speech" (under 50 ms) is a click
_FADE = SAMPLE_RATE * 10 // 1000
_MIN_CUT_SECONDS = 15.0  # a shorter result than this is not worth ending at a pause
_MIN_PAUSE = SAMPLE_RATE * 100 // 1000  # shortest pause to cut in: 100 ms

_MESSAGES = {
    "unreadable_audio": "Die Datei konnte nicht gelesen werden. Bitte wähle eine andere Audiodatei.",
    "too_little_speech": (
        "In der Aufnahme ist zu wenig Sprache. Bitte lade eine Aufnahme hoch, in der du "
        "mindestens 3 Sekunden sprichst, am besten 10 bis 25 Sekunden. Du kannst auch mehrere Dateien hochladen."
    ),
}


class SampleError(Exception):
    """The uploaded sample cannot be used. `message` is shown to the user."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code
        self.message = _MESSAGES[code]


@dataclass(frozen=True)
class PreparedSample:
    wav: bytes  # PCM16, mono, 24 kHz
    source_seconds: float
    seconds: float
    speech_seconds: float
    speech_dbfs: float  # before the gain
    snr_db: float | None
    gain_db: float


def decode(data: bytes) -> np.ndarray:
    """Returns the audio track as float32 mono 24 kHz, high-passed at 70 Hz."""
    # A temp file, not a pipe: m4a often has its index at the end, so the decoder must seek.
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "input")
        with open(path, "wb") as file:
            file.write(data)
        # env={}: the decoder reads untrusted files and must not see any secret of the backend.
        # A timeout is a server fault and is not caught here.
        result = subprocess.run(
            [sys.executable, "-I", _DECODER, path], capture_output=True, timeout=DECODE_TIMEOUT, env={},
        )
    code = result.returncode
    # No stderr in the log: it can contain metadata of the user's file.
    if code == EXIT_UNREADABLE or code < 0:  # below 0: this file crashed the decoder
        logger.warning("could not decode the sample: returncode=%d", code)
        raise SampleError("unreadable_audio")
    if code:
        raise RuntimeError(f"audio decoder failed with exit code {code}")
    # A broken float WAV can contain NaN or infinity.
    return np.nan_to_num(np.frombuffer(result.stdout, dtype="<f4"), posinf=0.0, neginf=0.0)


def _frame_power(audio: np.ndarray) -> np.ndarray:
    """Mean square of every 30 ms frame, in steps of 10 ms."""
    total = np.concatenate(([0.0], np.cumsum(np.square(audio, dtype=np.float64))))
    starts = np.arange(0, len(audio) - _WIN + 1, _HOP)
    return (total[starts + _WIN] - total[starts]) / _WIN


def _runs(flags: np.ndarray) -> list[tuple[int, int]]:
    """(start, end) of every run of True values."""
    edges = np.flatnonzero(np.diff(flags.astype(np.int8), prepend=0, append=0))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist()))


def _speech_frames(power: np.ndarray) -> np.ndarray:
    """True for every frame with speech."""
    speech = np.zeros(len(power), dtype=bool)
    if not len(power):
        return speech
    level = 10 * np.log10(np.maximum(power, 1e-12))
    noise, top = np.percentile(level, [10, 99])  # 99th: speech may be a small part of the file
    if top < -60 or top - noise < 6:  # too quiet, or flat like hiss: speech always varies more
        return speech
    speech = level > max(noise + min(9.0, 0.35 * (top - noise)), top - 40, -60)
    for start, end in _runs(speech):
        if end - start < _MIN_RUN_FRAMES:
            speech[start:end] = False
    return speech


def _sample_mask(frames: np.ndarray, length: int) -> np.ndarray:
    """Turns speech frames into speech samples. A frame stands for the 10 ms in its middle."""
    mask = np.zeros(length, dtype=bool)
    offset = (_WIN - _HOP) // 2
    for start, end in _runs(frames):
        first = 0 if start == 0 else start * _HOP + offset
        last = length if end == len(frames) else end * _HOP + offset
        mask[first:last] = True
    return mask


def _kept_segments(mask: np.ndarray) -> list[tuple[int, int]]:
    """All parts that are at most PAD_SECONDS away from speech."""
    pad = int(PAD_SECONDS * SAMPLE_RATE)
    segments: list[tuple[int, int]] = []
    for start, end in _runs(mask):
        start, end = max(0, start - pad), min(len(mask), end + pad)
        if segments and start <= segments[-1][1]:
            segments[-1] = (segments[-1][0], end)
        else:
            segments.append((start, end))
    return segments


def _fade(piece: np.ndarray, at_start: bool, at_end: bool) -> np.ndarray:
    """10 ms linear fade at the cut edges, so there are no clicks."""
    piece = piece.astype(np.float64)
    ramp = np.linspace(0.0, 1.0, _FADE)
    if at_start:
        piece[:_FADE] *= ramp
    if at_end:
        piece[-_FADE:] *= ramp[::-1]
    return piece


def _cut(audio: np.ndarray, mask: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Joins the parts with speech, at most MAX_SECONDS. Returns the audio and its speech mask."""
    segments = _kept_segments(mask)
    if not segments:
        return np.empty(0), np.empty(0, dtype=bool)
    result = np.concatenate([_fade(audio[s:e], s > 0, e < len(audio)) for s, e in segments])
    speech = np.concatenate([mask[s:e] for s, e in segments])

    limit = int(MAX_SECONDS * SAMPLE_RATE)
    if len(result) <= limit:
        return result, speech
    # Too long: cut in the middle of the last pause after 15 s, so no word is cut in two.
    first = int(_MIN_CUT_SECONDS * SAMPLE_RATE)
    pauses = [(s, e) for s, e in _runs(~speech[first:limit]) if e - s >= _MIN_PAUSE]
    cut = first + sum(pauses[-1]) // 2 if pauses else limit
    return _fade(result[:cut], False, True), speech[:cut]


def _snr_db(power: np.ndarray, speech: np.ndarray) -> float | None:
    """Level of the speech frames minus level of the other frames. None if there is no noise to measure."""
    noise = power[~speech]  # at least 10 % of the frames: the threshold is above the 10th percentile
    # Below -90 dBFS is digital silence (no microphone is that quiet): there is no noise to measure.
    if noise.mean() < 1e-9:
        return None
    return float(10 * np.log10(power[speech].mean() / noise.mean()))


def _to_wav(audio: np.ndarray) -> bytes:
    pcm = np.clip(np.round(audio * 32767), -32768, 32767).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm.tobytes())
    return buffer.getvalue()


def _prepare(data: bytes) -> PreparedSample:
    audio = decode(data)
    power = _frame_power(audio)
    speech = _speech_frames(power)
    result, mask = _cut(audio, _sample_mask(speech, len(audio)))

    speech_seconds = float(np.count_nonzero(mask)) / SAMPLE_RATE
    if speech_seconds < MIN_SPEECH_SECONDS:
        raise SampleError("too_little_speech")

    speech_dbfs = float(10 * np.log10(np.mean(np.square(result[mask]))))
    peak_dbfs = float(20 * np.log10(np.max(np.abs(result))))
    gain_db = min(TARGET_SPEECH_DBFS - speech_dbfs, PEAK_LIMIT_DBFS - peak_dbfs)
    return PreparedSample(
        wav=_to_wav(result * 10 ** (gain_db / 20)),
        source_seconds=len(audio) / SAMPLE_RATE,
        seconds=len(result) / SAMPLE_RATE,
        speech_seconds=speech_seconds,
        speech_dbfs=speech_dbfs,
        snr_db=_snr_db(power, speech),
        gain_db=gain_db,
    )


def prepare_sync(data: bytes) -> PreparedSample:
    """Raises SampleError when the sample cannot be used."""
    # Only numbers in the span. No exception text: it could carry data of the user.
    with _tracer.start_as_current_span(
        "voice.prepare", record_exception=False, set_status_on_exception=False
    ) as span:
        sample = _prepare(data)
        span.set_attribute("audio.source_seconds", sample.source_seconds)
        span.set_attribute("audio.seconds", sample.seconds)
        span.set_attribute("audio.speech_seconds", sample.speech_seconds)
        if sample.snr_db is not None:
            span.set_attribute("audio.snr_db", sample.snr_db)
        span.set_attribute("audio.gain_db", sample.gain_db)
        return sample


# One sample at a time, so speech streaming keeps its CPU on the small server.
_semaphore = asyncio.Semaphore(1)


async def prepare(data: bytes) -> PreparedSample:
    async with _semaphore:
        return await asyncio.to_thread(prepare_sync, data)
