# Load test E2: summary

Commit `695f1996` (uncommitted changes), 2026-12-20, macOS-26.7.4-arm64-arm-64bit-Mach-O, 11 cores. backend (1 uvicorn worker) + load generator on THIS machine, database and auth in the Supabase cloud.
Mock TTS delay 1500 ms, seed 42, 60 s ramp-up (discarded) + 180 s measurement per run.
Values: median over the runs, in brackets min to max.

| Users | Runs | p95 `/chats` | p95 TTS overhead | Errors | Throughput | Isolation violations | Backend CPU max | Verdict |
|---|---|---|---|---|---|---|---|---|
| 100 | 3 of 3 | 94 ms (88 to 100) | 9 ms (8 to 9) | 0.00 % (0.00 to 0.00) | 14.7 req/s (14.6 to 14.7) | 0 | 16 % (15 to 17) | PASS |

Limits (goals.md, at 20 users): p95 `/chats` < 300 ms, p95 TTS overhead < 100 ms, errors < 1.0 %, isolation violations = 0.
