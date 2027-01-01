"""Runs the load test levels as described in docs/goals.md.

    python loadtest/run_baseline.py                      # levels 5, 10, 20, 3 runs each, 1 min ramp-up + 5 min measurement
    python loadtest/run_baseline.py --quick              # short run to test the setup (not committed)
    python loadtest/run_baseline.py --users 40 80 160    # stress test
    python loadtest/run_baseline.py --tag E3 --tts real  # whole chain with real Mistral TTS (costs money, see README)

Per run: start a fresh backend (mock or real TTS), prepare users and tokens, run Locust, stop the
backend. CPU and memory of backend and Locust are logged; a run is invalid if Locust uses
more than 70 % CPU. Needs a running Supabase stack (`npx supabase start`) or SUPABASE_* and
DATABASE_URL in the environment.
"""
import argparse
import datetime
import json
import os
import platform
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Fixed on purpose: the backend is always a local process started by this script.
BACKEND_PORT = 4455
RESULTS_DIR = os.path.join(os.path.realpath(ROOT), "loadtest", "results")
SETUP_TAGS = {"E1": "E1", "E2": "E2", "E3": "E3"}
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prepare  # noqa: E402
import summarize  # noqa: E402
import usage  # noqa: E402

# Real TTS (setup E3)
CHARS_PER_REQUEST = 47      # average text length of the load test mix
SECONDS_PER_REQUEST = 16.5  # one request per user (think time 10-20 s plus the request itself)
QUOTA_PER_USER = 12000      # TTS_QUOTA_CHARS_PER_MONTH of the backend: a last backstop per user
WATCHDOG_SECONDS = 10


def read_json(path: str):
    with open(path) as f:
        return json.load(f)


def write_json(path: str, data) -> None:
    with open(path, "w") as f:
        json.dump(data, f, indent=2)


def sh(*cmd) -> str:
    try:
        return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True).stdout.strip()
    except OSError:
        return ""


def wait_for(url: str, seconds: int = 30) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            urllib.request.urlopen(url, timeout=2).read()
            return
        except OSError:
            time.sleep(0.5)
    raise SystemExit(f"backend did not become ready at {url}")


def ps(pid: int) -> tuple[float, float]:
    out = sh("ps", "-o", "%cpu=,rss=", "-p", str(pid)).split()
    return (float(out[0]), float(out[1]) / 1024) if len(out) == 2 else (0.0, 0.0)


class ResourceLog(threading.Thread):
    """Writes CPU (% of one core) and memory (MB) of backend and Locust every 5 s."""

    def __init__(self, path: str, backend_pid: int):
        super().__init__(daemon=True)
        self.path, self.backend_pid, self.locust_pid, self.stop = path, backend_pid, None, threading.Event()

    def run(self):
        start = time.time()
        with open(self.path, "w") as f:
            f.write("seconds,backend_cpu_pct,backend_rss_mb,locust_cpu_pct,locust_rss_mb\n")
            while not self.stop.wait(5):
                b_cpu, b_mem = ps(self.backend_pid)
                l_cpu, l_mem = ps(self.locust_pid) if self.locust_pid else (0.0, 0.0)
                f.write(f"{time.time() - start:.0f},{b_cpu},{b_mem:.1f},{l_cpu},{l_mem:.1f}\n")
                f.flush()


def _read_saved_state(run_dir: str, index: int) -> tuple[int | None, bool]:
    """Messages Locust saved for the user and whether a PUT was running at the stop. (None, False) = no state file."""
    state_path = os.path.join(run_dir, "state", f"user-{index:03d}.json")
    state = read_json(state_path) if os.path.exists(state_path) else None
    return (state["saved_messages"], bool(state.get("put_in_flight"))) if state else (None, False)


def _fetch_chats(port: int, token: str) -> list:
    """Reads the chats of one user from the backend. Raises OSError if that fails."""
    request = urllib.request.Request(f"http://127.0.0.1:{port}/chats", headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read())


def _check_user(index: int, chats: list, saved: int | None, in_flight: bool) -> tuple[list[str], list[str]]:
    """Pure check of one user: returns (violations, unclear). No I/O."""
    violations = []
    unclear = []  # a PUT was cut off by the end of the run: not a violation, but listed
    marker = f"LT{index:03d}-"
    if any(c["id"] != f"lt-{index:03d}" for c in chats):
        violations.append(f"user {index}: sees a chat that is not their own")
    if any(not m["content"].startswith(marker) for c in chats for m in c["messages"]):
        violations.append(f"user {index}: sees a message with a foreign marker")
    if saved is None:
        violations.append(f"user {index}: no saved state from Locust")
        return violations, unclear
    stored = sum(len(c["messages"]) for c in chats)
    verdict = summarize.count_check(stored, saved, in_flight)
    if verdict == "violation":
        violations.append(f"user {index}: {stored} messages stored, {saved} saved"
                          f" (PUT in flight at stop: {in_flight})")
    elif verdict == "unclear":
        unclear.append(f"user {index}: {stored} messages stored, {saved} counted, PUT cut off at stop")
    return violations, unclear


def verify_isolation(run_dir: str, tokens_path: str, port: int) -> dict:
    """Each user reads their chats. They must see only their own chat, only messages with
    their own marker, and exactly as many as they saved (nothing lost, nothing foreign)."""
    violations = []
    unclear = []
    tokens = read_json(tokens_path)
    for user in tokens:
        index = user["index"]
        saved, in_flight = _read_saved_state(run_dir, index)
        try:
            chats = _fetch_chats(port, user["token"])
        except OSError as e:
            violations.append(f"user {index}: could not read chats ({e})")
            continue
        user_violations, user_unclear = _check_user(index, chats, saved, in_flight)
        violations += user_violations
        unclear += user_unclear
    result = {"users_checked": len(tokens), "violations": violations, "unclear_at_stop": unclear}
    write_json(os.path.join(run_dir, "isolation.json"), result)
    return result


def is_local(url: str) -> bool:
    return url.startswith(("http://127.0.0.1", "http://localhost", "http://[::1]"))


def _check_e1(tts: str, local: bool) -> str | None:
    if tts != "mock":
        return "tag E1 uses the mock TTS: remove --tts real"
    if not local:
        return ("tag E1 is the local baseline, but SUPABASE_URL points to a cloud project: "
                "unset the variables or use --tag E2")
    return None


def _check_e2(tts: str, local: bool) -> str | None:
    if tts != "mock":
        return "tag E2 uses the mock TTS: remove --tts real"
    if local:
        return ("tag E2 needs a cloud project: set SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, "
                "SUPABASE_SECRET_KEY and DATABASE_URL (see README, section E2)")
    return None


def _check_e3(tts: str, local: bool, has_key: bool, has_voice: bool) -> str | None:
    if tts != "real":
        return "tag E3 is the real TTS test: add --tts real"
    if local:
        return "tag E3 needs a cloud project (like E2): source loadtest/.env.e2 first"
    if not has_key:
        return "tag E3 needs TTS_API_KEY in the environment (add it to loadtest/.env.e2 and source it)"
    if not has_voice:
        return "tag E3 needs the shared voice: run prepare.py voice-create first (see README, section E3)"
    return None


def check_setup(tag: str, tts: str, local: bool, has_key: bool, has_voice: bool) -> str | None:
    """Returns an error text if tag, TTS mode and environment do not fit together, else None."""
    if tag.startswith("E1"):
        return _check_e1(tts, local)
    if tag.startswith("E2"):
        return _check_e2(tts, local)
    if tag.startswith("E3"):
        return _check_e3(tts, local, has_key, has_voice)
    if tts == "real":
        return "real TTS is only allowed with tag E3"
    return None


def estimate_chars(levels: list[int], runs: int, ramp: int, measure: int) -> int:
    """Worst case: all users speak during the whole run (also the ramp-up, which is billed too)."""
    return round(sum(users * runs * (ramp + measure) / SECONDS_PER_REQUEST * CHARS_PER_REQUEST for users in levels))


def confirm_cost(args) -> None:
    estimate = estimate_chars(args.users, args.runs, args.ramp, args.measure)
    print(f"Real Mistral TTS costs money. Estimate for all runs: about {estimate} characters "
          f"(cap per series {args.max_chars_total}, per run {args.max_chars_run}).", flush=True)
    if estimate > args.max_chars_total:
        raise SystemExit("estimate is above --max-chars-total: use fewer users or runs, or raise the cap on purpose")
    if not args.yes_cost and input("Type yes to continue: ").strip().lower() != "yes":
        raise SystemExit("cancelled")


def backend_environment(args, settings: dict, metrics_token: str) -> dict:
    env = {
        **os.environ,
        "RATE_LIMIT_TTS": args.rate_limit,
        "DB_POOL_MAX": str(args.db_pool_max),  # explicit: goals.md wants the pool size in the report
        "DATABASE_URL": settings["DATABASE_URL"],
        "SUPABASE_URL": settings["SUPABASE_URL"],
    }
    if args.tts == "real":
        for name in [k for k in env if k.startswith("MOCK_")]:
            del env[name]
        env.update({
            "TTS_PROVIDER": "mistral",  # TTS_API_KEY stays in the environment
            "TTS_QUOTA_CHARS_PER_MONTH": str(QUOTA_PER_USER),
            "METRICS_TOKEN": metrics_token,  # without it /metrics stays closed
        })
    else:
        env.update({
            "TTS_PROVIDER": "mock",
            "MOCK_TTS_FIRST_AUDIO_MS": str(args.mock_delay_ms),
            "MOCK_TTS_CHUNK_MS": str(args.mock_chunk_ms),
            "TTS_QUOTA_CHARS_PER_MONTH": "0",  # never block a load test
        })
        env.pop("TTS_API_KEY", None)  # proves that the mock needs no Mistral key
    return env


def check_mistral_health(port: int) -> None:
    """The backend's /health asks Mistral (cheap call). Stops early if the key does not work."""
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=10) as response:
        health = json.loads(response.read())
    if health.get("status") != "ok":
        raise SystemExit(f"Mistral health check failed: {health.get('status')} {health.get('message', '')}")


def parse_counter(metrics_text: str, name: str) -> float | None:
    for line in metrics_text.splitlines():
        if line.startswith(name + " "):
            return float(line.split()[-1])
    return None


def read_429_counter(port: int, token: str) -> float | None:
    """mistral_429_total of the backend (/metrics needs the token). None if it cannot be read."""
    request = urllib.request.Request(f"http://127.0.0.1:{port}/metrics", headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return parse_counter(response.read().decode(), "mistral_429_total")
    except OSError:
        return None


def count_retries(lines) -> int:
    """How often the backend waited and retried because Mistral was busy (log lines 'retry 1/3')."""
    return sum(1 for line in lines if re.search(r"Mistral busy, retry \d+/", line))


class Watchdog(threading.Thread):
    """Real TTS only: stops Locust if the run gets too expensive or Mistral fails too often."""

    def __init__(self, settings: dict, user_ids: list[str], since, locust, max_chars_run: int):
        super().__init__(daemon=True)
        self.settings, self.user_ids, self.since = settings, user_ids, since
        self.locust, self.max_chars_run = locust, max_chars_run
        self.reason: str | None = None
        self.stop = threading.Event()

    def check(self) -> None:
        reason = usage.abort_reason(usage.fetch_rows(self.settings, self.user_ids, self.since), self.max_chars_run)
        if reason and not self.reason:
            self.reason = reason
            print(f"  ABORT ({reason}): stopping Locust", flush=True)
            self.locust.terminate()

    def run(self):
        while not self.stop.wait(WATCHDOG_SECONDS):
            try:
                self.check()
            except Exception as e:  # a failed check must not kill the run, the next one tries again
                print(f"  watchdog check failed: {type(e).__name__}", flush=True)


def utc(moment) -> str:
    return moment.astimezone(datetime.timezone.utc).isoformat(timespec="seconds")


def _start_locust(args, users: int, tokens_path: str, run_dir: str, locust_log) -> subprocess.Popen:
    spawn_rate = users / args.ramp
    return subprocess.Popen(
        [sys.executable, "-m", "locust", "-f", os.path.join(ROOT, "loadtest", "locustfile.py"),
         "--headless", "-u", str(users), "-r", f"{spawn_rate:.4f}",
         "--run-time", f"{args.ramp + args.measure}s", "--reset-stats", "--stop-timeout", "30",
         "--csv", os.path.join(run_dir, "locust"), "--csv-full-history",
         "--host", f"http://127.0.0.1:{BACKEND_PORT}", "--loglevel", "WARNING"],
        cwd=ROOT, env={**os.environ, "LOADTEST_TOKENS": tokens_path, "LOADTEST_SEED": str(args.seed),
                       "LOADTEST_STATE_DIR": os.path.join(run_dir, "state")},
        stdout=locust_log, stderr=subprocess.STDOUT)


def _final_watchdog_check(watchdog: "Watchdog") -> None:
    watchdog.stop.set()
    try:
        watchdog.check()  # a last look, in case the problem came after the last check
    except Exception as e:
        print(f"  last watchdog check failed: {type(e).__name__}", flush=True)


def _stop_backend(backend: subprocess.Popen) -> None:
    backend.terminate()
    try:
        backend.wait(timeout=10)
    except subprocess.TimeoutExpired:
        backend.kill()


def build_meta(args, settings: dict, users: int, run_no: int, code: int | None, backend_env: dict,
               aborted: str | None, run_start, run_end) -> dict:
    """The content of meta.json. run_start and run_end are only used for real TTS."""
    local = is_local(settings["SUPABASE_URL"])
    meta = {
        "tag": args.run_tag, "users": users, "run": run_no,
        "ramp_seconds": args.ramp, "measure_seconds": args.measure, "seed": args.seed,
        "mock_first_audio_ms": args.mock_delay_ms, "mock_chunk_ms": args.mock_chunk_ms,
        "rate_limit_tts": args.rate_limit, "locust_exit_code": code,
        "started": datetime.datetime.now().isoformat(timespec="seconds"),
        "git_commit": sh("git", "rev-parse", "HEAD"),
        "git_dirty": bool(sh("git", "status", "--porcelain", "--", "backend", "loadtest")),
        "python": sys.version.split()[0], "platform": platform.platform(), "cpu_count": os.cpu_count(),
        "db_pool_max": args.db_pool_max,
        "database": "local Supabase container" if local else "Supabase cloud",
        "db_note": args.db_note,  # e.g. plan, compute size and region of the cloud project
        "setup": ("backend (1 uvicorn worker) + local Supabase Postgres container + load generator on the SAME machine"
                  if local else
                  "backend (1 uvicorn worker) + load generator on THIS machine, database and auth in the Supabase cloud"),
    }
    if args.tts != "real":
        meta["tts"] = "mock"
        return meta
    meta.update({
        "tts": "real", "tts_model": backend_env.get("TTS_MODEL", "voxtral-mini-tts-3-0"),  # default of mistral_tts.py
        "voice": "shared-clone",  # never the voice id
        "max_chars_total": args.max_chars_total, "max_chars_run": args.max_chars_run,
        "run_start": utc(run_start), "measure_start": utc(run_start + datetime.timedelta(seconds=args.ramp)),
        "run_end": utc(run_end), "aborted": aborted,
        "mock_first_audio_ms": None, "mock_chunk_ms": None,
    })
    return meta


def _drive_run(args, settings, users: int, run_dir: str, tokens_path: str, user_ids: list[str],
               metrics_token: str, resources: ResourceLog, locust_log, out: dict) -> None:
    """Waits for the backend, runs Locust and checks isolation. Results go into `out`, so that
    run_once still sees the watchdog and times if a step fails."""
    real = args.tts == "real"
    wait_for(f"http://127.0.0.1:{BACKEND_PORT}/health")
    if real:
        check_mistral_health(BACKEND_PORT)
        out["run_start"] = usage.db_now(settings)  # database clock, like created_at in tts_usage
    resources.start()
    locust = _start_locust(args, users, tokens_path, run_dir, locust_log)
    resources.locust_pid = locust.pid
    if real:
        out["watchdog"] = Watchdog(settings, user_ids, out["run_start"], locust, args.max_chars_run)
        out["watchdog"].start()
    out["code"] = locust.wait()
    if real:
        out["run_end"] = usage.db_now(settings)
        _final_watchdog_check(out["watchdog"])
    out["isolation"] = verify_isolation(run_dir, tokens_path, BACKEND_PORT)
    if real:
        time.sleep(3)  # the backend writes the usage rows in the background
        out["counter_429"] = read_429_counter(BACKEND_PORT, metrics_token)  # before the backend stops


def run_once(args, settings, users: int, run_no: int, run_dir: str) -> str | None:
    """Runs one level once. Returns the abort reason (real TTS only) or None."""
    real = args.tts == "real"
    run_dir = os.path.realpath(run_dir)
    if not run_dir.startswith(RESULTS_DIR + os.sep):  # the name is built from command line values
        raise SystemExit(f"run folder must be inside {RESULTS_DIR}")
    os.makedirs(run_dir, exist_ok=True)
    tokens_path = os.path.join(run_dir, ".tokens.json")
    prepare.prepare(settings, users, tokens_path)
    user_ids = [t["user_id"] for t in read_json(tokens_path)]
    if real:
        prepare.assign_voice(settings, users)
    metrics_token = secrets.token_hex(16)
    backend_env = backend_environment(args, settings, metrics_token)
    out: dict = {}  # filled by _drive_run
    retries = None
    # "w+": after the backend has stopped, the log is read back from this same file object
    with open(os.path.join(run_dir, "backend.log"), "w+", errors="replace") as backend_log, \
         open(os.path.join(run_dir, "locust.log"), "w") as locust_log:
        backend = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "main:app", "--port", str(BACKEND_PORT)],
            cwd=os.path.join(ROOT, "backend"), env=backend_env, stdout=backend_log, stderr=subprocess.STDOUT)
        resources = ResourceLog(os.path.join(run_dir, "resources.csv"), backend.pid)
        try:
            _drive_run(args, settings, users, run_dir, tokens_path, user_ids, metrics_token, resources, locust_log, out)
        finally:
            resources.stop.set()
            if out.get("watchdog"):
                out["watchdog"].stop.set()
            _stop_backend(backend)
            if real:
                backend_log.seek(0)
                retries = count_retries(backend_log)
            if os.path.exists(tokens_path):
                os.remove(tokens_path)

    run_start, run_end, isolation = out.get("run_start"), out.get("run_end"), out["isolation"]
    aborted = out["watchdog"].reason if out.get("watchdog") else None
    write_json(os.path.join(run_dir, "meta.json"),
               build_meta(args, settings, users, run_no, out["code"], backend_env, aborted, run_start, run_end))
    if real:
        write_json(os.path.join(run_dir, "mistral_metrics.json"),
                   {"mistral_429_total": out["counter_429"], "retries": retries})
        usage.report(settings, run_dir, user_ids, run_start, run_start + datetime.timedelta(seconds=args.ramp), run_end)
    print(f"  users={users} run={run_no}: locust exit code {out['code']}, "
          f"isolation violations {len(isolation['violations'])}"
          + (f", ABORTED: {aborted}" if aborted else ""), flush=True)
    return aborted


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--users", type=int, nargs="+", default=[5, 10, 20])
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--ramp", type=int, default=60, help="seconds of ramp-up (values are discarded)")
    p.add_argument("--measure", type=int, default=300, help="seconds of measurement")
    p.add_argument("--mock-delay-ms", type=int, default=1500)
    p.add_argument("--mock-chunk-ms", type=int, default=20)
    p.add_argument("--rate-limit", default="100000/minute", help="RATE_LIMIT_TTS during the test")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--db-pool-max", type=int, default=5, help="DB_POOL_MAX of the backend (written to meta.json)")
    p.add_argument("--db-note", default="", help="free text for meta.json, e.g. 'Free plan, Nano, eu-central-2'")
    p.add_argument("--tag", default="E1", choices=list(SETUP_TAGS), help="E1 = backend + Postgres container, E2 = Supabase cloud, "
                                               "E3 = Supabase cloud + real Mistral TTS")
    p.add_argument("--tts", choices=["mock", "real"], default="mock", help="real = Mistral Voxtral, costs money (E3)")
    p.add_argument("--max-chars-total", type=int, default=80000, help="real TTS: refuse if the estimate is higher")
    p.add_argument("--max-chars-run", type=int, default=15000, help="real TTS: abort a run above this many characters")
    p.add_argument("--yes-cost", action="store_true", help="real TTS: do not ask for the interactive yes")
    p.add_argument("--quick", action="store_true", help="short test run, 1 run per level, 10 s ramp, 30 s measurement")
    args = p.parse_args()
    # name in the folder and in meta.json, taken from our own table and not from the command line text
    args.run_tag = SETUP_TAGS[args.tag]
    if args.quick:
        args.runs, args.ramp, args.measure = 1, 10, 30
        args.run_tag = f"quick-{args.run_tag}"

    out = os.path.join(ROOT, "loadtest", "results", f"{args.run_tag}-{datetime.datetime.now():%Y%m%d-%H%M%S}")
    settings = prepare.load_settings(ROOT)
    error = check_setup(args.tag, args.tts, is_local(settings["SUPABASE_URL"]),
                        bool(os.getenv("TTS_API_KEY")), os.path.exists(prepare.VOICE_FILE))
    if error:
        raise SystemExit(error)
    if args.tts == "real":
        confirm_cost(args)
    total = len(args.users) * args.runs * (args.ramp + args.measure + 45) / 60
    print(f"results: {out}\nlevels {args.users}, {args.runs} run(s) each, about {total:.0f} minutes", flush=True)
    for users in args.users:
        for run_no in range(1, args.runs + 1):
            if run_once(args, settings, users, run_no, os.path.join(out, f"u{int(users):03d}-run{int(run_no)}")):
                print("series stopped: the remaining runs are skipped")
                print(f"Summary: python loadtest/summarize.py {out}")
                return 1
    print(f"done. Summary: python loadtest/summarize.py {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
