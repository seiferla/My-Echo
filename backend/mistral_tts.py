"""Mistral Voxtral TTS (TTS_PROVIDER=mistral): stateless HTTP/SSE streaming.

Settings (env, read at import):
  TTS_API_KEY    Mistral API key
  TTS_MODEL      Voxtral TTS model, default voxtral-mini-tts-3-0
  TTS_VOICE      voice id (preset or custom); empty = model default voice
  MISTRAL_BASE_URL  API address, default https://api.eu.mistral.ai (EU endpoint).
                 The EU endpoint covers inference only, not the storage of cloned voices.

Mistral limits new requests per second. 429 and 5xx answers are retried with
backoff before the first audio byte, so a speech request waits instead of failing.
All retries together may use at most RETRY_BUDGET seconds; after that the error is raised
at once, so the app can switch to the on-device voice without a long silence.
"""
import asyncio
import base64
import json
import logging
import os
import random
import time
from collections.abc import AsyncIterator
from contextlib import aclosing

import httpx
from prometheus_client import Counter

from emotion_tags import apply_emotion_tags

logger = logging.getLogger("myecho.tts")

API_KEY = os.getenv("TTS_API_KEY", "")
BASE_URL = os.getenv("MISTRAL_BASE_URL", "https://api.eu.mistral.ai").rstrip("/")
MODEL = os.getenv("TTS_MODEL", "voxtral-mini-tts-3-0")
VOICE = os.getenv("TTS_VOICE", "")

# Retries of 429 and 5xx (before any audio was sent). Wait = base * 2^attempt + jitter, capped.
MAX_RETRIES = 3
RETRY_BASE_DELAY = 0.5
RETRY_MAX_DELAY = 8.0
# The app gives up after 10 s; normal backoff (0.5 + 1 + 2 s plus jitter) must fit, so short overloads still end with the user's own voice.
RETRY_BUDGET = 4.5

# Shown at /metrics as mistral_429_total.
MISTRAL_429 = Counter("mistral_429", "Mistral answered HTTP 429 (too many requests)")

# Generous streaming timeout so long messages finish.
TIMEOUT = httpx.Timeout(connect=10.0, read=120.0, write=10.0, pool=10.0)


def _url(path: str) -> str:
    """Full Mistral URL for speech, models and voices. Read on every call, so tests can change BASE_URL."""
    return f"{BASE_URL}/v1/{path}"


def _headers() -> dict:
    return {"Authorization": f"Bearer {API_KEY}"}


def _is_retryable(status_code: int) -> bool:
    return status_code == 429 or status_code >= 500


def _retry_delay(attempt: int, response: httpx.Response) -> float:
    """Seconds to wait before the next try. Uses Retry-After (seconds) if Mistral sends it."""
    try:
        return min(float(response.headers["retry-after"]), RETRY_MAX_DELAY)
    except (KeyError, ValueError, TypeError):
        pass
    return min(RETRY_BASE_DELAY * 2**attempt, RETRY_MAX_DELAY) + random.uniform(0, 0.25)


def _payload(text: str, voice_id: str = "") -> dict:
    payload = {
        "input": apply_emotion_tags(text),
        "model": MODEL,
        "response_format": "mp3",
        "stream": True,
    }
    voice = voice_id or VOICE
    if voice:
        payload["voice_id"] = voice
    return payload


def _parse_sse_event(data_lines: list) -> tuple[bool, list]:
    """Parse one SSE event (data: lines) into (done, [audio_bytes])."""
    payload = "\n".join(data_lines)
    if not payload:
        return False, []
    try:
        obj = json.loads(payload)
    except json.JSONDecodeError:
        return False, []
    if obj.get("type") == "speech.audio.done":
        return True, []
    audio = obj.get("audio_data")
    if not audio:
        return False, []
    try:
        return False, [base64.b64decode(audio)]
    except Exception:
        return False, []


async def _iter_audio(response) -> AsyncIterator[bytes]:
    """Yield decoded audio bytes from the SSE stream."""
    data_lines = []
    done = False
    async for line in response.aiter_lines():
        if line == "":
            done, chunks = _parse_sse_event(data_lines)
            data_lines = []
            for chunk in chunks:
                yield chunk
            if done:
                break
        elif line.startswith("data:"):
            data_lines.append(line[len("data:"):].strip())
    if not done and data_lines:
        _, chunks = _parse_sse_event(data_lines)
        for chunk in chunks:
            yield chunk


class _RetryAfter(Exception):
    """Internal signal: Mistral was busy before any audio. Wait `delay` seconds, then try again."""

    def __init__(self, delay: float, error: httpx.HTTPStatusError):
        super().__init__(delay)
        self.delay = delay
        self.error = error


async def _check_response(response: httpx.Response, attempt: int, voice: str) -> None:
    """Returns if the answer is fine. Raises _RetryAfter for a retryable error, else the error."""
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as error:
        await response.aread()
        _log_api_error("TTS", response, voice)
        if response.status_code == 429:
            MISTRAL_429.inc()
        if not _is_retryable(response.status_code) or attempt == MAX_RETRIES:
            raise
        raise _RetryAfter(_retry_delay(attempt, response), error) from None


async def _attempt(
    client: httpx.AsyncClient, text: str, voice_id: str, attempt: int
) -> AsyncIterator[bytes]:
    """One request to Mistral. Yields audio chunks, or raises _RetryAfter before the first one."""
    async with client.stream(
        "POST", _url("audio/speech"), json=_payload(text, voice_id), headers=_headers()
    ) as response:
        await _check_response(response, attempt, voice_id or VOICE)
        async for chunk in _iter_audio(response):
            yield chunk


def _log_first_audio(t_start: float, text: str, voice: str) -> None:
    logger.info(
        "TTS first audio: %d ms total, chars=%d, model=%s, voice=%s",
        int((time.monotonic() - t_start) * 1000),
        len(text),
        MODEL,
        voice or "default",
    )


def _elapsed(t_start: float) -> float:
    return time.monotonic() - t_start


async def _wait_before_retry(retry: _RetryAfter, attempt: int, t_start: float) -> None:
    """Waits for the next try. Raises the original error if the wait would break RETRY_BUDGET."""
    elapsed = _elapsed(t_start)
    if elapsed + retry.delay > RETRY_BUDGET:
        logger.info(
            "Mistral busy, retry budget used up (%.1f s waited, next wait %.1f s), giving up",
            elapsed,
            retry.delay,
        )
        raise retry.error from None
    logger.info("Mistral busy, retry %d/%d in %.1f s", attempt + 1, MAX_RETRIES, retry.delay)
    await asyncio.sleep(retry.delay)


async def stream(text: str, voice_id: str = "") -> AsyncIterator[bytes]:
    """Yields the MP3 audio of the text chunk by chunk, spoken with the given voice."""
    t_start = time.monotonic()
    chunk_count = 0
    byte_count = 0
    voice = voice_id or VOICE

    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            for attempt in range(MAX_RETRIES + 1):
                try:
                    async with aclosing(_attempt(client, text, voice_id, attempt)) as chunks:
                        async for chunk in chunks:
                            if chunk_count == 0:
                                _log_first_audio(t_start, text, voice)
                            chunk_count += 1
                            byte_count += len(chunk)
                            yield chunk
                    return
                except _RetryAfter as retry:
                    await _wait_before_retry(retry, attempt, t_start)
    finally:
        logger.info(
            "TTS finished: %d ms total, %d audio chunks, %d bytes",
            int((time.monotonic() - t_start) * 1000),
            chunk_count,
            byte_count,
        )


def _log_api_error(action: str, response: httpx.Response, voice: str | None = None) -> None:
    """Logs status and Mistral's error message. Never the request (it holds the user's text)."""
    logger.warning(
        "Mistral %s failed: HTTP %d, voice=%s, response=%s",
        action,
        response.status_code,
        voice or "none",
        response.text[:300],
    )


async def warm_up() -> dict:
    """Voxtral is stateless HTTP, so there is no connection to pre-warm."""
    return {"status": "warm"}


async def check_health() -> dict:
    """Checks the API key with a cheap call. Returns {"status": ...} plus a "message" on errors."""
    async with httpx.AsyncClient(timeout=5.0) as client:
        try:
            response = await client.get(_url("models"), headers=_headers())
            response.raise_for_status()
            return {"status": "ok"}
        except httpx.TimeoutException:
            return {"status": "unavailable", "message": "Mistral API Timeout"}
        except httpx.HTTPStatusError as e:
            return {"status": "error", "message": f"HTTP {e.response.status_code}"}
        except Exception:
            return {"status": "error", "message": "Internal server error"}


async def create_voice(sample_audio_b64: str, filename: str, name: str) -> str:
    """Creates a cloned voice from a base64-encoded audio sample. Returns the voice id.

    retention_notice=1 sets the shortest delay after which Mistral removes the sample;
    the returned voice id is what the TTS requests use.
    """
    payload = {
        "name": name,
        "sample_audio": sample_audio_b64,
        "sample_filename": filename,
        "retention_notice": 1,
    }
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        response = await client.post(_url("audio/voices"), json=payload, headers=_headers())
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError:
            _log_api_error("create voice", response)
            raise
        return response.json()["id"]


async def delete_voice(voice_id: str) -> None:
    """Deletes a cloned voice at Mistral. Best effort: a missing voice raises, the caller logs it."""
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        response = await client.delete(_url(f"audio/voices/{voice_id}"), headers=_headers())
        response.raise_for_status()
