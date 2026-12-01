"""Integration tests for usage metering and the monthly quota (G7) against a real Postgres.

Locally: `npx supabase start`. In CI: a Postgres service container.
"""
import os
import time
import unittest
from unittest.mock import patch

import httpx
from fastapi import Request
from fastapi.testclient import TestClient

import main
from auth import current_user
from testutils import (
    FAST_MOCK, MARKER, TEST_DB, USER_A, USER_B, LogCapture, clear_user_data, prepare_schema, with_test_db,
)

COLUMNS = "user_id::text, provider, voice_id, chars, bytes, status, http_status, duration_ms, first_audio_ms"


def _rows(user_id=None):
    async def run(conn):
        return [dict(r) for r in await conn.fetch(
            f"SELECT {COLUMNS} FROM public.tts_usage WHERE $1::uuid IS NULL OR user_id = $1::uuid ORDER BY id",
            user_id,
        )]
    return with_test_db(run)


def _wait_for_rows(count, timeout=3.0):
    """The row is written in a background task, so poll briefly."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        rows = _rows()
        if len(rows) >= count:
            return rows
        time.sleep(0.02)
    return _rows()


def _failing_stream(status_code):
    async def stream(text, voice_id=""):
        request = httpx.Request("POST", "https://mistral.test/v1/audio/speech")
        response = httpx.Response(status_code, request=request)
        raise httpx.HTTPStatusError("provider failed", request=request, response=response)
        yield b""  # makes this an async generator
    return stream


class _UsageTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        prepare_schema()
        cls.enterClassContext(patch.dict(os.environ, {"DATABASE_URL": TEST_DB, **FAST_MOCK}))
        cls.client = cls.enterClassContext(TestClient(main.app))  # runs the lifespan: opens the pool
        cls.addClassCleanup(main.app.dependency_overrides.clear)

    def as_user(self, user_id):
        """Acts as a signed-in user. Also sets request.state like the real dependency does."""
        def user(request: Request):
            request.state.user_id = user_id
            return user_id
        main.app.dependency_overrides[current_user] = user

    def setUp(self):
        clear_user_data()
        self.as_user(USER_A)
        self.enterContext(patch.dict(os.environ, {"TTS_QUOTA_CHARS_PER_MONTH": "0"}))
        self.enterContext(patch.object(main, "TTS_PROVIDER", "mock"))

    def speak(self, text="Hallo Welt"):
        return self.client.get("/stream/tts", params={"text": text})


class TestMetering(_UsageTestCase):
    def test_mock_request_writes_one_row(self):
        r = self.speak("Hallo Welt")

        self.assertEqual(r.status_code, 200)
        rows = _wait_for_rows(1)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["user_id"], USER_A)
        self.assertEqual(row["provider"], "mock")
        self.assertIsNone(row["voice_id"])
        self.assertEqual(row["chars"], len("Hallo Welt"))
        self.assertEqual(row["bytes"], len(r.content))
        self.assertGreater(row["bytes"], 0)
        self.assertEqual(row["status"], "ok")
        self.assertIsNone(row["http_status"])
        self.assertIsNotNone(row["first_audio_ms"])

    def test_chars_are_counted_after_emotion_tags(self):
        text = "Hallo 🥳"
        sent = main.apply_emotion_tags(text)
        self.assertNotEqual(sent, text)  # the emoji became a tag

        self.speak(text)

        self.assertEqual(_wait_for_rows(1)[0]["chars"], len(sent))

    def test_provider_error_is_recorded_with_http_status(self):
        with patch.object(main, "TTS_PROVIDER", "mistral"), \
             patch("mistral_tts.stream", _failing_stream(429)):
            try:
                self.speak()
            except Exception:
                pass  # the error reaches the test client after the response started

        rows = _wait_for_rows(1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["provider"], "mistral")
        self.assertEqual(rows[0]["status"], "provider_error")
        self.assertEqual(rows[0]["http_status"], 429)
        self.assertEqual(rows[0]["bytes"], 0)
        self.assertIsNone(rows[0]["first_audio_ms"])

    def test_failed_insert_does_not_break_the_response(self):
        with patch.object(main, "insert_tts_usage", side_effect=RuntimeError("db down")), LogCapture() as logs:
            r = self.speak()
            time.sleep(0.2)

        self.assertEqual(r.status_code, 200)
        self.assertTrue(any("could not store TTS usage" in line for line in logs.lines))
        self.assertEqual(_rows(), [])

    def test_no_message_text_in_table_or_logs(self):
        with LogCapture() as logs:
            self.speak(f"Hallo {MARKER}")
            _wait_for_rows(1)

        self.assertEqual(len(_rows()), 1)
        self.assertNotIn(MARKER, str(_rows()))
        self.assertFalse([line for line in logs.lines if MARKER in line], logs.lines)


class TestUsageEndpoint(_UsageTestCase):
    def test_new_user_has_no_usage(self):
        r = self.client.get("/usage")

        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual((body["chars"], body["requests"], body["quotaChars"]), (0, 0, 0))
        self.assertRegex(body["month"], r"^\d{4}-\d{2}$")

    def test_usage_counts_only_own_requests(self):
        self.speak("12345")
        self.speak("123")
        self.as_user(USER_B)
        self.speak("1234567890")
        _wait_for_rows(3)

        self.as_user(USER_A)
        a = self.client.get("/usage").json()
        self.as_user(USER_B)
        b = self.client.get("/usage").json()

        self.assertEqual((a["chars"], a["requests"]), (8, 2))
        self.assertEqual((b["chars"], b["requests"]), (10, 1))

    def test_usage_shows_the_quota(self):
        with patch.dict(os.environ, {"TTS_QUOTA_CHARS_PER_MONTH": "1234"}):
            self.assertEqual(self.client.get("/usage").json()["quotaChars"], 1234)


class TestQuota(_UsageTestCase):
    def test_request_over_the_quota_is_429_and_writes_no_row(self):
        with patch.dict(os.environ, {"TTS_QUOTA_CHARS_PER_MONTH": "10"}):
            self.assertEqual(self.speak("12345678").status_code, 200)  # 8 of 10
            _wait_for_rows(1)

            r = self.speak("123")  # 8 + 3 > 10

        self.assertEqual(r.status_code, 429)
        time.sleep(0.2)
        self.assertEqual(len(_rows()), 1)

    def test_request_that_fits_exactly_is_allowed(self):
        with patch.dict(os.environ, {"TTS_QUOTA_CHARS_PER_MONTH": "10"}):
            self.assertEqual(self.speak("1234567890").status_code, 200)

    def test_quota_is_per_user(self):
        with patch.dict(os.environ, {"TTS_QUOTA_CHARS_PER_MONTH": "5"}):
            self.assertEqual(self.speak("12345").status_code, 200)
            _wait_for_rows(1)
            self.as_user(USER_B)
            self.assertEqual(self.speak("12345").status_code, 200)

    def test_zero_means_no_limit(self):
        with patch.dict(os.environ, {"TTS_QUOTA_CHARS_PER_MONTH": "0"}):
            for _ in range(3):
                self.assertEqual(self.speak("x" * 5000).status_code, 200)

    def test_invalid_value_uses_the_default(self):
        with patch.dict(os.environ, {"TTS_QUOTA_CHARS_PER_MONTH": "viel"}):
            self.assertEqual(main._tts_quota_chars(), main.DEFAULT_TTS_QUOTA_CHARS)


if __name__ == "__main__":
    unittest.main()
