# Load test E2: summary

Commit `b4733e8d` (uncommitted changes), 2026-12-20, macOS-26.7.4-arm64-arm-64bit-Mach-O, 11 cores. backend (1 uvicorn worker) + load generator on THIS machine, database and auth in the Supabase cloud.
Mock TTS delay 1500 ms, seed 42, 60 s ramp-up (discarded) + 180 s measurement per run.
Values: median over the runs, in brackets min to max.

| Users | Runs | p95 `/chats` | p95 TTS overhead | Errors | Throughput | Isolation violations | Backend CPU max | Verdict |
|---|---|---|---|---|---|---|---|---|
| 500 | 3 of 3 | 2600 ms (2200 to 4900) | 7 ms (7 to 8) | 0.00 % (0.00 to 0.00) | 62.9 req/s (61.2 to 66.0) | 0 | 30 % (30 to 31) | FAIL: chats_p95_ms |

Limits (goals.md, at 20 users): p95 `/chats` < 300 ms, p95 TTS overhead < 100 ms, errors < 1.0 %, isolation violations = 0.
