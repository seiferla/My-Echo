"""Server-side view of a real-TTS run (setup E3): reads the backend's own usage table.

The backend writes one row per TTS request to `tts_usage` (G7). After a run this module
reads the rows of the test users and writes `tts_usage.json` next to the Locust files.
The watchdog in run_baseline.py uses `abort_reason` while the run is still going.

Time note: `created_at` is the time the backend wrote the row (end of the request), taken
from the DATABASE clock. So run start and end are also read from the database (`db_now`),
and the Mac clock does not matter.
"""
import json
import math
import os
from datetime import datetime, timedelta

import prepare

MAX_ERROR_SHARE = 0.20  # watchdog: more than 20 % Mistral errors in the last rows = abort
ERROR_WINDOW = 50       # ... the last 50 rows
MIN_ROWS_FOR_SHARE = 10  # ... but not before there are at least 10 rows
EXTRA_SECONDS = 10      # rows of the last requests can appear a little after Locust has stopped


def error_kind(row: dict) -> str | None:
    """"429", "5xx", "network" (no HTTP status), "config" (other 4xx) or None if it is no provider error."""
    if row["status"] != "provider_error":
        return None
    code = row["http_status"]
    if code is None:
        return "network"
    if code == 429:
        return "429"
    if code >= 500:
        return "5xx"
    return "config"


def percentile(values: list[float], pct: float) -> float | None:
    """Nearest-rank percentile (same idea as Locust). None for an empty list."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(pct / 100 * len(ordered)) - 1)]


def max_concurrency(rows: list[dict]) -> int:
    """Most requests running at the same time. A request ran from created_at - duration_ms to created_at."""
    events = []
    for r in rows:
        end = r["created_at"].timestamp()
        events.append((end - r["duration_ms"] / 1000, 1))
        events.append((end, -1))
    events.sort()  # at the same moment, -1 (end) comes before +1 (start)
    running = peak = 0
    for _, step in events:
        running += step
        peak = max(peak, running)
    return peak


def stats(run_rows: list[dict], measure_start: datetime) -> dict:
    """Numbers for the measurement window (rows from measure_start on) and for the whole run."""
    rows = [r for r in run_rows if r["created_at"] >= measure_start]
    errors = {"429": 0, "5xx": 0, "network": 0, "config": 0}
    by_status: dict[str, int] = {}
    by_http: dict[str, int] = {}
    for r in rows:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
        if r["http_status"] is not None:
            by_http[str(r["http_status"])] = by_http.get(str(r["http_status"]), 0) + 1
        kind = error_kind(r)
        if kind:
            errors[kind] += 1
    first = [r["first_audio_ms"] for r in rows if r["first_audio_ms"] is not None]
    return {
        "requests": len(rows),
        "first_audio_ms_p50": percentile(first, 50),
        "first_audio_ms_p95": percentile(first, 95),
        "duration_ms_p95": percentile([r["duration_ms"] for r in rows], 95),
        "by_status": by_status,
        "by_http_status": by_http,
        "chars_all_rows": sum(r["chars"] for r in rows),
        "chars_ok_rows": sum(r["chars"] for r in rows if r["status"] == "ok"),
        "chars_whole_run": sum(r["chars"] for r in run_rows),  # includes the ramp-up: this is what was billed
        "mistral_errors": {k: errors[k] for k in ("429", "5xx", "network")},
        "mistral_errors_total": errors["429"] + errors["5xx"] + errors["network"],
        "config_errors": errors["config"],
        "rows_429_whole_run": sum(error_kind(r) == "429" for r in run_rows),
        "max_concurrency": max_concurrency(rows),
    }


def abort_reason(run_rows: list[dict], max_chars_run: int) -> str | None:
    """Watchdog rule. Returns "cost_cap", "mistral_errors" or None (carry on)."""
    if sum(r["chars"] for r in run_rows) > max_chars_run:
        return "cost_cap"
    if any(error_kind(r) == "config" for r in run_rows):  # wrong key or voice: every next run fails too
        return "mistral_errors"
    last = run_rows[-ERROR_WINDOW:]
    bad = sum(error_kind(r) in ("429", "5xx", "network") for r in last)
    if len(last) >= MIN_ROWS_FOR_SHARE and bad / len(last) > MAX_ERROR_SHARE:
        return "mistral_errors"
    return None


def db_now(settings: dict) -> datetime:
    """Current time of the database (timezone-aware)."""
    return prepare._with_db(settings, lambda conn: conn.fetchval("SELECT now()"))


def fetch_rows(settings: dict, user_ids: list[str], since: datetime, until: datetime | None = None) -> list[dict]:
    """Mistral rows of the given users with since <= created_at <= until, oldest first."""
    until = until or since + timedelta(days=1)

    async def action(conn):
        records = await conn.fetch(
            "SELECT created_at, chars, status, http_status, duration_ms, first_audio_ms "
            "FROM public.tts_usage WHERE user_id = ANY($1::uuid[]) AND provider = 'mistral' "
            "AND created_at >= $2 AND created_at <= $3 ORDER BY created_at",
            user_ids, since, until)
        return [dict(r) for r in records]
    return prepare._with_db(settings, action)


def report(settings: dict, run_dir: str, user_ids: list[str],
           run_start: datetime, measure_start: datetime, run_end: datetime) -> dict:
    """Reads the rows of the run and writes tts_usage.json."""
    rows = fetch_rows(settings, user_ids, run_start, run_end + timedelta(seconds=EXTRA_SECONDS))
    result = stats(rows, measure_start)
    with open(os.path.join(run_dir, "tts_usage.json"), "w") as f:
        json.dump(result, f, indent=2)
    return result
