"""Processing time for 30 s of audio with at most 2 threads."""
import json
import platform
import time

import numpy as np

import data
import filters


def measure(work) -> None:
    clips = data.load_healthy()
    audio = filters.decode(np.concatenate([c.audio for c in clips[:4]])[:30 * 16_000], 16_000)
    steps = {f"filter {v}": lambda v=v: filters.apply(v, audio, threads=2) for v in filters.VARIANTS[1:] if v != "dfn_prod"}
    steps["decode (production, for comparison)"] = lambda: filters.decode(audio, filters.RATE)
    steps["trim and gain (production, for comparison)"] = lambda: filters.pipeline(audio)
    seconds = {}
    for name, step in steps.items():
        times = []
        for _ in range(5):
            start = time.perf_counter()
            step()
            times.append(time.perf_counter() - start)
        seconds[name] = float(np.median(times))
    machine = f"{platform.system()} {platform.machine()} (developer Mac, not the server)"
    (work / "timing.json").write_text(json.dumps({"machine": machine, "seconds": seconds}))
