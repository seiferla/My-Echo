"""Downloads the public data and models for the benchmark (about 1.4 GB, see README.md).

Everything goes to ~/.cache/myecho-audio-eval, outside the repo. Files that are complete are skipped.
Usage: python download.py
"""
import hashlib
import json
import os
import stat
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path.home() / ".cache" / "myecho-audio-eval"

# Saarbruecken Voice Database: German speakers with voice disorders (CC-BY 4.0)
SVD = [
    "Psychogene Aphonie", "Hypotone Dysphonie", "Hypofunktionelle Dysphonie", "Dysarthrophonie",
    "Amyotrophe Lateralsklerose", "Taschenfaltenstimme", "Morbus Parkinson",
]
DEMAND = ["STRAFFIC_16k", "PCAFETER_16k", "DLIVING_16k"]  # background noise (CC-BY 4.0)
HF = "https://huggingface.co"
WHISPER = ["config.json", "model.bin", "tokenizer.json", "vocabulary.txt"]
ECAPA = ["classifier.ckpt", "embedding_model.ckpt", "hyperparams.yaml", "label_encoder.txt", "mean_var_norm_emb.ckpt"]


def _open(url: str):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "audio-eval"}), timeout=60)


def _zenodo(record: int, names: list[str], folder: str) -> list[tuple[str, Path, str | None]]:
    files = {f["key"]: f for f in json.load(_open(f"https://zenodo.org/api/records/{record}"))["files"]}
    return [
        (f"https://zenodo.org/api/records/{record}/files/{urllib.parse.quote(name)}.zip/content",
         ROOT / folder / f"{name}.zip", files[f"{name}.zip"]["checksum"])
        for name in names
    ]


def _jobs() -> list[tuple[str, Path, str | None]]:
    return [
        (f"{HF}/datasets/facebook/multilingual_librispeech/resolve/main/german/1_hours-00000-of-00001.parquet",
         ROOT / "mls" / "german_1h.parquet", None),
        *_zenodo(16874898, SVD, "svd"),
        *_zenodo(1227121, DEMAND, "demand"),
        ("https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/deep-filter-0.5.6-aarch64-apple-darwin",
         ROOT / "deep-filter" / "deep-filter", None),
        *[(f"{HF}/speechbrain/spkrec-ecapa-voxceleb/resolve/main/{f}", ROOT / "ecapa" / f, None) for f in ECAPA],
        *[(f"{HF}/Systran/faster-whisper-small/resolve/main/{f}", ROOT / "whisper-small" / f, None) for f in WHISPER],
        ("https://raw.githubusercontent.com/microsoft/DNS-Challenge/master/DNSMOS/DNSMOS/sig_bak_ovr.onnx",
         ROOT / "dnsmos" / "sig_bak_ovr.onnx", None),
    ]


def _fetch(job: tuple[str, Path, str | None]) -> str:
    url, path, checksum = job
    if path.exists():
        return f"exists  {path.relative_to(ROOT)}"
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    md5 = hashlib.md5(usedforsecurity=False)  # Zenodo publishes MD5 checksums
    size = 0
    with _open(url) as response, open(part, "wb") as out:
        expected = response.headers.get("Content-Length")
        while chunk := response.read(1 << 20):
            out.write(chunk)
            md5.update(chunk)
            size += len(chunk)
    if expected and size != int(expected):
        raise RuntimeError(f"{path.name}: got {size} of {expected} bytes")
    if checksum and checksum != f"md5:{md5.hexdigest()}":
        raise RuntimeError(f"{path.name}: wrong checksum")
    os.replace(part, path)
    return f"ok      {path.relative_to(ROOT)}  {size / 1e6:.0f} MB{'  checksum ok' if checksum else ''}"


if __name__ == "__main__":
    with ThreadPoolExecutor(4) as pool:
        for line in pool.map(_fetch, _jobs()):
            print(line, flush=True)
    binary = ROOT / "deep-filter" / "deep-filter"
    binary.chmod(binary.stat().st_mode | stat.S_IXUSR)
