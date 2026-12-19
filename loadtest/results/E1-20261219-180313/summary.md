# Load test E1: summary

Commit `1e1cf1fa` (uncommitted changes), 2026-12-19, macOS-26.7.4-arm64-arm-64bit-Mach-O, 11 cores. backend (1 uvicorn worker) + local Supabase Postgres container + load generator on the SAME machine.
Mock TTS delay 1500 ms, seed 42, 60 s ramp-up (discarded) + 300 s measurement per run.
Values: median over the runs, in brackets min to max.

| Users | Runs | p95 `/chats` | p95 TTS overhead | Errors | Throughput | Isolation violations | Backend CPU max | Verdict |
|---|---|---|---|---|---|---|---|---|
| 40 | 3 of 3 | 16 ms (15 to 16) | 8 ms (8 to 8) | 0.00 % (0.00 to 0.00) | 6.0 req/s (6.0 to 6.0) | 0 | 10 % (10 to 11) | PASS |
| 80 | 3 of 3 | 15 ms (15 to 16) | 8 ms (8 to 9) | 0.00 % (0.00 to 0.00) | 11.9 req/s (11.9 to 11.9) | 1 | 18 % (14 to 18) | FAIL: isolation |
| 160 | 3 of 3 | 15 ms (15 to 15) | 8 ms (8 to 8) | 0.00 % (0.00 to 0.00) | 23.8 req/s (23.8 to 23.8) | 0 | 23 % (21 to 23) | PASS |

Limits (goals.md, at 20 users): p95 `/chats` < 300 ms, p95 TTS overhead < 100 ms, errors < 1.0 %, isolation violations = 0.
