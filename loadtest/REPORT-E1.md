# Load test report: E1, E2, E3 (goals G5 and G6, issues #213, #214, #218)

Date: 2026-12-19. Code: commit `4910103a`. Method: [docs/goals.md](../docs/goals.md), section "Load test method".

Raw logs and time series (`backend.log`, `locust.log`, `locust_stats_history.csv`, `resources.csv`, `state/`) are not in the repo. Each result folder keeps the summary, `meta.json`, the Locust statistics and `isolation.json`.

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

## Limits at 20 users (E1; E2 and E3 are below)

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
- **E2 (Supabase Cloud, mock TTS) was run at 100, 250 and 500 users**, see below. The 5, 10 and 20 user runs with the E2 − E1 difference are in their own section below.
- **Scaling efficiency (2 instances, goal ≥ 1.6) is not done.** It needs a tipping point first. One instance is enough far beyond the target of 20 users, so it is not planned.
- `DB_POOL_MAX` (default 5) is written to `meta.json` for E2 and E3, not in the older E1 folders.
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

## E3: whole chain (Supabase cloud + real Mistral Voxtral), 5/10/20 users

Date: 2026-12-19, evening. Raw data: `results/E3-20261219-224502/` (smoke test not kept).

**Setup.** Backend (1 Uvicorn worker) and Locust on one Mac, over the home network. Database and auth in a Supabase **test project, Free plan, Nano compute, Zurich (`eu-central-2`)**. Production is in Ireland (`eu-west-1`) on a Free plan too, so the region differs. Real TTS: model `voxtral-mini-tts-3-0` with **one cloned voice shared by all test users** (the sample is the owner's own voice, used with consent; this breaks the rule "no user uses another user's voice" on purpose). 30 s ramp-up + 180 s measurement, 3 runs per level, seed 42, `DB_POOL_MAX = 5`. Shorter windows than E1 to save cost.

| Users | p95 `/chats` | p95 first audio (client) | First audio, server p50 / p95 | Mistral 429 / 5xx / network | Own errors | Max concurrent TTS | Chars per run |
|---|---|---|---|---|---|---|---|
| 5 | 76 ms (71 to 230) | 940 ms (900 to 1000) | 696 / 851 ms | 0 / 0 / 0 | 0 % | 4 | 3328 |
| 10 | 74 ms (72 to 97) | 920 ms (890 to 970) | 652 / 806 ms | 0 / 0 / 0 | 0 % | 5 | 7145 |
| **20** | **72 ms** (71 to 73) | **890 ms** (850 to 920) | 628 / 799 ms | 0 / 0 / 0 | **0 %** | 8 | 13245 |

Limits at 20 users (goals.md G6): p95 first audio < 1.5 s (890 ms, pass), own errors < 1 % (0 %, pass), p95 `/chats` < 300 ms (72 ms, pass), isolation violations 0 (pass). All 9 runs valid, no abort, no hidden 429, no retries.

**What the numbers say**
- **Time to first audio is about 0.9 s at p95 for the user** (about 0.8 s on the server). Most of it is Mistral. The client p95 is only 90 to 160 ms above the server p95.
- It does not get worse from 5 to 20 users. It even drops a little (a warm connection or cache effect is a guess, not measured).
- **Cost of the managed database:** p95 `/chats` is 72 ms against 16 ms in E1 at 20 users, so about **+56 ms**. This includes the home network and the Zurich database, so it is a mix, not the database alone. With a backend in the same region as the database it would be lower.
- The load is light (max 8 TTS requests at the same time), so this run shows normal use, not a limit. **The concurrency limit of the Mistral plan is not found.** It must be read from the Mistral console.

**Cost and billing check**
- 1287 requests, **70,989 characters** in the series (cap 80,000; the plan estimated 58,000, the real mix was longer). About 600 more in the smoke test.
- At 13 USD per million characters (Mistral docs for `voxtral-mini-tts-3-0`, not checked against an invoice) that is about 0.93 USD, or about 1.15 USD at the older 16 USD price.
- **Billing check (G7, within 5 %): open.** Compare `70,989` (plus about 600 from the smoke test) with the Mistral usage of 2026-12-19 and write the result here: ______

**Caveats**
- The test voice and the test users were deleted at the end (the id file is removed only after Mistral confirmed the deletion). Mistral may keep the sample about 30 days (`retention_notice`).
- One outlier: p95 `/chats` of 230 ms in one 5-user run. The median of the three runs is 76 ms.
- Only one time of day was tested. goals.md asks for repeats at different times (shared hardware). A second series needs a new cost OK.
- The Supabase project on the Free plan can pause after a week without activity.

## E2: cloud database, mock TTS, 100/250/500 users

Date: 2026-12-20. Raw data: `results/E2-20261220-120023/` (100), `results/E2-20261220-121700/` (250), `results/E2-20261220-123929/` (500).

**Setup.** Backend (1 Uvicorn worker) and Locust on one Mac, over the home network. Database and auth in the Supabase test project (Free plan, Nano, Zurich `eu-central-2`). Mock TTS 1500 ms, seed 42, 60 s ramp-up + 180 s measurement, 3 runs per level, `DB_POOL_MAX = 5`, `LOADTEST_LOGIN_PAUSE=0.4`.

| Users | p95 `/chats` | p95 TTS overhead | Errors | Throughput | Backend CPU max | Isolation violations | Verdict |
|---|---|---|---|---|---|---|---|
| 100 | 94 ms (88 to 100) | 9 ms | 0 % | 14.7 req/s | 16 % | 0 | pass |
| 250 | 130 ms (110 to 130) | 8 ms | 0 % | 36.8 req/s | 28 % | 0 | pass |
| 500 | **2600 ms** (2200 to 4900) | 7 ms | 0 % | 62.9 req/s | 30 % | 0 | **fail** (`/chats`) |

- **The tipping point of `/chats` is between 250 and 500 users.** No level in between was tested. There were no errors, no 429 and no 5xx: the system gets slow, it does not fail.
- **250 users is more than ten times the target of 5 to 20 users**, and still passes the limits that are set for 20 users.
- **The cause at 500 users is not proven.** Backend and Locust CPU stay near 30 %, and the mock TTS overhead stays at 7 to 8 ms, so only the database path is slow. The small pool, the Nano compute or the home network are possible causes.
- **Database cost (rough):** 94 ms at 100 users here against 15 to 18 ms in E1 at 80 and 160 users. The levels differ and the home network is included.
- **Hard limit found:** the Supabase session pooler on this plan allows **15 connections** (`EMAXCONNSESSION ... pool_size: 15`). A run with `DB_POOL_MAX = 20` aborted on this error and gave no valid numbers. `DB_POOL_MAX` times the number of backend instances must stay below 15.
- **Auth rate limits:** password logins are limited per IP. For more than about 30 logins, raise "sign-ups and sign-ins", "token verifications" and "token refreshes" in the test project, set a login pause, and set the limits back afterwards.

## E2 at the target levels: 5, 10 and 20 users, and E2 − E1

Date: 2027-01-01. Raw data: `results/E2-20270101-164747/` (5 users, and one 10-user run), `results/E2-20270101-173549/` (10 and 20 users).

**Setup.** Same as E2 above, but 60 s ramp-up + 300 s measurement like E1. Code: `main` at `9fa3a249`.

| Users | Valid runs | p95 `/chats` E2 | p95 `/chats` E1 | E2 − E1 | p95 TTS overhead E2 | Errors (valid runs) | Isolation violations |
|---|---|---|---|---|---|---|---|
| 5 | 3 of 3 | 160 ms (140 to 200) | 18 ms | about +140 ms | 9 ms | 0 % | 0 |
| 10 | 2 of 3 | 150 ms | 17 ms | about +130 ms | 9 ms | 0 % | 0 |
| **20** | **3 of 3** | **140 ms** (140 to 150) | 16 ms | **about +125 ms** | 9 ms | 0 % | 0 |

- **All limits at 20 users pass in E2:** p95 `/chats` < 300 ms, TTS overhead < 100 ms, errors < 1 %, 0 isolation violations.
- **E2 − E1 is the cost of the cloud database including the network** from the Mac to Zurich, not of the database alone. It does not grow from 5 to 20 users.
- **Connection resets:** once in each of the two series, asyncpg lost a connection (`ConnectionDoesNotExistError`) and one request got HTTP 500. The cause is not known (pooler or home network are guesses).
- **One 10-user run is not counted.** It had 2 failed requests of 452 (0.44 %: the reset above and one TTS request without a response), and `summarize.py` drops a run when Locust exits with an error. With that run the median p95 is still 150 ms.
- The first series was stopped after the first reset, so its second 10-user run is incomplete and not committed.

