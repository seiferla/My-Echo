"""Integration tests for usage metering and the monthly quota (G7) against a real Postgres.

Locally: `npx supabase start`. In CI: a Postgres service container.
"""
import asyncio
import os
import time
import unittest
import warnings
from unittest.mock import AsyncMock, patch

import asyncpg
import httpx
from fastapi import Request
from fastapi.testclient import TestClient

import db
import main
from auth import current_user
from testutils import (
    FAST_MOCK, MARKER, TEST_DB, USER_A, USER_B, LogCapture, clear_user_data, prepare_schema, with_test_db,
)
from test_main import _answer_in_turn, _audio, _error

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

    def insert_usage(self, **overrides):
        row = {
            "user_id": USER_A, "provider": "mistral", "voice_id": None, "chars": 1, "bytes": 1,
            "status": "ok", "http_status": None, "duration_ms": 1, "first_audio_ms": 1,
        }
        self.client.portal.call(lambda: db.insert_tts_usage(**{**row, **overrides}))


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

    def test_usage_shows_the_default_quota_when_the_variable_is_unset(self):
        with patch.dict(os.environ):
            os.environ.pop("TTS_QUOTA_CHARS_PER_MONTH", None)
            self.assertEqual(self.client.get("/usage").json()["quotaChars"], main.DEFAULT_TTS_QUOTA_CHARS)

    def test_usage_counts_only_ok_rows(self):
        self.insert_usage(chars=10, status="ok")
        self.insert_usage(chars=100, status="provider_error", http_status=429, bytes=0)
        self.insert_usage(chars=1000, status="aborted")
        self.insert_usage(chars=10000, status="error", bytes=0)

        body = self.client.get("/usage").json()

        self.assertEqual((body["chars"], body["requests"]), (10, 1))
        # The quota still counts every status: a failed request may have cost money.
        self.assertEqual(self.client.portal.call(db.get_monthly_chars, USER_A), 11110)

    def test_usage_with_only_failed_rows_is_zero(self):
        self.insert_usage(chars=50, status="provider_error", http_status=500, bytes=0)
        self.insert_usage(chars=60, status="aborted")

        body = self.client.get("/usage").json()

        self.assertEqual((body["chars"], body["requests"]), (0, 0))
        self.assertEqual(self.client.portal.call(db.get_monthly_chars, USER_A), 110)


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

    def test_unset_variable_uses_the_default(self):
        with patch.dict(os.environ):
            os.environ.pop("TTS_QUOTA_CHARS_PER_MONTH", None)
            self.assertEqual(main._tts_quota_chars(), main.DEFAULT_TTS_QUOTA_CHARS)

    def test_unset_variable_does_not_block_long_text_by_default(self):
        self.assertEqual(main.DEFAULT_TTS_QUOTA_CHARS, 0)  # quota is off by default
        self.insert_usage(chars=10_000_000)  # far above any sensible quota
        with patch.dict(os.environ):
            os.environ.pop("TTS_QUOTA_CHARS_PER_MONTH", None)
            for _ in range(2):
                self.assertEqual(self.speak("x" * 5000).status_code, 200)  # no 429


class TestMeteredUnit(unittest.IsolatedAsyncioTestCase):
    """_metered, _schedule_usage and the shutdown order, without a database."""

    def setUp(self):
        self.rows = []
        self.enterContext(patch.object(main, "_schedule_usage", self.rows.append))

    async def _run(self, source, read=None):
        """Reads `read` chunks (None = all) from _metered(source). Returns the generator."""
        metered = main._metered(source, USER_A, "mistral", "voice-1", 5)
        count = 0
        async for _ in metered:
            count += 1
            if read is not None and count >= read:
                break
        return metered

    async def test_client_disconnect_is_recorded_as_aborted_with_the_bytes_sent(self):
        async def source():
            yield b"12345"
            yield b"67890"  # never read: the client left

        metered = main._metered(source(), USER_A, "mistral", "voice-1", 5)
        self.assertEqual(await metered.__anext__(), b"12345")
        await metered.aclose()  # what Starlette does when the client disconnects

        self.assertEqual(len(self.rows), 1)
        self.assertEqual(self.rows[0]["status"], "aborted")
        self.assertEqual(self.rows[0]["bytes"], 5)
        self.assertIsNone(self.rows[0]["http_status"])

    async def test_connection_error_is_recorded_as_provider_error_without_http_status(self):
        async def source():
            yield b"abc"
            raise httpx.ConnectError("no route")

        audio = source()
        with self.assertRaises(httpx.ConnectError):
            await self._run(audio)

        self.assertEqual(len(self.rows), 1)
        self.assertEqual(self.rows[0]["status"], "provider_error")
        self.assertIsNone(self.rows[0]["http_status"])
        self.assertEqual(self.rows[0]["bytes"], 3)

    async def test_unexpected_error_is_recorded_as_error_and_reraised(self):
        for error in (RuntimeError("boom"), ValueError("bad")):
            with self.subTest(error=type(error).__name__):
                self.rows.clear()

                async def source():
                    raise error
                    yield b""  # makes this an async generator

                audio = source()
                with self.assertRaises(type(error)):
                    await self._run(audio)

                self.assertEqual([r["status"] for r in self.rows], ["error"])
                self.assertIsNone(self.rows[0]["http_status"])

    async def test_finished_stream_is_recorded_as_ok(self):
        async def source():
            yield b"ab"
            yield b"cde"

        await self._run(source())

        self.assertEqual((self.rows[0]["status"], self.rows[0]["bytes"]), ("ok", 5))


class TestShutdownOrder(unittest.IsolatedAsyncioTestCase):
    async def test_shutdown_waits_for_pending_usage_rows_before_closing_the_pool(self):
        events = []

        async def slow_insert(**row):
            await asyncio.sleep(0.05)
            events.append("insert done")

        async def close_db():
            events.append("close_db")

        with patch.object(main, "insert_tts_usage", slow_insert), \
             patch.object(main, "init_db", AsyncMock()), \
             patch.object(main, "close_db", close_db):
            async with main.lifespan(main.app):
                main._schedule_usage({"user_id": USER_A})
                self.assertEqual(len(main._usage_tasks), 1)
                self.assertEqual(events, [])  # still running when the shutdown starts

        self.assertEqual(events, ["insert done", "close_db"])
        self.assertEqual(len(main._usage_tasks), 0)


class TestScheduleUsageWithoutLoop(unittest.TestCase):
    def test_no_event_loop_logs_a_warning_and_does_not_raise(self):
        before = set(main._usage_tasks)

        with LogCapture() as logs, warnings.catch_warnings():
            # The never-started _store_usage coroutine is dropped: Python warns about that.
            warnings.simplefilter("ignore", RuntimeWarning)
            main._schedule_usage({"user_id": USER_A})

        self.assertTrue(any("no event loop" in line for line in logs.lines), logs.lines)
        self.assertEqual(main._usage_tasks, before)


class TestMeteringWithMistral(_UsageTestCase):
    """Mistral is answered at HTTP level (like test_main.py), the rows go to the real database."""

    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(main, "TTS_PROVIDER", "mistral"))
        self.enterContext(patch("mistral_tts._retry_delay", return_value=0.001))

    def speak_through_mistral(self, *answers):
        with _answer_in_turn(*answers) as requests:
            try:
                response = self.speak("Hallo Welt")
            except Exception:
                response = None  # the error reaches the test client after the response started
        return response, requests

    def test_one_429_then_audio_writes_exactly_one_ok_row(self):
        response, requests = self.speak_through_mistral(_error(429), _audio(b"abc", b"defg"))

        self.assertEqual(len(requests), 2)  # one retry
        self.assertEqual(response.content, b"abcdefg")
        _wait_for_rows(1)
        time.sleep(0.2)  # a wrong second row would arrive by now
        rows = _rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["provider"], rows[0]["status"]), ("mistral", "ok"))
        self.assertEqual(rows[0]["bytes"], 7)
        self.assertIsNone(rows[0]["http_status"])

    def test_exhausted_retries_write_exactly_one_provider_error_row(self):
        attempts = main.mistral_tts.MAX_RETRIES + 1

        _, requests = self.speak_through_mistral(*[_error(429) for _ in range(attempts)])

        self.assertEqual(len(requests), attempts)
        _wait_for_rows(1)
        time.sleep(0.2)
        rows = _rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["status"], rows[0]["http_status"]), ("provider_error", 429))
        self.assertEqual(rows[0]["bytes"], 0)

    def test_row_has_the_voice_of_the_user_who_cloned_one(self):
        self.client.portal.call(db.set_user_voice, USER_A, "voice-cloned-1", "My voice", 1)

        self.speak_through_mistral(_audio(b"abc"))

        rows = _wait_for_rows(1)
        self.assertEqual(rows[0]["voice_id"], "voice-cloned-1")

    def test_row_has_no_voice_for_a_user_without_cloned_voice(self):
        self.client.portal.call(db.set_user_voice, USER_B, "voice-of-b", "B", 1)  # only B has one

        self.speak_through_mistral(_audio(b"abc"))

        rows = _wait_for_rows(1)
        self.assertEqual(rows[0]["user_id"], USER_A)
        self.assertIsNone(rows[0]["voice_id"])

    def test_row_has_the_global_voice_when_the_user_has_no_cloned_voice(self):
        with patch.object(main.mistral_tts, "VOICE", "voice-global"):
            self.speak_through_mistral(_audio(b"abc"))

        self.assertEqual(_wait_for_rows(1)[0]["voice_id"], "voice-global")

    def test_cloned_voice_wins_over_the_global_voice(self):
        self.client.portal.call(db.set_user_voice, USER_A, "voice-cloned-1", "My voice", 1)

        with patch.object(main.mistral_tts, "VOICE", "voice-global"):
            self.speak_through_mistral(_audio(b"abc"))

        self.assertEqual(_wait_for_rows(1)[0]["voice_id"], "voice-cloned-1")

    def test_row_voice_is_null_without_cloned_and_without_global_voice(self):
        with patch.object(main.mistral_tts, "VOICE", ""):
            self.speak_through_mistral(_audio(b"abc"))

        self.assertIsNone(_wait_for_rows(1)[0]["voice_id"])


class TestUsageConstraints(_UsageTestCase):
    def insert(self, **overrides):
        self.insert_usage(**overrides)

    def test_valid_row_is_accepted(self):
        self.insert()

        self.assertEqual(len(_rows()), 1)

    def test_invalid_status_is_rejected(self):
        with self.assertRaises(asyncpg.CheckViolationError):
            self.insert(status="success")
        self.assertEqual(_rows(), [])

    def test_new_provider_name_is_accepted_without_a_migration(self):
        self.insert(provider="elevenlabs")

        self.assertEqual([r["provider"] for r in _rows()], ["elevenlabs"])

    def test_empty_provider_is_rejected(self):
        with self.assertRaises(asyncpg.CheckViolationError):
            self.insert(provider="")
        self.assertEqual(_rows(), [])


if __name__ == "__main__":
    unittest.main()
