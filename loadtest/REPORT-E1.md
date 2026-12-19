# Load test E1: report (goal G5, issues #213, #218)

Date: 2026-12-19. Code: commit `4910103a`. Method: [docs/goals.md](../docs/goals.md), section "Load test method".

## Setup

- E1 = backend (1 Uvicorn worker) + local Supabase Postgres container + Locust, all on **one Mac** (macOS arm64, 11 cores).
- Mock TTS (first audio after 1500 ms), seed 42, 60 s ramp-up (discarded) + 300 s measurement, 3 runs per level.
- Each user sends one message every 10 to 20 s. Tokens are issued before the run.
- Local Supabase was started with `npx supabase start -x vector` (the `vector` log container does not get healthy on this Mac).
- For 40+ users the local login limit was raised from 30 to 1000 (`sign_in_sign_ups`). This was a local test setting and is not in the repo.

## Results (median over 3 runs)

| Users | p95 `/chats` | p95 TTS overhead | Errors | Throughput | Backend CPU max | Isolation violations |
|---|---|---|---|---|---|---|
| 5 | 18 ms | 8 ms | 0 % | 0.8 req/s | 4 % | 0 |
| 10 | 17 ms | 8 ms | 0 % | 1.5 req/s | 5 % | 0 |
| **20** | **16 ms** | **8 ms** | **0 %** | **3.0 req/s** | 9 % | **0** |
| 40 | 16 ms | 8 ms | 0 % | 6.0 req/s | 10 % | 0 |
| 80 (re-run) | 18 ms | 8 ms | 0 % | 11.9 req/s | 18 % | 0 |
| 160 | 15 ms | 8 ms | 0 % | 23.8 req/s | 23 % | 0 |

Raw data: `results/E1-20261219-165403/` (5/10/20), `results/E1-20261219-180313/` (40/80/160), `results/E1-20261219-193233/` (80, re-run).

## Limits at 20 users (E1 only, E2 is still open)

| Metric | Limit | Result |
|---|---|---|
| p95 `GET /chats` | < 300 ms | 16 ms, pass |
| p95 TTS overhead | < 100 ms | 8 ms, pass |
| Errors | < 1 % | 0 %, pass |
| Isolation violations | 0 | 0, pass |

## What this means

- **No tipping point up to 160 users.** Latency stays flat, throughput grows linearly (6.0, 11.9, 23.8 req/s), backend CPU stays at 23 % or less, and Locust CPU stays at 14 % or less (limit 70 %).
- The load is light: 160 users send only about 24 req/s. A tipping point needs more load per user (`LOADTEST_THINK_MIN` and `LOADTEST_THINK_MAX`) or more users.

## Open points and caveats

- **One isolation hit:** in the first 80-user run 2, one user had 19 messages stored and 20 saved (one message missing, no foreign data). It did not happen in the 3 re-runs. See "Escalated levels" below: the same pattern appears at 300+ users, and its cause is not confirmed yet. The raw data is in `results/E1-20261219-180313/u080-run2/`.
- **One machine:** generator, backend and database share the Mac. The numbers are a first baseline. goals.md asks for a separate load generator VM for final numbers.
- **E2 (Supabase Cloud) is not done.** The difference E2 − E1 (cost of the managed database) is still missing. Check Supabase's terms for load tests first (ADR 0002).
- **Scaling efficiency (2 instances, goal ≥ 1.6) is not done.** It needs a tipping point first.
- `DB_POOL_MAX` (default 5) is not written to `meta.json`. goals.md wants the pool size noted for E2.
- `run_baseline.py` always exits with 0. Read the printed lines or `summary.md`.

## Escalated levels: 300, 700, 1000 users (local, same setup)

Raw data: `results/E1-20261219-200419/`. Locust uses the same machine and stayed below 49 % CPU, so all 9 runs are valid for load.

| Users | p95 `/chats` | p95 TTS overhead | Errors | Throughput | Backend CPU max | Backend RSS | Locust CPU max |
|---|---|---|---|---|---|---|---|
| 300 | 16 ms | 7 ms | 0 % | 44.6 req/s | 25 to 30 % | 110 MB | 16 to 18 % |
| 700 | 12 ms | 5 ms | 0 % | 103.9 req/s | 37 to 60 % | 116 MB | 22 to 35 % |
| 1000 | 10 ms | 5 ms | 0 % | 148.4 req/s | 42 to 51 % | 121 MB | 34 to 49 % |

- **No tipping point up to 1000 users.** No errors, timeouts, 429, "too many open files" or pool errors. The single worker is at about 50 % of one core, so the limit is probably above 1500 to 2000 users (an estimate, not measured). The default `DB_POOL_MAX = 5` was enough.
- **`summary.md` says "FAIL: isolation" at all three levels.** All violations checked by hand (3 of 9 runs) have the same form: the database holds exactly one message less than the client counted. No chat or message of another user was ever seen. About 1 to 2 % of the users are affected at 300+ users (9, 25 and 56 users summed over 3 runs).
- **Cause not confirmed.** The first guess (a PUT still in flight at the end) does not fit well, because Locust already runs with `--stop-timeout 30`, and the affected users are spread over all indices. The database side looks correct: `upsert_chat` replaces chat and messages in one transaction.
- **Change in the harness (not yet validated by a run):** the client counts a message only after the server answered 200, and the state file records whether a PUT was still in flight at the end (`put_in_flight`). `isolation.json` now lists "PUT cut off at stop" cases separately (`unclear_at_stop`). A mismatch without such a cut-off PUT stays a violation and shows the flag in its text. Unit tests: `pytest loadtest`.
- **Next:** one run with 300 users using the changed harness. If violations remain with `PUT in flight at stop: False`, it is a real lost write and needs a look at the backend.
