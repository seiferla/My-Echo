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

- **One isolation hit:** in the first 80-user run 2, one user had 19 messages stored and 20 saved (one message missing, no foreign data). It did not happen in the 3 re-runs. Likely cause: the client counts a message before its PUT is done, and the run stopped in between. This is not proven. The raw data of that run is kept in `results/E1-20261219-180313/u080-run2/`.
- **One machine:** generator, backend and database share the Mac. The numbers are a first baseline. goals.md asks for a separate load generator VM for final numbers.
- **E2 (Supabase Cloud) is not done.** The difference E2 − E1 (cost of the managed database) is still missing. Check Supabase's terms for load tests first (ADR 0002).
- **Scaling efficiency (2 instances, goal ≥ 1.6) is not done.** It needs a tipping point first.
- `DB_POOL_MAX` (default 5) is not written to `meta.json`. goals.md wants the pool size noted for E2.
- `run_baseline.py` always exits with 0. Read the printed lines or `summary.md`.
