"""The quality measures. Models are loaded from the cache folder only."""
import re
import unicodedata

import numpy as np
import onnxruntime
import torch
from faster_whisper import WhisperModel
from speechbrain.lobes.features import Fbank
from speechbrain.lobes.models.ECAPA_TDNN import ECAPA_TDNN

from data import ROOT, resample

_EPS = 1e-12


# --- Speaker similarity --------------------------------------------------------------------------

class Speaker:
    """ECAPA-TDNN (spkrec-ecapa-voxceleb). Built in code: hyperparams.yaml could execute code."""

    def __init__(self):
        self.features = Fbank(n_mels=80)
        self.model = ECAPA_TDNN(80, channels=[1024, 1024, 1024, 1024, 3072], kernel_sizes=[5, 3, 3, 3, 1],
                                dilations=[1, 2, 3, 4, 1], attention_channels=128, lin_neurons=192)
        state = torch.load(ROOT / "ecapa" / "embedding_model.ckpt", map_location="cpu", weights_only=True)
        self.model.load_state_dict(state, strict=True)
        self.model.eval()

    @torch.no_grad()
    def embed(self, audio: np.ndarray, rate: int) -> np.ndarray:
        """Unit length vector, so the dot product of two is their cosine similarity."""
        wave = torch.from_numpy(resample(audio, rate, 16_000).astype(np.float32).copy())[None, :]
        features = self.features(wave)
        features = features - features.mean(dim=1, keepdim=True)  # sentence mean normalisation
        vector = self.model(features)[0, 0].numpy()
        return vector / np.linalg.norm(vector)


# --- Signal distances ----------------------------------------------------------------------------

def _spectra(audio: np.ndarray, size: int = 768, hop: int = 192) -> np.ndarray:
    frames = np.lib.stride_tricks.sliding_window_view(audio.astype(np.float64), size)[::hop]
    return np.abs(np.fft.rfft(frames * np.hanning(size), axis=1)) ** 2


def log_spectral_distance(clean: np.ndarray, processed: np.ndarray, speech: np.ndarray, rate: int,
                          top_hz: float) -> tuple[float, float]:
    """LSD in dB on speech frames, below 4 kHz and from 4 kHz to top_hz. `speech` is one flag per
    sample. The processed signal is first set to the level of the clean one (on speech)."""
    power = np.mean(np.square(processed[speech], dtype=np.float64))
    processed = processed * np.sqrt(np.mean(np.square(clean[speech], dtype=np.float64)) / max(power, _EPS))
    a, b = _spectra(clean), _spectra(processed)
    voiced = np.lib.stride_tricks.sliding_window_view(speech, 768)[::192].mean(axis=1) > 0.5
    floor = a[voiced].max() * 1e-6  # 60 dB below the peak: silent bins must not dominate
    difference = (10 * np.log10((a[voiced] + floor) / (b[voiced] + floor))) ** 2
    hz = np.fft.rfftfreq(768, 1 / rate)
    bands = (hz < 4000, (hz >= 4000) & (hz <= top_hz))
    return tuple(float(np.mean(np.sqrt(difference[:, band].mean(axis=1)))) for band in bands)


def si_sdr(clean: np.ndarray, processed: np.ndarray) -> float:
    clean = clean.astype(np.float64) - np.mean(clean)
    processed = processed.astype(np.float64) - np.mean(processed)
    target = clean * (processed @ clean) / max(clean @ clean, _EPS)
    error = processed - target
    return float(10 * np.log10((target @ target + _EPS) / (error @ error + _EPS)))


# --- DNSMOS P.835 --------------------------------------------------------------------------------

_POLY = {  # official polynomial fit of DNS-Challenge/DNSMOS/dnsmos_local.py (not personalised)
    "sig": np.poly1d([-0.08397278, 1.22083953, 0.0052439]),
    "bak": np.poly1d([-0.13166888, 1.60915514, -0.39604546]),
    "ovr": np.poly1d([-0.06766283, 1.11546468, 0.04602535]),
}


class Dnsmos:
    def __init__(self):
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1
        # On a Mac, CoreML restricted to the CPU is 10x faster than the default and gives the same scores.
        # (CoreML with GPU was also fast but gave different scores, so it is not used.)
        providers = ["CPUExecutionProvider"]
        if "CoreMLExecutionProvider" in onnxruntime.get_available_providers():
            providers.insert(0, ("CoreMLExecutionProvider", {"MLComputeUnits": "CPUOnly"}))
        options.log_severity_level = 3
        self.session = onnxruntime.InferenceSession(
            str(ROOT / "dnsmos" / "sig_bak_ovr.onnx"), options, providers=providers)

    def score(self, audio: np.ndarray, rate: int) -> dict:
        audio = resample(audio, rate, 16_000).astype(np.float32)
        length = int(9.01 * 16_000)
        while len(audio) < length:  # as in the official script: repeat short clips
            audio = np.append(audio, audio)
        scores = []
        for hop in range(int(np.floor(len(audio) / 16_000) - 9.01) + 1):
            segment = audio[hop * 16_000:int((hop + 9.01) * 16_000)]
            if len(segment) >= length:
                raw = self.session.run(None, {"input_1": segment[None, :]})[0][0]
                scores.append([_POLY[name](value) for name, value in zip(("sig", "bak", "ovr"), raw)])
        return dict(zip(("sig", "bak", "ovr"), map(float, np.mean(scores, axis=0))))


# --- Speech recognition --------------------------------------------------------------------------

class Recogniser:
    def __init__(self):
        self.model = WhisperModel(str(ROOT / "whisper-small"), device="cpu", compute_type="float32",  # int8 is 2.5x slower on a Mac
                                  cpu_threads=1, local_files_only=True)

    def transcribe(self, audio: np.ndarray, rate: int, word_times: bool = False) -> tuple[str, list]:
        """Returns the text and, with word_times, (start, end) of every word."""
        segments, _ = self.model.transcribe(
            resample(audio, rate, 16_000).astype(np.float32), language="de", beam_size=1, temperature=0.0,
            condition_on_previous_text=False, word_timestamps=word_times)
        segments = list(segments)
        words = [(w.start, w.end) for s in segments for w in s.words or []]
        return " ".join(s.text for s in segments), words


def normalise(text: str) -> str:
    """Lower case, no punctuation, single spaces. Umlauts stay, "ß" becomes "ss"."""
    text = unicodedata.normalize("NFC", text).casefold()
    return " ".join(re.sub(r"[^\w\s]|_", " ", text).split())


def edit_distance(a, b) -> int:
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (x != y)))
        previous = current
    return previous[-1]


def error_rate(reference: str, hypothesis: str, characters: bool = False) -> float:
    """WER (words) or CER (characters) in percent."""
    a, b = normalise(reference), normalise(hypothesis)
    if not characters:
        a, b = a.split(), b.split()
    return 100 * edit_distance(a, b) / len(a)


# --- Speech detection ----------------------------------------------------------------------------

def recall_false_alarm(truth: np.ndarray, found: np.ndarray) -> tuple[float, float]:
    """Frame flags: share of true speech that was found, share of non speech marked as speech."""
    n = min(len(truth), len(found))
    truth, found = truth[:n], found[:n]
    recall = float(found[truth].mean()) if truth.any() else float("nan")
    false_alarm = float(found[~truth].mean()) if (~truth).any() else float("nan")
    return recall, false_alarm
