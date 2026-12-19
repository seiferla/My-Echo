# Load test E3: summary

Commit `820556d5` (uncommitted changes), 2026-12-19, macOS-26.7.4-arm64-arm-64bit-Mach-O, 11 cores. backend (1 uvicorn worker) + load generator on THIS machine, database and auth in the Supabase cloud.
Real Mistral TTS, model voxtral-mini-tts-3-0, one shared cloned voice, seed 42, 30 s ramp-up (discarded) + 180 s measurement per run.
Values: median over the runs, in brackets min to max.

| Users | Runs | p95 `/chats` | p95 first audio (client) | First audio (server) p50 / p95 | Mistral errors 429 / 5xx / network | Hidden 429 | Retries | Own errors | Max concurrency | Chars per run | Isolation violations | Verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 5 | 3 of 3 | 76 ms (71 to 230) | 940 ms (900 to 1000) | 696 ms (685 to 713) / 851 ms (812 to 911) | 0 / 0 / 0 (sum of runs) | 0 (sum) | 0 (sum) | 0.00 % (0.00 to 0.00) | 4 | 3328 (3324 to 3338) | 0 | PASS |
| 10 | 3 of 3 | 74 ms (72 to 97) | 920 ms (890 to 970) | 652 ms (643 to 654) / 806 ms (805 to 842) | 0 / 0 / 0 (sum of runs) | 0 (sum) | 0 (sum) | 0.00 % (0.00 to 0.00) | 5 | 7145 (7001 to 7161) | 0 | PASS |
| 20 | 3 of 3 | 72 ms (71 to 73) | 890 ms (850 to 920) | 628 ms (624 to 628) / 799 ms (764 to 833) | 0 / 0 / 0 (sum of runs) | 0 (sum) | 0 (sum) | 0.00 % (0.00 to 0.00) | 8 | 13245 (13199 to 13248) | 0 | PASS |

Limits (goals.md G6, at 20 users): p95 first audio (client) < 1500 ms, own errors < 1.0 %, p95 `/chats` < 300 ms, isolation violations = 0. Mistral errors are counted separately and are not a limit.
Hidden 429: Mistral answered 429 and the backend retried, so the user did not see it (backend counter minus 429 rows in tts_usage).

Characters of this series: 70989 (cap 80000), all runs, valid or not.

Mistral billing check: ______
