<div align="center">

🌐 [English](README.md) | **Deutsch**

# myEcho

## *„Denen eine Stimme geben, die ihre verloren haben."*

<br/>

**Assistive Kommunikations-App für Menschen mit Stimmstörungen.**

Tippe, was du sagen möchtest — myEcho spricht es mit deiner eigenen Stimme aus.

[**Website**](https://seiferla.github.io/My-Echo/app/) · [**Evaluation Voice Cloning**](https://github.com/seiferla/als-voice-cloning-evaluation)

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

## Inhaltsverzeichnis

- [Über das Projekt](#über-das-projekt)
- [Demo](#demo)
- [So funktioniert es](#so-funktioniert-es)
- [Performance](#performance)
- [Projektstruktur](#projektstruktur)
- [Mobile App](#mobile-app)
- [Backend](#backend)
- [Deployment](#deployment)
- [CI/CD](#cicd)
- [Monitoring](#monitoring)
- [Status](#status)

---

## Über das Projekt

**myEcho wurde für Menschen entwickelt, die ihre eigene Stimme nicht mehr nutzen können.**

Sprechen kann anstrengend, schmerzhaft oder unmöglich sein — und bestehende Lösungen sind oft zu kompliziert. myEcho ist das Gegenteil: eine ruhige, einfache Oberfläche, in der du tippst, was du sagen möchtest, und die App es mit einer natürlichen Stimme ausspricht. Keine Hürden. Keine Komplexität.

Jede Person hat ein eigenes Konto mit eigenen Chats, Phrasen, Einstellungen und — wenn sie möchte — einem Klon der eigenen Stimme.

---

## Demo

<div align="center">

<img src="docs/demo.gif" alt="myEcho in Aktion — eine Nachricht tippen und laut vorlesen lassen" width="260" />

</div>

---

## So funktioniert es

Die App spricht nur mit dem Backend und mit Supabase Auth. Das Backend hält den Mistral-Schlüssel, prüft den Login und speichert Daten in Supabase Postgres. Die vollständigen Diagramme stehen in [`docs/architecture.md`](docs/architecture.md); die Gründe für die wichtigsten Entscheidungen in [`docs/adr/`](docs/adr/).

1. Der Nutzer meldet sich mit E-Mail und Passwort an (Supabase Auth). Konten legt die Person von Hand an, die den Dienst betreibt.
2. Im Modus **Schnell** (Standard) werden fertige Sätze schon während des Tippens synthetisiert; im Modus **Eco** erst beim Senden
3. Der Nutzer drückt auf Senden → der erste Satz startet sofort; die restlichen Sätze werden während der Wiedergabe vorbereitet
4. Die App prüft den Audio-Cache dieses Kontos auf dem Gerät → bei einem Treffer wird sofort aus der lokalen Datei abgespielt
5. Cache-Miss: Die App fordert das Audio per HTTP-Streaming vom Backend an, mit dem Login-Token
6. Das Backend prüft Token, Rate-Limit und Monatskontingent und schickt den Text an Mistral Voxtral — mit der geklonten Stimme des Nutzers, falls vorhanden — und streamt MP3-Chunks in Echtzeit zurück
7. Die MP3 wird im Geräte-Cache gespeichert, sodass derselbe Text beim nächsten Mal sofort abgespielt wird
8. Ist das Backend nicht erreichbar, wechselt die App auf die Sprachsynthese des Handys

Chats liegen in der Cloud und werden auf dem Handy zwischengespeichert. Beim Start **führt** die App Cloud- und lokale Chats **zusammen**, der Verlauf wird also nie überschrieben und übersteht eine Neuinstallation. Offline-Änderungen werden beim nächsten Start mit Verbindung synchronisiert.

---

## Performance

Im Gespräch zählt vor allem die **Time to First Audio (TTFA)**: die Zeit vom Drücken auf *Senden* bis zum ersten Ton. Jede Sekunde Stille unterbricht das Gegenüber.

Menschen, die eine AAC-App nutzen, tippen langsam — in dieser Zeit ist das Netzwerk ungenutzt. myEcho nutzt diese Zeit und **synthetisiert fertige Sätze schon während des Tippens**. Lange Nachrichten werden dann **Satz für Satz** abgespielt.

**TTFA für 10 Nachrichten mit ~30 Wörtern** (Android-Emulator, Debug-Build, Cloud-TTS):

| Modus | Ø TTFA |
|---|---|
| Vorher: ganzer Text nach dem Senden synthetisiert | **3506 ms** |
| Satzweise, Synthese nach dem Senden (*Eco*) | 2274 ms |
| Vorab-Synthese beim Tippen (*Schnell*) | **~100 ms** |
| Bestfall: ganzer Text schon im Cache | 85 ms |

- Lange Nachrichten starten etwa **30× schneller** (~3,5 s → ~0,1 s), fast so schnell wie ein Cache-Treffer.
- Auch im *Eco*-Modus starten lange Nachrichten ~35 % schneller, ohne zusätzliche Anfragen.
- Der nächste Satz wird schon während der Wiedergabe geladen, die Pause zwischen Sätzen liegt nur bei 19–43 ms (nicht hörbar).

Details, Umgang mit Korrekturen und Rohdaten: [ADR 0001 — Sentence pre-synthesis while typing](docs/adr/0001-sentence-presynthesis.md).

---

## Projektstruktur

```
My-Echo/
├── backend/                    FastAPI — Login-Prüfung, TTS-Proxy, Daten-API, Stimme, Nutzung + pytest
├── supabase/migrations/        SQL-Schema (Postgres)
├── mobile-app/
│   ├── app/                    expo-router Screens (Chat, Phrasen, Statistik, Einstellungen, Stimme, Login)
│   ├── components/             ChatArea, Sidebar, Message, PhraseBar, ComposeModal, UsageCard
│   ├── context/                AuthContext, CloudStatusContext, PhrasesContext
│   └── utils/                  tts, audioPlayer, synthQueue, typingPrefetch, ttsCache, chatSync, …
├── deploy/                     Server-Einrichtung: Docker Compose, Caddy (HTTPS), Gatus-Alarme, Terraform
├── monitoring/                 Prometheus + Grafana Stack
├── loadtest/                   Locust-Lasttest mit Mock-TTS
├── landing/                    Projekt-Website (GitHub Pages, /app/)
├── docs/
│   ├── adr/                    Architecture Decision Records (inkl. Benchmark-Daten)
│   ├── architecture.md         Komponenten und Datenfluss
│   ├── RELEASE.md              Wie das Android-Release gebaut wird
│   └── PRIVACY.md / PRIVACY_EN.md   Datenschutzerklärung
├── scripts/                    Baut die Datenschutz-Seite
└── .github/workflows/          CI/CD (siehe unten)
```

---

## Mobile App

### Funktionen

- **Konten** — Login mit E-Mail und Passwort; Chats, Phrasen, Einstellungen, Audio-Cache und Stimme gehören zum Konto
- **Die eigene Stimme** — klone deine Stimme aus einer Audioprobe; Nachrichten werden damit über Mistral Voxtral gesprochen. Die Stimme wird mit dem Konto gelöscht
- **Schneller Start** — der Modus *Schnell* bereitet die Sprache schon beim Tippen vor; *Eco* erst beim Senden und mit weniger Anfragen
- **Satzweises Streaming** — die Wiedergabe startet mit dem ersten Satz, ohne hörbare Pause zum nächsten
- **Audio-Cache auf dem Gerät** — wiederholte Phrasen werden sofort abgespielt (LRU-Cache, 100 MB Limit)
- **Automatischer Fallback** — wechselt auf die Sprachsynthese des Handys, wenn das Backend nicht erreichbar ist; ein grüner Punkt zeigt den Cloud-Status
- **Schnellphrasen** — eine Phrasenleiste über dem Eingabefeld zum Sprechen per Tipp
- **Chatverlauf** — täglicher Auto-Chat, anheften, umbenennen, löschen, Nachrichten kopieren, bearbeiten und teilen; mit der Cloud synchronisiert und offline zwischengespeichert
- **Wiedergabe im Hintergrund** — lange Nachrichten laufen weiter, wenn der Bildschirm ausgeht. Auf Android zeigt eine kleine Benachrichtigung „myEcho spricht…“, solange gesprochen wird (nie der Nachrichtentext)
- **Einstellungen** — eigene Stimme, Statistik, Abmelden, Konto löschen
- **Statistik** — gesprochene Zeichen, TTS-Antwortzeiten, Cache-Trefferquote und die Sprachausgabe dieses Monats

### Lokal starten

Benötigt Node 24 LTS (passend zu CI und Docker-Image).

```bash
cd mobile-app
cp .env.example .env   # EXPO_PUBLIC_BACKEND_URL, EXPO_PUBLIC_SUPABASE_URL, EXPO_PUBLIC_SUPABASE_KEY setzen
npm install
npm start
```

Tests und Typprüfung: `npm test` und `npm run typecheck`.

---

## Backend

Ein FastAPI-Dienst zwischen App und Cloud. Er prüft das Supabase-Login-Token, leitet Streaming-TTS-Anfragen an Mistral Voxtral weiter, zählt die Sprachnutzung pro Person und speichert Chats, Phrasen, Statistik und Stimmen-IDs in Supabase Postgres. Jede Abfrage ist mit `WHERE user_id = ...` eingeschränkt.

### Endpunkte

Alle Endpunkte außer `/health` brauchen ein Supabase-Login-Token (`Authorization: Bearer ...`).

| Methode  | Pfad            | Beschreibung                                           |
|----------|-----------------|--------------------------------------------------------|
| `GET`    | `/stream/tts`   | Streamt MP3-Audio für `?text=...` per Chunked HTTP. Nutzt die geklonte Stimme des Nutzers. Begrenzt pro Nutzer (30/min) und pro Monat |
| `GET`    | `/warmup`       | No-op (Voxtral ist zustandslos; für Client-Kompatibilität) |
| `GET`    | `/health`       | Öffentlich. Liefert Provider-Status, Stimme und Modell |
| `GET`    | `/chats`        | Liefert die Chats des Nutzers                          |
| `PUT`    | `/chats/{id}`   | Erstellt oder aktualisiert einen Chat (Upsert)         |
| `DELETE` | `/chats/{id}`   | Löscht einen Chat                                      |
| `GET`    | `/phrases`      | Liefert die Phrasen des Nutzers                        |
| `PUT`    | `/phrases`      | Speichert die Phrasen des Nutzers                      |
| `GET`    | `/stats/tts`    | Liefert die TTS-Statistik pro Tag                      |
| `POST`   | `/stats/tts`    | Speichert die TTS-Statistik pro Tag                    |
| `GET`    | `/usage`        | Zeichen und Wiedergaben des laufenden Monats (UTC) und das Monatskontingent |
| `GET`    | `/voice`        | Liefert die geklonte Stimme des Nutzers, falls vorhanden |
| `POST`   | `/voice`        | Klont eine Stimme aus einer Audioprobe                 |
| `DELETE` | `/voice`        | Löscht die geklonte Stimme                             |
| `DELETE` | `/account`      | Löscht das Konto mit allen Daten und der Stimme        |
| `GET`    | `/metrics`      | Prometheus-Metriken. Braucht `METRICS_TOKEN`; geschlossen, wenn leer |

### Konfiguration

Kopiere [`backend/.env.example`](backend/.env.example) nach `.env`. Die wichtigsten Variablen:

| Variable                    | Standard               | Zweck                                        |
|-----------------------------|------------------------|----------------------------------------------|
| `DATABASE_URL`              | —                      | Postgres-Verbindung (Supabase). Pflicht      |
| `SUPABASE_URL`              | —                      | Supabase-Projekt, für die Token-Prüfung (JWKS) |
| `SUPABASE_SERVICE_ROLE_KEY` | —                      | Nur zum Löschen von Konten. Nie in die App   |
| `TTS_API_KEY`               | —                      | Mistral-API-Key (nicht nötig mit `TTS_PROVIDER=mock`) |
| `TTS_PROVIDER`              | `mistral`              | `mistral`, oder `mock` für stilles Audio bei Lasttests |
| `TTS_MODEL`                 | `voxtral-mini-tts-3-0` | Voxtral-TTS-Modell                           |
| `TTS_VOICE`                 | —                      | Standard-Stimmen-ID. Leer = Standardstimme des Modells |
| `MISTRAL_BASE_URL`          | `https://api.eu.mistral.ai` | Mistral-API-Adresse (EU-Endpunkt)       |
| `RATE_LIMIT_TTS`            | `30/minute`            | Sprachanfragen pro angemeldetem Nutzer       |
| `TTS_QUOTA_CHARS_PER_MONTH` | `300000`               | Zeichen pro Nutzer und Monat (UTC). `0` = kein Limit |
| `METRICS_TOKEN`             | —                      | Token für `/metrics`. Leer = geschlossen     |
| `CORS_ORIGINS`              | —                      | Zusätzliche Browser-Origins (nur für eine Web-Version) |

### Lokal starten

Benötigt [uv](https://docs.astral.sh/uv/) und Docker (für das lokale Supabase).

```bash
npx supabase start                    # lokales Postgres und Auth
cd backend
uv sync
uv run pytest                         # Tests laufen gegen das lokale Postgres
```

Zum Starten des Servers `DATABASE_URL`, `SUPABASE_URL` und `TTS_API_KEY` setzen (oder `TTS_PROVIDER=mock`) und `uv run uvicorn main:app --port 4444` ausführen.

---

## Deployment

Das Backend läuft auf einem kleinen Server (VM) mit Docker Compose und Caddy für HTTPS. Datenbank und Login verwaltet Supabase. `deploy/deploy.sh` holt den Code, spielt die SQL-Migrationen ein, baut und startet die Container und prüft `/health`.

Einrichtung, Update-Schritte und Fehlersuche: [`deploy/README.md`](deploy/README.md).

Die Android-App wird in GitHub Actions gebaut und mit einem Versions-Tag veröffentlicht: [`docs/RELEASE.md`](docs/RELEASE.md).
---

## CI/CD

GitHub Actions führt aus:

- **Backend-Tests** mit Coverage-Badge
- **Mobile CI** (Installation und Typprüfung) und einen **Android-PR-Build** als Smoke-Test bei jeder App-Änderung
- **Android Merge Build** (Draft-Release mit APK) und das signierte **Android-Release** bei Versions-Tags (`v*.*.*`)
- **Backend Deploy** — baut das Docker-Image und pusht es nach GHCR bei Änderungen in `backend/`
- **Pages** — veröffentlicht die Datenschutzerklärung und die Website auf GitHub Pages
- **SonarQube-Cloud**-Scan mit der gemeinsamen Coverage von Backend und App bei jedem PR

Direkte Pushes auf `main` sind gesperrt: Jede Änderung läuft über einen Pull Request.

---

## Monitoring

Zwei Teile:

- **Prometheus + Grafana** ([`monitoring/`](monitoring/)) zeigt Request-Rate, Latenz (p50/p95/p99) und Fehlerrate aus `/metrics`. Dashboard und Datasource werden automatisch eingerichtet.
- **Gatus + Heartbeat** ([`deploy/`](deploy/README.md)) prüfen das öffentliche `/health`, das TLS-Zertifikat, Mistral und Supabase und schicken eine Push-Nachricht, wenn etwas ausfällt.

```bash
cp monitoring/.env.example monitoring/.env   # BACKEND_HOST und METRICS_TOKEN setzen
docker compose -f monitoring/docker-compose.yml up -d
```

---

## Status

myEcho wird täglich genutzt und aktiv weiterentwickelt. Es ist jetzt ein kleines Mehrbenutzer-Projekt für 5–20 Personen, mit von Hand angelegten Konten. Nächster Schritt: die App auch für andere Betroffene nutzbar machen, die noch tippen, aber nicht mehr sprechen können — zum Beispiel nach einem Schlaganfall.

---
Dieses Projekt wird mit Hilfe von Deepseek und anderen KI-Tools entwickelt.
