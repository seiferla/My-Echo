<div align="center">

🌐 **English** | [Deutsch](README.de.md)

# myEcho

## *"Giving a voice back to those who lost theirs."*

<br/>

**Assistive communication app for people with voice disorders.**

Type what you want to say — myEcho speaks it in your own voice.

[**Website**](https://seiferla.github.io/My-Echo/app/) · [**Voice cloning evaluation**](https://github.com/seiferla/als-voice-cloning-evaluation)

<br/>

![Expo](https://img.shields.io/badge/Expo-58-000020?logo=expo&logoColor=white)
![React Native](https://img.shields.io/badge/React%20Native-0.88-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-7.0-3178C6?logo=typescript&logoColor=white)
![Node](https://img.shields.io/badge/Node-24_LTS-339933?logo=node.js&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688?logo=fastapi&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.14+-3776AB?logo=python&logoColor=white)
![Pydantic](https://img.shields.io/badge/Pydantic-2.14-E92063?logo=pydantic&logoColor=white)
![Supabase](https://img.shields.io/badge/Supabase-3FCF8E?logo=supabase&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)
![Prometheus](https://img.shields.io/badge/Prometheus-E6522C?logo=prometheus&logoColor=white)
![Grafana](https://img.shields.io/badge/Grafana-F46800?logo=grafana&logoColor=white)
![Android](https://img.shields.io/badge/Android-3DDC84?logo=android&logoColor=white)
![GitHub Actions](https://img.shields.io/badge/GitHub%20Actions-2088FF?logo=githubactions&logoColor=white)
![Backend Coverage](https://img.shields.io/endpoint?url=https://gist.githubusercontent.com/seiferla/6a78432e927c4d553d55828c74b8859d/raw/myecho-coverage.json)
[![Quality Gate Status](https://sonarcloud.io/api/project_badges/measure?project=seiferla_My-Echo&metric=alert_status)](https://sonarcloud.io/summary/new_code?id=seiferla_My-Echo)
[![Coverage](https://sonarcloud.io/api/project_badges/measure?project=seiferla_My-Echo&metric=coverage)](https://sonarcloud.io/summary/new_code?id=seiferla_My-Echo)

</div>

---

## Table of Contents

- [About](#about)
- [Demo](#demo)
- [How It Works](#how-it-works)
- [Performance](#performance)
- [Project Structure](#project-structure)
- [Mobile App](#mobile-app)
- [Backend](#backend)
- [Deployment](#deployment)
- [CI/CD](#cicd)
- [Monitoring](#monitoring)
- [Status](#status)

---

## About

**myEcho is built for people who can no longer use their own voice.**

Speaking can be exhausting, painful, or impossible — and existing solutions are often too complicated. myEcho is the opposite: a calm, simple interface where you type what you want to say and the app speaks it back in a natural voice. No friction. No complexity.

Every person has their own account with their own chats, phrases, settings and — if they want — a clone of their own voice.

---

## Demo

<div align="center">

<img src="docs/demo.gif" alt="myEcho in action — typing a message and having it spoken aloud" width="260" />

</div>

---

## How It Works

The app talks only to the backend and to Supabase Auth. The backend holds the Mistral key, checks the login, and stores data in Supabase Postgres. The full diagrams are in [`docs/architecture.md`](docs/architecture.md); the reasons for the main choices are in [`docs/adr/`](docs/adr/).

1. The user logs in with e-mail and password (Supabase Auth). Accounts are created by hand by the person who runs the service.
2. In **Schnell** mode (default), finished sentences are already synthesized while the user types; in **Eco** mode, synthesis starts only on send
3. User taps Send → the first sentence starts playing; the remaining sentences are prepared while it plays
4. The app checks the on-device audio cache of this account → a cache hit plays instantly from a local file
5. Cache miss: the app requests audio from the backend via HTTP streaming, with the login token
6. The backend checks the token, the rate limit and the monthly quota, and sends the text to Mistral Voxtral — with the user's cloned voice if there is one — and streams MP3 chunks back in real time
7. The MP3 is stored in the device cache, so the next playback of the same text is instant
8. If the backend is unreachable, the app falls back to the speech synthesis of the phone

Chats are stored in the cloud and cached on the phone. On startup the app **merges** cloud and local chats, so history is never overwritten and survives a reinstall. Offline changes are synced on the next start with a connection.

---

## Performance

In a conversation, the key number is **time to first audio (TTFA)**: the time from pressing *Send* until the first sound. Every second of silence interrupts the conversation partner.

People who use an AAC app type slowly, and the network is idle during that time. myEcho uses this time to **pre-synthesize finished sentences while the user types**, and then plays long messages **sentence by sentence**.

**TTFA for 10 messages of ~30 words** (Android emulator, debug build, cloud TTS):

| Mode | Ø TTFA |
|---|---|
| Before: whole text synthesized after send | **3506 ms** |
| Sentence by sentence, synthesis after send (*Eco*) | 2274 ms |
| Pre-synthesis while typing (*Schnell*) | **~100 ms** |
| Best case: whole text already cached | 85 ms |

- Long messages start about **30× faster** (~3.5 s → ~0.1 s), close to a cache hit.
- Even in *Eco* mode, long messages start ~35 % faster, with no extra requests.
- The next sentence is preloaded while the current one plays, so the gap between sentences is only 19–43 ms (not audible).

Details, edit handling and raw data: [ADR 0001 — Sentence pre-synthesis while typing](docs/adr/0001-sentence-presynthesis.md).

---

## Project Structure

```
My-Echo/
├── backend/                    FastAPI — login check, TTS proxy, data API, voice, usage + pytest
├── supabase/migrations/        SQL schema (Postgres)
├── mobile-app/
│   ├── app/                    expo-router screens (chat, phrases, stats, settings, voice, login)
│   ├── components/             ChatArea, Sidebar, Message, PhraseBar, ComposeModal, UsageCard
│   ├── context/                AuthContext, CloudStatusContext, PhrasesContext
│   └── utils/                  tts, audioPlayer, synthQueue, typingPrefetch, ttsCache, chatSync, …
├── deploy/                     Server setup: Docker Compose, Caddy (HTTPS), Gatus alerts, Terraform
├── monitoring/                 Prometheus + Grafana stack
├── loadtest/                   Locust load test with a mock TTS
├── landing/                    Project website (GitHub Pages, /app/)
├── docs/
│   ├── adr/                    Architecture Decision Records (incl. benchmark data)
│   ├── architecture.md         Components and data flow
│   ├── RELEASE.md              How the Android release is built
│   └── PRIVACY.md / PRIVACY_EN.md   Privacy policy
├── scripts/                    Builds the privacy policy site
└── .github/workflows/          CI/CD (see below)
```

---

## Mobile App

### Features

- **Accounts** — login with e-mail and password; chats, phrases, settings, audio cache and voice belong to the account
- **Your own voice** — clone your voice from an audio sample; messages are spoken with it via Mistral Voxtral. The voice is deleted with the account
- **Fast start** — *Schnell* mode prepares speech while you type; *Eco* mode prepares it only on send and uses fewer requests
- **Sentence-by-sentence streaming** — playback starts with the first sentence, with no audible gap to the next one
- **On-device audio cache** — repeated phrases play instantly (LRU cache, 100 MB cap)
- **Automatic fallback** — switches to the phone's speech synthesis when the backend is unreachable; a green dot shows the cloud status
- **Quick phrases** — a phrase bar above the input for one-tap speaking
- **Chat history** — daily auto-chat, pin, rename, delete, copy, edit and share messages; synced with the cloud and cached offline
- **Background playback** — long messages keep playing when the screen turns off. On Android a small notification "myEcho spricht…" shows while it speaks (never the message text)
- **Settings** — own voice, statistics, log out, delete account
- **Statistics** — characters spoken, TTS response times, cache hit rate, and the speech used this month

### Run Locally

Requires Node 24 LTS (matches CI and the Docker image).

```bash
cd mobile-app
cp .env.example .env   # set EXPO_PUBLIC_BACKEND_URL, EXPO_PUBLIC_SUPABASE_URL, EXPO_PUBLIC_SUPABASE_KEY
npm install
npm start
```

Tests and type check: `npm test` and `npm run typecheck`.

---

## Backend

A FastAPI service between the app and the cloud. It checks the Supabase login token, proxies streaming TTS requests to Mistral Voxtral, counts speech usage per person, and stores chats, phrases, statistics and voice IDs in Supabase Postgres. Every query is limited with `WHERE user_id = ...`.

### Endpoints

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
| `POST`   | `/voice`        | Clones a voice from an audio sample                    |
| `DELETE` | `/voice`        | Deletes the cloned voice                               |
| `DELETE` | `/account`      | Deletes the account with all its data and its voice    |
| `GET`    | `/metrics`      | Prometheus metrics. Needs `METRICS_TOKEN`; closed if it is empty |

### Configuration

Copy [`backend/.env.example`](backend/.env.example) to `.env`. The most important variables:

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

### Run Locally

Needs [uv](https://docs.astral.sh/uv/) and Docker (for the local Supabase).

```bash
npx supabase start                    # local Postgres and Auth
cd backend
uv sync
uv run pytest                         # tests run against the local Postgres
```

To start the server, set `DATABASE_URL`, `SUPABASE_URL` and `TTS_API_KEY` (or `TTS_PROVIDER=mock`), then run `uv run uvicorn main:app --port 4444`.

---

## Deployment

The backend runs on a small server (VM) with Docker Compose and Caddy for HTTPS. Database and login are managed by Supabase. `deploy/deploy.sh` pulls the code, applies the SQL migrations, builds and starts the containers, and checks `/health`.

Setup, update steps and troubleshooting: [`deploy/README.md`](deploy/README.md).

The Android app is built in GitHub Actions and released with a version tag: [`docs/RELEASE.md`](docs/RELEASE.md).
---

## CI/CD

GitHub Actions runs:

- **Backend tests** with a coverage badge
- **Mobile CI** (install and type check) and an **Android PR build** as a smoke test on every app change
- **Android merge build** (draft release with an APK) and the signed **Android release** on version tags (`v*.*.*`)
- **Backend deploy** — builds the Docker image and pushes it to GHCR on changes in `backend/`
- **Pages** — publishes the privacy policy and the website to GitHub Pages
- **SonarQube Cloud** scan with the combined backend and app coverage on every PR

Direct pushes to `main` are blocked: every change goes through a pull request.

---

## Monitoring

Two parts:

- **Prometheus + Grafana** ([`monitoring/`](monitoring/)) shows request rate, latency (p50/p95/p99) and error rate from `/metrics`. Dashboard and datasource are set up automatically.
- **Gatus + heartbeat** ([`deploy/`](deploy/README.md)) check the public `/health`, the TLS certificate, Mistral and Supabase, and alert by push message when something is down.

```bash
cp monitoring/.env.example monitoring/.env   # set BACKEND_HOST and METRICS_TOKEN
docker compose -f monitoring/docker-compose.yml up -d
```

---

## Status

myEcho is used every day and in active development. It is now a small multi-user project for 5–20 people, with accounts created by hand. Next step: making the app usable for other people who can type but no longer speak — for example after a stroke.

---
This project is being developed with the help of Deepseek and other AI tools.
