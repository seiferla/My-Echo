# Load test E2: summary

Commit `9fa3a249` (uncommitted changes), 2027-01-01, macOS-27.3.1-arm64-arm-64bit-Mach-O, 11 cores. backend (1 uvicorn worker) + load generator on THIS machine, database and auth in the Supabase cloud.
Mock TTS delay 1500 ms, seed 42, 60 s ramp-up (discarded) + 300 s measurement per run.
Values: median over the runs, in brackets min to max.

| Users | Runs | p95 `/chats` | p95 TTS overhead | Errors | Throughput | Isolation violations | Backend CPU max | Verdict |
|---|---|---|---|---|---|---|---|---|
| 5 | 3 of 3 | 160 ms (140 to 200) | 9 ms (8 to 9) | 0.00 % (0.00 to 0.00) | 0.8 req/s (0.8 to 0.8) | 0 | 5 % (4 to 8) | PASS |
| 10 | 1 of 1 | 150 ms (150 to 150) | 9 ms (9 to 9) | 0.00 % (0.00 to 0.00) | 1.5 req/s (1.5 to 1.5) | 0 | 8 % (8 to 8) | PASS |

Limits (goals.md, at 20 users): p95 `/chats` < 300 ms, p95 TTS overhead < 100 ms, errors < 1.0 %, isolation violations = 0.
