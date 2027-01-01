# Load test (goal G5)

Method and limits: [docs/goals.md](../docs/goals.md), section "Load test method". Issue #218.
The test measures **our own system** (backend, token check, database). Speech is a mock
(`TTS_PROVIDER=mock`), so it costs nothing and needs no Mistral key. Only setup E3 uses real Mistral TTS.

## Setup E1 (this folder, as it is today)

Backend (1 Uvicorn worker) + local Supabase Postgres container + Locust. Tokens come from the local
Supabase Auth, issued **before** the test (no logins during the run).
Limits: all three parts run on **one machine**, so the numbers are a first baseline.
The final numbers need the load generator on a separate VM (goals.md).

## Run it

```bash
cd backend && uv sync --group loadtest && source .venv/bin/activate && cd ..
npx supabase start                                 # local Postgres and Auth
python loadtest/run_baseline.py --quick --users 5  # about 1 minute, tests the setup, results are not kept
python loadtest/run_baseline.py                    # levels 5, 10, 20, 3 runs each, about 1 hour
python loadtest/summarize.py loadtest/results/<folder printed at the end>
python loadtest/prepare.py cleanup                 # removes the test users again
```

Stress levels for the tipping point: `--users 40 80 160`. For 40+ users raise `sign_in_sign_ups` in
`supabase/config.toml` locally for the test (never commit it) and restart Supabase.

## Setup E2 (Supabase cloud)

Backend and Locust run on this machine, database and auth are in a **separate Supabase test project**
(never production: `prepare.py cleanup` deletes every `*@loadtest.local` user). Check Supabase's terms for
load tests first (ADR 0002). The network path (home network to the cloud) is part of the result, so write it in the report.

```bash
cp loadtest/.env.e2.example loadtest/.env.e2       # fill in the values of the TEST project; the file is git-ignored
set -a && source loadtest/.env.e2 && set +a        # in the same shell as the next command
python loadtest/run_baseline.py --tag E2 --db-note "Free plan, Nano, eu-central-2"
python loadtest/prepare.py cleanup
```

- Apply the migrations to the test project first (`supabase db push` against it).
- `run_baseline.py` refuses to start if the tag and the database do not match (E1 needs the local stack, E2 a cloud
  project). `prepare.py` refuses a half-filled set of variables.
- `--db-pool-max` (default 5) is set on the backend and written to `meta.json` with `--db-note`.
- Logins: Supabase Cloud allows only a short burst (about 30) and then `limit/300` logins per second per IP. For more than about 30 users set `LOADTEST_LOGIN_PAUSE=0.4` (seconds between logins, about 2.5/s) and raise all three Auth rate limits (sign-ups and sign-ins, token verifications, token refreshes) in the dashboard. Reset them after the test.
- E2 levels: 5, 10, 20 only. Repeat at different times of day (shared hardware).

Do not use the machine for anything else during a run, and keep it awake.

## Setup E3 (whole chain: Supabase cloud + real Mistral TTS)

Like E2, but speech comes from **real Mistral Voxtral** with **one shared cloned voice** for all test users (goal G6).
**This costs money.** Use your own voice sample (max 10 MB). `run_baseline.py` prints a cost estimate and asks for
"yes", refuses above `--max-chars-total` (default 80000), and a watchdog stops a run above `--max-chars-run`
(default 15000 characters) or when more than 20 % of the last 50 requests fail at Mistral. Each user also has a
quota of 12000 characters per month as a last backstop (the backend counts all runs of the month together).

```bash
# 1. add TTS_API_KEY=<your Mistral key> to loadtest/.env.e2 (git-ignored), then load it
set -a && source loadtest/.env.e2 && set +a
# 2. clone the shared voice once (writes loadtest/.e3-voice.json, git-ignored)
python loadtest/prepare.py voice-create my-voice.wav --name "loadtest shared voice" --consent-own-voice
# 3. smoke test: 5 users, about 1 minute, not committed
python loadtest/run_baseline.py --tag E3 --tts real --quick --users 5
# 4. the series (note the time in UTC before you start, for the billing check)
python loadtest/run_baseline.py --tag E3 --tts real --users 5 10 20 --runs 3 --ramp 30 --measure 180 --db-note "Free plan, Nano, eu-central-2"
python loadtest/summarize.py loadtest/results/<folder printed at the end>
# 5. characters of the test users since the series started (compare with Mistral billing)
python loadtest/prepare.py usage-total --since 2026-12-20T09:00:00Z
# 6. clean up
python loadtest/prepare.py voice-delete      # deletes the voice at Mistral and the test users' voice rows
python loadtest/prepare.py cleanup           # removes the test users (runs voice-delete first if needed)
# 7. next day: compare the characters with the Mistral billing and fill in "Mistral billing check" in summary.md
```

- `run_baseline.py` refuses to start if tag, `--tts` and environment do not fit (E3 needs `--tts real`, a cloud
  project, `TTS_API_KEY` and the voice file). Quick runs (`--quick`) are checked the same way and are saved as `quick-<tag>-...`.
- Limits (at 20 users): p95 first audio byte (client) < 1500 ms, own errors < 1 %, p95 `/chats` < 300 ms, isolation 0.
  Mistral errors (429, 5xx, network) are counted separately and are not part of the own error rate.
- Per run, `tts_usage.json` has the server-side view (first audio p50/p95, errors by status, characters, max
  concurrency) and `mistral_metrics.json` the backend's 429 counter and the retries. "Hidden 429" = Mistral said 429,
  the backend retried and the user did not notice.
- A run is invalid if it was aborted (`meta.json`: `aborted`) or `tts_usage.json` is missing.
- Use the backend on `127.0.0.1` only. Never put the voice id, the API key or `.e3-voice.json` in a report or commit.
- `voice-delete` refuses if a user who is not a load test user uses the same voice id.

## What a simulated user does

1. Loads the chats once.
2. Every 10 to 20 s sends a message: saves the chat (`PUT /chats/...`) and speaks it (`GET /stream/tts`).
   Texts: 50 % up to 20 characters, 35 % up to 80, 15 % up to 200. Texts and waiting times are the same in
   every run (`--seed`).
3. Every second round it reloads the chats, so there are `GET /chats` samples inside the measurement window.
   (This differs from goals.md, which loads the chats once: the ramp-up values are discarded, so a single
   load per user would leave no samples.)

One run = 60 s ramp-up (values discarded) + 300 s measurement. Median and range over 3 runs.

## Numbers and how to read them

| Name in the CSV | Meaning |
|---|---|
| `/chats GET`, `/chats PUT` | database-backed requests |
| `/stream/tts [headers]` | time to the response headers. They arrive at once, so this is only for information |
| `/stream/tts [first audio byte]` | time to the first byte of the **audio**, the number that matters |
| `/stream/tts [overhead]` | the same minus the mock delay (read from the `X-TTS-Mock-First-Audio-Ms` header) = what our system adds |
| `/stream/tts [total]` | time until the whole audio has arrived |

**Isolation:** after every run each user reads their chats. They must see only their own chat, only messages
with their own marker (`LT<user>-`), and exactly as many as they saved. Result in `isolation.json`.

**Invalid runs** (excluded from the summary): load generator above 70 % CPU, Locust did not end cleanly, or the
isolation check did not run for every user. `resources.csv` has CPU and memory of backend and Locust every 5 s.

## Files

| File | Content |
|---|---|
| `run_baseline.py` | runs the levels, starts a fresh backend per run, writes `meta.json` (commit, machine, settings) |
| `locustfile.py` | the simulated user |
| `prepare.py` | test users, tokens, cleanup; E3: shared voice (`voice-create`, `voice-delete`), `usage-total` |
| `usage.py` | E3: reads `tts_usage` after a run, statistics and the watchdog rule |
| `summarize.py` | median and range, limits, `summary.md` and `runs.csv` |
| `test_loadtest.py` | tests for text mix and summary logic: `pytest loadtest` |
| `results/` | one folder per series. Quick test runs (`quick-*`) are not committed |
