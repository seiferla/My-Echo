# Load test E1: summary

Commit `736e3471` (uncommitted changes), 2026-12-19, macOS-26.7.4-arm64-arm-64bit-Mach-O, 11 cores. backend (1 uvicorn worker) + local Supabase Postgres container + load generator on the SAME machine.
Mock TTS delay 1500 ms, seed 42, 60 s ramp-up (discarded) + 300 s measurement per run.
Values: median over the runs, in brackets min to max.

| Users | Runs | p95 `/chats` | p95 TTS overhead | Errors | Throughput | Isolation violations | Backend CPU max | Verdict |
|---|---|---|---|---|---|---|---|---|
| 300 | 3 of 3 | 16 ms (15 to 17) | 7 ms (7 to 8) | 0.00 % (0.00 to 0.00) | 44.6 req/s (44.6 to 44.7) | 9 | 27 % (25 to 30) | FAIL: isolation |
| 700 | 3 of 3 | 12 ms (12 to 13) | 5 ms (5 to 6) | 0.00 % (0.00 to 0.00) | 103.9 req/s (103.9 to 104.0) | 25 | 48 % (37 to 60) | FAIL: isolation |
| 1000 | 3 of 3 | 10 ms (10 to 10) | 5 ms (5 to 5) | 0.00 % (0.00 to 0.00) | 148.4 req/s (148.2 to 148.6) | 56 | 44 % (42 to 51) | FAIL: isolation |

Limits (goals.md, at 20 users): p95 `/chats` < 300 ms, p95 TTS overhead < 100 ms, errors < 1.0 %, isolation violations = 0.
