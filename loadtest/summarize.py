"""Summarizes the load test runs. Method and limits: docs/goals.md.

    python loadtest/summarize.py loadtest/results/E1-20261022-120000

Per level: median and range (min to max) over the runs. No standard deviation: n = 3 is too small.
"""
import csv
import glob
import json
import math
import os
import statistics
import sys

# Real requests only. The other [..] TTS entries are measured from the same request.
REAL = ["/chats GET", "/chats PUT", "/stream/tts [headers]"]
# Mock TTS (E1, E2): we measure our own system only.
LIMITS = {"chats_p95_ms": 300, "tts_overhead_p95_ms": 100, "error_rate_pct": 1.0}
# Real TTS (E3): the whole chain. Mistral errors are counted separately and are not a limit.
LIMITS_REAL = {"chats_p95_ms": 300, "tts_first_audio_p95_ms": 1500, "error_rate_pct": 1.0}
MAX_GENERATOR_CPU = 70.0


def read_json(path: str):
    with open(path) as f:
        return json.load(f)


def read_csv(path: str) -> list[dict]:
    with open(path) as f:
        return list(csv.DictReader(f))


def one_run(run_dir: str) -> dict:
    stats = {r["Name"]: r for r in read_csv(os.path.join(run_dir, "locust_stats.csv"))}
    meta = read_json(os.path.join(run_dir, "meta.json"))

    def get(name: str, col: str) -> float:
        return float(stats[name][col]) if name in stats else float("nan")

    real = meta.get("tts", "mock") == "real"
    requests = sum(get(n, "Request Count") for n in REAL)
    failures = sum(get(n, "Failure Count") for n in REAL)
    if real:  # "upstream: ..." failures come from Mistral, not from our own system
        failures -= upstream_failures(run_dir)
    resources = read_csv(os.path.join(run_dir, "resources.csv"))
    generator_cpu = max((float(r["locust_cpu_pct"]) for r in resources), default=0.0)
    problems = []
    if meta["locust_exit_code"] != 0:
        problems.append(f"locust exit code {meta['locust_exit_code']}")
    if generator_cpu > MAX_GENERATOR_CPU:
        problems.append(f"load generator CPU {generator_cpu:.0f} % > {MAX_GENERATOR_CPU:.0f} %")
    isolation = read_json(os.path.join(run_dir, "isolation.json"))
    if isolation["users_checked"] != meta["users"]:
        problems.append(f"isolation check ran for {isolation['users_checked']} of {meta['users']} users")
    result = {
        "users": meta["users"], "run": meta["run"],
        "chats_p95_ms": get("/chats GET", "95%"),
        "tts_overhead_p95_ms": get("/stream/tts [overhead]", "95%"),
        "tts_first_audio_p95_ms": get("/stream/tts [first audio byte]", "95%"),
        "error_rate_pct": 100 * failures / requests if requests else float("nan"),
        "requests": requests,
        "throughput_rps": sum(get(n, "Requests/s") for n in REAL),
        "isolation_violations": len(isolation["violations"]),
        "isolation_details": "; ".join(isolation["violations"]),
        "backend_cpu_max_pct": max((float(r["backend_cpu_pct"]) for r in resources), default=0.0),
        "backend_rss_max_mb": max((float(r["backend_rss_mb"]) for r in resources), default=0.0),
        "generator_cpu_max_pct": generator_cpu,
        "problems": problems,
    }
    if real:
        result.update(real_run_numbers(run_dir, meta, problems))
    return result


def upstream_failures(run_dir: str) -> int:
    path = os.path.join(run_dir, "locust_failures.csv")
    if not os.path.exists(path):
        return 0
    return sum(int(r["Occurrences"]) for r in read_csv(path) if r["Error"].startswith("upstream:"))


def real_run_numbers(run_dir: str, meta: dict, problems: list) -> dict:
    """Numbers only the real-TTS setup has: server side first audio, Mistral errors, retries."""
    nan = float("nan")
    path = os.path.join(run_dir, "tts_usage.json")
    if meta.get("aborted"):
        problems.append(f"run aborted: {meta['aborted']}")
    if not os.path.exists(path):
        problems.append("tts_usage.json is missing")
        usage = {}
    else:
        usage = read_json(path)
    errors = usage.get("mistral_errors", {})
    metrics_path = os.path.join(run_dir, "mistral_metrics.json")
    metrics = read_json(metrics_path) if os.path.exists(metrics_path) else {}
    counter = metrics.get("mistral_429_total")
    return {
        "first_audio_server_p50_ms": usage.get("first_audio_ms_p50") or nan,
        "first_audio_server_p95_ms": usage.get("first_audio_ms_p95") or nan,
        "mistral_429": errors.get("429", 0), "mistral_5xx": errors.get("5xx", 0),
        "mistral_network": errors.get("network", 0),
        # Mistral said 429, the backend retried and the user never saw it
        "hidden_429": (counter - usage.get("rows_429_whole_run", 0)) if counter is not None else nan,
        "retries": metrics.get("retries", nan),
        "max_concurrency": usage.get("max_concurrency", nan),
        "chars_whole_run": usage.get("chars_whole_run", 0),
    }


def spread(values: list[float], unit: str = "", digits: int = 0) -> str:
    v = [x for x in values if not math.isnan(x)]  # drop NaN
    if not v:
        return "n/a"
    f = f"{{:.{digits}f}}"
    return f"{f.format(statistics.median(v))}{unit} ({f.format(min(v))} to {f.format(max(v))})"


def verdict(level_runs: list[dict], limits: dict = LIMITS) -> str:
    """Only the limits of the given setup count. A limit without any value cannot pass: it is "n/a"."""
    bad = []
    for key, limit in limits.items():
        values = [r[key] for r in level_runs if not math.isnan(r[key])]
        if not values:
            bad.append(f"{key} n/a")
        elif statistics.median(values) >= limit:
            bad.append(key)
    if sum(r["isolation_violations"] for r in level_runs) > 0:
        bad.append("isolation")
    return "PASS" if not bad else "FAIL: " + ", ".join(bad)


def mock_table(runs: list[dict]) -> list[str]:
    lines = [
        "| Users | Runs | p95 `/chats` | p95 TTS overhead | Errors | Throughput | Isolation violations | Backend CPU max | Verdict |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for users in sorted({r["users"] for r in runs}):
        level = [r for r in runs if r["users"] == users]
        ok = [r for r in level if not r["problems"]]
        if not ok:
            lines.append(f"| {users} | 0 of {len(level)} valid | | | | | | | INVALID |")
            continue
        lines.append(
            f"| {users} | {len(ok)} of {len(level)} | {spread([r['chats_p95_ms'] for r in ok], ' ms')} "
            f"| {spread([r['tts_overhead_p95_ms'] for r in ok], ' ms')} "
            f"| {spread([r['error_rate_pct'] for r in ok], ' %', 2)} "
            f"| {spread([r['throughput_rps'] for r in ok], ' req/s', 1)} "
            f"| {sum(r['isolation_violations'] for r in ok):.0f} "
            f"| {spread([r['backend_cpu_max_pct'] for r in ok], ' %')} | {verdict(ok)} |")
    return lines


def real_table(runs: list[dict]) -> list[str]:
    lines = [
        "| Users | Runs | p95 `/chats` | p95 first audio (client) | First audio (server) p50 / p95 "
        "| Mistral errors 429 / 5xx / network | Hidden 429 | Retries | Own errors | Max concurrency "
        "| Chars per run | Isolation violations | Verdict |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for users in sorted({r["users"] for r in runs}):
        level = [r for r in runs if r["users"] == users]
        ok = [r for r in level if not r["problems"]]
        if not ok:
            lines.append(f"| {users} | 0 of {len(level)} valid | | | | | | | | | | | INVALID |")
            continue

        def total(key):  # sum over the runs; NaN (unknown) counts as 0
            return sum(r[key] for r in ok if not math.isnan(r[key]))
        lines.append(
            f"| {users} | {len(ok)} of {len(level)} | {spread([r['chats_p95_ms'] for r in ok], ' ms')} "
            f"| {spread([r['tts_first_audio_p95_ms'] for r in ok], ' ms')} "
            f"| {spread([r['first_audio_server_p50_ms'] for r in ok], ' ms')} / "
            f"{spread([r['first_audio_server_p95_ms'] for r in ok], ' ms')} "
            f"| {total('mistral_429'):.0f} / {total('mistral_5xx'):.0f} / {total('mistral_network'):.0f} (sum of runs) "
            f"| {total('hidden_429'):.0f} (sum) | {total('retries'):.0f} (sum) "
            f"| {spread([r['error_rate_pct'] for r in ok], ' %', 2)} "
            f"| {max((r['max_concurrency'] for r in ok if not math.isnan(r['max_concurrency'])), default=0):.0f} "
            f"| {spread([r['chars_whole_run'] for r in ok])} "
            f"| {sum(r['isolation_violations'] for r in ok):.0f} | {verdict(ok, LIMITS_REAL)} |")
    return lines


def real_footer(runs: list[dict], meta: dict) -> list[str]:
    used = sum(r["chars_whole_run"] for r in runs)
    return ["", f"Limits (goals.md G6, at 20 users): p95 first audio (client) < {LIMITS_REAL['tts_first_audio_p95_ms']} ms, "
            f"own errors < {LIMITS_REAL['error_rate_pct']} %, p95 `/chats` < {LIMITS_REAL['chats_p95_ms']} ms, "
            "isolation violations = 0. Mistral errors are counted separately and are not a limit.",
            "Hidden 429: Mistral answered 429 and the backend retried, so the user did not see it "
            "(backend counter minus 429 rows in tts_usage).",
            "", f"Characters of this series: {used} (cap {meta.get('max_chars_total')}), "
            "all runs, valid or not.", "", "Mistral billing check: ______"]


def main(result_dir: str) -> int:
    run_dirs = sorted(d for d in glob.glob(os.path.join(result_dir, "u*-run*")) if os.path.isdir(d))
    if not run_dirs:
        print(f"no runs found in {result_dir}")
        return 1
    runs = [one_run(d) for d in run_dirs]
    with open(os.path.join(result_dir, "runs.csv"), "w", newline="") as f:
        cols = [k for k in runs[0] if k != "problems"]
        w = csv.DictWriter(f, fieldnames=cols + ["problems"])
        w.writeheader()
        for r in runs:
            w.writerow({**r, "problems": "; ".join(r["problems"])})

    meta = read_json(os.path.join(run_dirs[0], "meta.json"))
    real = meta.get("tts", "mock") == "real"
    lines = [
        f"# Load test {meta['tag']}: summary", "",
        f"Commit `{meta['git_commit'][:8]}`{' (uncommitted changes)' if meta['git_dirty'] else ''}, "
        f"{meta['started'][:10]}, {meta['platform']}, {meta['cpu_count']} cores. {meta['setup']}.",
        (f"Real Mistral TTS, model {meta.get('tts_model')}, one shared cloned voice, seed {meta['seed']}, "
         if real else
         f"Mock TTS delay {meta['mock_first_audio_ms']} ms, seed {meta['seed']}, ")
        + f"{meta['ramp_seconds']} s ramp-up (discarded) + {meta['measure_seconds']} s measurement per run.",
        "Values: median over the runs, in brackets min to max.", "",
    ]
    lines += real_table(runs) if real else mock_table(runs)
    invalid = [f"users={r['users']} run={r['run']}: {'; '.join(r['problems'])}" for r in runs if r["problems"]]
    if real:
        lines += real_footer(runs, meta)
    else:
        lines += ["", f"Limits (goals.md, at 20 users): p95 `/chats` < {LIMITS['chats_p95_ms']} ms, "
                  f"p95 TTS overhead < {LIMITS['tts_overhead_p95_ms']} ms, errors < {LIMITS['error_rate_pct']} %, "
                  "isolation violations = 0."]
    if invalid:
        lines += ["", "Invalid runs (excluded):"] + [f"- {x}" for x in invalid]
    text = "\n".join(lines) + "\n"
    with open(os.path.join(result_dir, "summary.md"), "w") as f:
        f.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    sys.exit(main(sys.argv[1]))


def count_check(stored: int, saved: int, put_in_flight: bool) -> str | None:
    """Compares the messages in the database with the ones the client counted as saved.

    Returns None if they match, "unclear" if a PUT was cut off by the end of the run and
    the database holds the message or not (both are possible), otherwise "violation".
    """
    if stored == saved:
        return None
    if put_in_flight and stored == saved + 1:
        return "unclear"
    return "violation"
