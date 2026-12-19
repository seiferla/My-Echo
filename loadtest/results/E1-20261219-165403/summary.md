# Load test E1: summary

Commit `4910103a` (uncommitted changes), 2026-12-19, macOS-26.7.4-arm64-arm-64bit-Mach-O, 11 cores. backend (1 uvicorn worker) + local Supabase Postgres container + load generator on the SAME machine.
Mock TTS delay 1500 ms, seed 42, 60 s ramp-up (discarded) + 300 s measurement per run.
Values: median over the runs, in brackets min to max.

| Users | Runs | p95 `/chats` | p95 TTS overhead | Errors | Throughput | Isolation violations | Backend CPU max | Verdict |
|---|---|---|---|---|---|---|---|---|
| 5 | 3 of 3 | 18 ms (17 to 19) | 8 ms (8 to 8) | 0.00 % (0.00 to 0.00) | 0.8 req/s (0.8 to 0.8) | 0 | 4 % (4 to 5) | PASS |
| 10 | 3 of 3 | 17 ms (17 to 17) | 8 ms (8 to 8) | 0.00 % (0.00 to 0.00) | 1.5 req/s (1.5 to 1.5) | 0 | 5 % (5 to 6) | PASS |
| 20 | 3 of 3 | 16 ms (15 to 16) | 8 ms (8 to 8) | 0.00 % (0.00 to 0.00) | 3.0 req/s (3.0 to 3.0) | 0 | 9 % (6 to 15) | PASS |

Limits (goals.md, at 20 users): p95 `/chats` < 300 ms, p95 TTS overhead < 100 ms, errors < 1.0 %, isolation violations = 0.
