# myEcho Backend

A FastAPI service between the app and the cloud. It checks the Supabase login token, proxies streaming TTS requests to Mistral Voxtral, counts speech usage per person, and stores chats, phrases, statistics and voice IDs in Supabase Postgres.

- **Login check:** the token is checked offline with Supabase's public keys (JWKS). Only ES256 and RS256 are allowed.
- **Data isolation:** the backend connects as the database owner, so every query is limited with `WHERE user_id = ...`.
- **Schema:** SQL migrations in [`supabase/migrations/`](../supabase/migrations/).
- **Decisions:** [ADR 0002 — Supabase](adr/0002-supabase-auth-and-database.md), [ADR 0003 — Mistral Voxtral](adr/0003-mistral-voxtral-tts.md), [ADR 0004 — voice sample preparation](adr/0004-voice-sample-preparation.md).

## Endpoints

All endpoints except `/health` need a Supabase login token (`Authorization: Bearer ...`).

| Method   | Path            | Description                                            |
|----------|-----------------|--------------------------------------------------------|
| `GET`    | `/stream/tts`   | Streams MP3 audio for `?text=...` via chunked HTTP. Uses the user's cloned voice. Limited per user (30/min) and per month |
| `GET`    | `/warmup`       | No-op (Voxtral is stateless; kept for client compatibility) |
| `GET`    | `/health`       | Public. Returns provider status, voice, and model      |
| `GET`    | `/chats`        | Returns the chats of the user                          |
| `PUT`    | `/chats/{id}`   | Creates or updates a chat (upsert)                     |
| `DELETE` | `/chats/{id}`   | Deletes a chat                                         |
| `GET`    | `/phrases`      | Returns the phrases of the user                        |
| `PUT`    | `/phrases`      | Saves the phrases of the user                          |
| `GET`    | `/stats/tts`    | Returns the TTS statistics per day                     |
| `POST`   | `/stats/tts`    | Saves the TTS statistics per day                       |
| `GET`    | `/usage`        | Characters and plays of the current month (UTC) and the monthly quota |
| `GET`    | `/voice`        | Returns the cloned voice of the user, if any           |
| `POST`   | `/voice`        | Clones a voice from 1 to 5 audio files (multipart field `file`, joined to one sample of at most 25 s; converted, trimmed, mildly denoised and levelled first, [ADR 0004](adr/0004-voice-sample-preparation.md)) |
| `DELETE` | `/voice`        | Deletes the cloned voice                               |
| `DELETE` | `/account`      | Deletes the account with all its data and its voice    |
| `GET`    | `/metrics`      | Prometheus metrics. Needs `METRICS_TOKEN`; closed if it is empty |

The source of truth is [`backend/main.py`](../backend/main.py).

## Configuration

All variables with comments are in [`backend/.env.example`](../backend/.env.example). Copy it to `.env`. The most important ones:

| Variable                    | Default                | Purpose                                      |
|-----------------------------|------------------------|----------------------------------------------|
| `DATABASE_URL`              | —                      | Postgres connection (Supabase). Required     |
| `SUPABASE_URL`              | —                      | Supabase project, for the token check (JWKS) |
| `SUPABASE_SERVICE_ROLE_KEY` | —                      | Only to delete accounts. Never put it into the app |
| `TTS_API_KEY`               | —                      | Mistral API key (not needed with `TTS_PROVIDER=mock`) |
| `TTS_PROVIDER`              | `mistral`              | `mistral`, or `mock` for silent audio in load tests |
| `TTS_MODEL`                 | `voxtral-mini-tts-3-0` | Voxtral TTS model                            |
| `TTS_VOICE`                 | —                      | Default voice ID. Empty = default voice of the model |
| `MISTRAL_BASE_URL`          | `https://api.eu.mistral.ai` | Mistral API address (EU endpoint)       |
| `RATE_LIMIT_TTS`            | `30/minute`            | Speech requests per signed-in user           |
| `TTS_QUOTA_CHARS_PER_MONTH` | `300000`               | Characters per user and month (UTC). `0` = no limit |
| `METRICS_TOKEN`             | —                      | Token for `/metrics`. Empty = closed         |
| `CORS_ORIGINS`              | —                      | Extra browser origins (only for a web version) |
| `VOICE_DENOISE`             | `on`                   | Mild noise removal for voice samples. `off` disables it. The `deep-filter` program is part of the Docker image; without it (local runs) samples stay unfiltered |

## Run Locally

Needs [uv](https://docs.astral.sh/uv/) and Docker (for the local Supabase).

```bash
npx supabase start                    # local Postgres and Auth
cd backend
uv sync
uv run pytest                         # tests run against the local Postgres
```

To start the server, set `DATABASE_URL`, `SUPABASE_URL` and `TTS_API_KEY` (or `TTS_PROVIDER=mock`), then run `uv run uvicorn main:app --port 4444`.

Load test with a mock TTS: [`loadtest/README.md`](../loadtest/README.md).
