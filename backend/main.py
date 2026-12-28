import asyncio
import base64
import logging
import os
import time
from collections.abc import AsyncIterator
from contextlib import aclosing, asynccontextmanager
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from prometheus_client import Histogram
from prometheus_fastapi_instrumentator import Instrumentator
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

import audio_prep
import mistral_tts
import mock_tts
from tracing import setup_tracing
from emotion_tags import apply_emotion_tags
from auth import CurrentUser, current_user, delete_supabase_user, require_metrics_token
from db import (
    init_db, close_db, list_chats, upsert_chat, delete_chat,
    get_phrase_store, put_phrase_store, get_tts_stats, merge_tts_stats,
    get_user_voice, set_user_voice, delete_user_voice,
    insert_tts_usage, get_monthly_chars, get_usage_summary,
)
from schemas import (
    MAX_MESSAGE_CHARS, MAX_STAT_DAYS, ChatModel, DayKey, PhraseStoreModel, TtsDayStatModel,
    UsageModel, VoiceModel,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("myecho.tts")


class StripQueryFromAccessLog(logging.Filter):
    """Removes the query string from the Uvicorn access log, so /stream/tts?text=... never logs the text."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        # Uvicorn passes "path?query" as the third argument.
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            record.args = (*args[:2], args[2].split("?", 1)[0], *args[3:])
        return True


logging.getLogger("uvicorn.access").addFilter(StripQueryFromAccessLog())


@asynccontextmanager
async def lifespan(app: FastAPI):
    if TTS_PROVIDER == "mock":
        logger.warning("TTS_PROVIDER=mock: there is NO real speech. For load tests only.")
    await init_db()
    try:
        yield
    finally:
        # Finish pending usage rows before the pool closes, so no request is lost on shutdown.
        if _usage_tasks:
            await asyncio.gather(*_usage_tasks, return_exceptions=True)
        await close_db()


# No Swagger UI and no OpenAPI file: they would list every route publicly.
app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
Instrumentator().instrument(app).expose(
    app, include_in_schema=False, dependencies=[Depends(require_metrics_token)]
)
# Optional traces for Jaeger. Does nothing unless OTEL_EXPORTER_OTLP_ENDPOINT is set.
setup_tracing(app)


def rate_limit_key(request: Request) -> str:
    """One counter per signed-in user, so users behind the same IP do not share a limit.

    auth.current_user sets request.state.user_id. Without a verified user, the IP is used.
    """
    user_id = getattr(request.state, "user_id", None)
    return f"user:{user_id}" if user_id else f"ip:{get_remote_address(request)}"


def _tts_rate_limit() -> str:
    # Read on every request, so tests and load tests can change it.
    return os.getenv("RATE_LIMIT_TTS", "30/minute")


# Only /stream/tts has a limit, because every request costs money.
limiter = Limiter(key_func=rate_limit_key)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Extra browser origins (e.g. a hosted web version), comma-separated.
EXTRA_CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:8081",   # Expo web
        "http://localhost:19006",  # Expo web (alt)
        *EXTRA_CORS_ORIGINS,
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _resolve_provider(value: str) -> str:
    """Returns "mistral" (default) or "mock". A typo stops the start, so paid speech never switches silently."""
    value = (value or "mistral").strip().lower()
    if value not in ("mistral", "mock"):
        raise RuntimeError(f"TTS_PROVIDER must be 'mistral' or 'mock', got {value!r}")
    return value


# "mock" sends silent MP3 instead of calling Mistral. For load tests only.
TTS_PROVIDER = _resolve_provider(os.getenv("TTS_PROVIDER", "mistral"))

# Maximum size of an uploaded voice sample (10 MB).
VOICE_MAX_BYTES = 10 * 1024 * 1024
# Several files are joined to one voice: at most this many, and this large together (25 MB).
VOICE_MAX_FILES = 5
VOICE_MAX_TOTAL_BYTES = 25 * 1024 * 1024


@app.get("/warmup", dependencies=[Depends(current_user)])
async def warmup():
    """Opens a TTS connection in advance (called when the user starts typing)."""
    if TTS_PROVIDER == "mock":
        return {"status": "warm"}
    return await mistral_tts.warm_up()


DEFAULT_TTS_QUOTA_CHARS = 0


def _tts_quota_chars() -> int:
    """Monthly characters per user; 0 = no limit. Read on every request, so tests can change it."""
    raw = os.getenv("TTS_QUOTA_CHARS_PER_MONTH", "")
    try:
        return max(0, int(raw)) if raw.strip() else DEFAULT_TTS_QUOTA_CHARS
    except ValueError:
        logger.warning("TTS_QUOTA_CHARS_PER_MONTH is not a number, using %d", DEFAULT_TTS_QUOTA_CHARS)
        return DEFAULT_TTS_QUOTA_CHARS


async def _check_quota(user_id: str, chars: int) -> None:
    quota = _tts_quota_chars()
    if not quota:
        return
    try:
        used = await get_monthly_chars(user_id)
    except Exception as e:
        # Speech matters more than the limit: if the database fails, let the request pass.
        logger.warning("quota check failed, request allowed: %s", type(e).__name__)
        return
    if used + chars > quota:
        raise HTTPException(429, "monthly TTS quota exceeded")


# Keeps a reference to the running insert tasks, so they are not garbage-collected.
_usage_tasks: set[asyncio.Task] = set()


async def _store_usage(row: dict) -> None:
    try:
        await insert_tts_usage(**row)
    except Exception as e:
        logger.warning("could not store TTS usage: %s", type(e).__name__)  # never the text


def _schedule_usage(row: dict) -> None:
    """Stores the usage row in the background: it never delays audio and survives a cancelled request."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:  # no running event loop
        logger.warning("could not store TTS usage: no event loop")
        return
    task = loop.create_task(_store_usage(row))
    _usage_tasks.add(task)
    task.add_done_callback(_usage_tasks.discard)


# Time from request start to the first audio chunk. The only label is the provider: never a user id.
TTS_FIRST_AUDIO = Histogram(
    "tts_first_audio_seconds",
    "Time from request start to the first audio chunk",
    ["provider"],
    buckets=(0.1, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 5.0, 10.0),
)


async def _metered(
    source: AsyncIterator[bytes], user_id: str, provider: str, voice_id: str | None, chars: int,
) -> AsyncIterator[bytes]:
    """Passes the audio through unchanged and records one usage row when the stream ends."""
    t_start = time.monotonic()
    first_audio_ms = None
    sent = 0
    status = "ok"
    http_status = None
    try:
        async with aclosing(source) as audio:
            async for chunk in audio:
                if first_audio_ms is None:
                    first_audio = time.monotonic() - t_start
                    first_audio_ms = int(first_audio * 1000)
                    TTS_FIRST_AUDIO.labels(provider=provider).observe(first_audio)
                sent += len(chunk)
                yield chunk
    except httpx.HTTPStatusError as e:
        status, http_status = "provider_error", e.response.status_code
        raise
    except httpx.HTTPError:
        status = "provider_error"
        raise
    except (GeneratorExit, asyncio.CancelledError):  # the client went away
        status = "aborted"
        raise
    except Exception:
        status = "error"
        raise
    finally:
        _schedule_usage({
            "user_id": user_id, "provider": provider, "voice_id": voice_id, "chars": chars,
            "bytes": sent, "status": status, "http_status": http_status,
            "duration_ms": int((time.monotonic() - t_start) * 1000), "first_audio_ms": first_audio_ms,
        })


@app.get(
    "/stream/tts",
    dependencies=[Depends(current_user)],
    responses={429: {"description": "Rate limit or monthly TTS quota exceeded"}},
)
@limiter.limit(_tts_rate_limit)
async def stream_tts(
    request: Request,
    text: Annotated[str, Query(min_length=1, max_length=MAX_MESSAGE_CHARS)],
):
    user_id = getattr(request.state, "user_id", None)
    # What we send to the provider (and what Mistral bills).
    chars = len(apply_emotion_tags(text))
    if user_id:
        await _check_quota(user_id, chars)

    if TTS_PROVIDER == "mock":
        audio = mock_tts.stream(text)
        if user_id:
            audio = _metered(audio, user_id, "mock", None, chars)
        return StreamingResponse(
            audio,
            media_type="audio/mpeg",
            headers={
                "Cache-Control": "no-cache",
                "X-TTS-Provider": "mock",
                # The load test subtracts this delay to measure only our own system.
                "X-TTS-Mock-First-Audio-Ms": str(int(mock_tts.first_audio_ms())),
            },
        )

    # The user's cloned voice wins over the global default voice.
    voice = await get_user_voice(user_id) if user_id else None
    voice_id = voice["voiceId"] if voice else ""

    audio = mistral_tts.stream(text, voice_id)
    if user_id:
        # Record the voice that was really used: cloned voice, else the global default voice.
        audio = _metered(audio, user_id, "mistral", voice_id or mistral_tts.VOICE or None, chars)
    return StreamingResponse(
        audio,
        media_type="audio/mpeg",
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/health")
async def health():
    base = {"voice": mistral_tts.VOICE, "model": mistral_tts.MODEL, "provider": TTS_PROVIDER}
    if TTS_PROVIDER == "mock":
        return {**base, "status": "ok"}  # no call to Mistral, so the mock runs without a key
    return {**base, **await mistral_tts.check_health()}


@app.get("/chats", response_model=list[ChatModel])
async def get_chats(user_id: CurrentUser):
    return await list_chats(user_id)


@app.put(
    "/chats/{chat_id}",
    responses={400: {"description": "chat_id in URL and body do not match"}},
)
async def put_chat(chat_id: str, chat: ChatModel, user_id: CurrentUser):
    """Creates the chat or replaces it completely."""
    if chat.id != chat_id:
        raise HTTPException(400, "chat_id mismatch between URL and body")
    await upsert_chat(user_id, chat.model_dump())
    return {"status": "ok"}


@app.delete(
    "/chats/{chat_id}",
    responses={404: {"description": "Chat not found"}},
)
async def remove_chat(chat_id: str, user_id: CurrentUser):
    deleted = await delete_chat(user_id, chat_id)
    if not deleted:
        raise HTTPException(404, f"chat {chat_id} not found")
    return {"status": "deleted"}


@app.get("/phrases", response_model=PhraseStoreModel | None)
async def get_phrases(user_id: CurrentUser):
    """Returns null when the user has no phrases yet."""
    return await get_phrase_store(user_id)


@app.put("/phrases")
async def put_phrases(store: PhraseStoreModel, user_id: CurrentUser):
    """An older store never replaces a newer one; then the answer is "stale"."""
    stored = await put_phrase_store(user_id, store.model_dump())
    return {"status": "ok" if stored else "stale"}


@app.get("/stats/tts", response_model=dict[str, TtsDayStatModel])
async def get_stats_tts(user_id: CurrentUser):
    return await get_tts_stats(user_id)


@app.post(
    "/stats/tts",
    responses={413: {"description": "Too many days in the request"}},
)
async def post_stats_tts(stats: dict[DayKey, TtsDayStatModel], user_id: CurrentUser):
    """Per field the larger value wins, so the numbers never go down."""
    if len(stats) > MAX_STAT_DAYS:
        raise HTTPException(413, f"too many days (max {MAX_STAT_DAYS})")
    await merge_tts_stats(user_id, {day: s.model_dump() for day, s in stats.items()})
    return {"status": "ok"}


# --- Usage metering (G7) --------------------------------------------------------

@app.get("/usage", response_model=UsageModel)
async def get_usage(user_id: CurrentUser):
    """TTS characters and requests of the current month (UTC), and the monthly quota."""
    return {**await get_usage_summary(user_id), "quotaChars": _tts_quota_chars()}


# --- Voice clone (G3) -----------------------------------------------------------

@app.get("/voice", response_model=VoiceModel | None)
async def get_voice(user_id: CurrentUser):
    """The user's cloned voice, or null when they have none."""
    return await get_user_voice(user_id)


def _check_voice_files(files: list[UploadFile]) -> int:
    """Checks count and sizes, before the files are read into memory. Returns the total bytes."""
    if len(files) > VOICE_MAX_FILES:
        raise HTTPException(400, {
            "code": "too_many_files",
            "message": f"Bitte wähle höchstens {VOICE_MAX_FILES} Dateien aus.",
        })
    for number, f in enumerate(files, 1):
        subject = f"Datei {number}" if len(files) > 1 else "Die Datei"
        if not f.size:
            raise HTTPException(400, {
                "code": "empty_file",
                "message": f"{subject} ist leer. Bitte wähle eine andere Audiodatei.",
            })
        if f.size > VOICE_MAX_BYTES:
            raise HTTPException(413, {
                "code": "file_too_large",
                "message": f"{subject} ist zu groß (höchstens 10 MB). Bitte wähle eine kürzere Aufnahme.",
            })
    total_bytes = sum(f.size for f in files)
    if total_bytes > VOICE_MAX_TOTAL_BYTES:
        raise HTTPException(413, {
            "code": "files_too_large",
            "message": "Die Dateien sind zusammen zu groß (höchstens 25 MB). Bitte wähle weniger oder kürzere Aufnahmen.",
        })
    return total_bytes


@app.post(
    "/voice",
    response_model=VoiceModel,
    responses={
        400: {"description": "Consent, voice name or voice sample is missing, or too many files"},
        413: {"description": "Voice sample is too large"},
        422: {"description": "Voice sample is unreadable or has too little speech"},
        502: {"description": "Mistral voice creation failed"},
        503: {"description": "Voice sample could not be prepared"},
    },
)
async def upload_voice(
    user_id: CurrentUser,
    file: Annotated[list[UploadFile], File(...)],
    name: Annotated[str, Form(...)],
    consent: Annotated[bool, Form(...)],
):
    """Clones the user's voice from one or more audio files and stores the voice id."""
    if not consent:
        raise HTTPException(400, "consent is required before uploading a voice")
    name = name.strip()
    if not name:
        raise HTTPException(400, "voice name is required")
    total_bytes = _check_voice_files(file)
    data = [await f.read() for f in file]

    # Convert, trim and level the sample first: nothing touches the stored voice if this fails.
    try:
        prepared = await audio_prep.prepare(data)
    except audio_prep.SampleError as e:
        logger.warning("voice sample rejected: user=%s, bytes=%d, code=%s", user_id[:8], total_bytes, e.code)
        raise HTTPException(422, {"code": e.code, "message": e.message}) from None
    except Exception as e:
        logger.error(
            "voice sample preparation failed: user=%s, bytes=%d, error=%s",
            user_id[:8], total_bytes, type(e).__name__,
        )
        raise HTTPException(503, {
            "code": "prepare_failed",
            "message": "Die Aufnahme konnte gerade nicht verarbeitet werden. Bitte versuche es später noch einmal.",
        }) from None

    # Replace an existing voice: create and store the new one first, then delete the old one.
    # A failed upload must never destroy the voice the user already has.
    old = await get_user_voice(user_id)

    try:
        sample_b64 = base64.b64encode(prepared.wav).decode()
        # A fixed filename: the user's filename can contain personal data.
        voice_id = await mistral_tts.create_voice(sample_b64, "sample.wav", name)
    except Exception as e:
        logger.warning("voice upload failed: user=%s, bytes=%d, error=%s", user_id[:8], total_bytes, e)
        raise HTTPException(502, f"Mistral voice creation failed: {e}") from None

    logger.info(
        "voice created: user=%s, bytes=%d, files=%d, type=%s, source_s=%.1f, sample_s=%.1f, speech_s=%.1f, snr=%s, "
        "denoised=%d",
        user_id[:8], total_bytes, prepared.files, ",".join(str(f.content_type) for f in file),
        prepared.source_seconds, prepared.seconds,
        prepared.speech_seconds, None if prepared.snr_db is None else round(prepared.snr_db, 1),
        prepared.denoised,
    )

    await set_user_voice(user_id, voice_id, name, int(time.time() * 1000))

    if old and old["voiceId"] and old["voiceId"] != voice_id:
        try:
            await mistral_tts.delete_voice(old["voiceId"])
        except Exception:
            logger.warning("could not delete old voice %s", old["voiceId"])
    return await get_user_voice(user_id)


@app.delete(
    "/voice",
    responses={404: {"description": "No voice stored"}},
)
async def remove_voice(user_id: CurrentUser):
    """Deletes the user's cloned voice at Mistral and removes the stored id."""
    voice = await get_user_voice(user_id)
    if voice and voice["voiceId"]:
        try:
            await mistral_tts.delete_voice(voice["voiceId"])
        except Exception:
            logger.warning("could not delete voice %s at Mistral", voice["voiceId"])
    deleted = await delete_user_voice(user_id)
    if not deleted and not voice:
        raise HTTPException(404, "no voice stored")
    return {"status": "deleted"}


@app.delete(
    "/account",
    responses={502: {"description": "Supabase user deletion failed"}},
)
async def delete_account(user_id: CurrentUser):
    """Deletes the user's account (Supabase Auth) and their cloned voice at Mistral."""
    voice = await get_user_voice(user_id)

    # Delete the auth user first: all database rows follow via ON DELETE CASCADE.
    try:
        await delete_supabase_user(user_id)
    except Exception as e:
        raise HTTPException(502, f"Supabase user deletion failed: {e}") from None

    # Best effort: remove the cloned voice at Mistral, so nothing is orphaned.
    if voice and voice["voiceId"]:
        try:
            await mistral_tts.delete_voice(voice["voiceId"])
        except Exception:
            logger.warning("could not delete voice %s after account deletion", voice["voiceId"])

    return {"status": "deleted"}
