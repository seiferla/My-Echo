import base64
import contextlib
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

import mistral_tts
from testutils import MARKER, LogCapture


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


class _FakeStreamResponse:
    """Fake SSE response for _iter_audio."""

    def __init__(self, chunks):
        self._lines = []
        for c in chunks:
            self._lines.append(f'data: {{"type": "speech.audio.delta", "audio_data": "{_b64(c)}"}}')
            self._lines.append("")
        self._lines.append('data: {"type": "speech.audio.done", "usage": {}}')
        self._lines.append("")

    def raise_for_status(self):
        pass

    async def aiter_lines(self):
        for line in self._lines:
            yield line


def _install_stream_mock(mock_client_class, chunks):
    """Wire httpx.AsyncClient so stream() returns the fake SSE response."""
    fake_response = _FakeStreamResponse(chunks)
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.__aexit__.return_value = False

    stream_cm = AsyncMock()
    stream_cm.__aenter__.return_value = fake_response
    stream_cm.__aexit__.return_value = False

    # stream() must return the async CM synchronously (no await), else
    # `async with client.stream(...)` fails on a coroutine.
    mock_client.stream = MagicMock(return_value=stream_cm)

    mock_client_class.return_value = mock_client
    return fake_response


class _LinesResponse:
    """Fake SSE response with exactly the given lines."""

    def __init__(self, lines):
        self._lines = lines

    async def aiter_lines(self):
        for line in self._lines:
            yield line


def _audio_line(data: bytes) -> str:
    return f'data: {{"type": "speech.audio.delta", "audio_data": "{_b64(data)}"}}'


def _answer_with(status: int, body: str):
    """Patches httpx.AsyncClient so every request gets this answer from a real MockTransport."""
    real_client = httpx.AsyncClient

    def client(**kwargs):
        transport = httpx.MockTransport(lambda request: httpx.Response(status, text=body))
        return real_client(transport=transport, **kwargs)

    return patch("mistral_tts.httpx.AsyncClient", client)


def _error(status: int, headers: dict | None = None, body: str = "error") -> httpx.Response:
    return httpx.Response(status, headers=headers, text=body)


def _audio(*chunks: bytes) -> httpx.Response:
    events = [f"{_audio_line(c)}\n\n" for c in chunks]
    events.append('data: {"type": "speech.audio.done", "usage": {}}\n\n')
    return httpx.Response(200, text="".join(events))


class _BrokenStream(httpx.AsyncByteStream):
    def __init__(self, first: bytes):
        self._first = first

    async def __aiter__(self):
        yield f"{_audio_line(self._first)}\n\n".encode()
        raise httpx.ReadError("connection lost")


def _audio_then_broken(first: bytes) -> httpx.Response:
    return httpx.Response(200, stream=_BrokenStream(first))


@contextlib.contextmanager
def _answer_in_turn(*answers: httpx.Response):
    """Every request gets the next answer from a real MockTransport. Yields the list of requests."""
    real_client = httpx.AsyncClient
    remaining = list(answers)
    requests = []

    def handler(request):
        requests.append(request)
        return remaining.pop(0)

    def client(**kwargs):
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    with patch("mistral_tts.httpx.AsyncClient", client):
        yield requests


def _no_sleep():
    return patch("mistral_tts.asyncio.sleep", new_callable=AsyncMock)


@contextlib.contextmanager
def _fake_clock(request_time: float = 0.0):
    """No real sleeping. Every failed request takes request_time, every sleep moves the clock."""
    now = [0.0]

    def elapsed(t_start):
        now[0] += request_time
        return now[0]

    async def sleep(seconds):
        now[0] += seconds

    with patch("mistral_tts._elapsed", elapsed), patch("mistral_tts.asyncio.sleep", AsyncMock(side_effect=sleep)) as mock:
        yield mock


async def _collect(chunks, into: list) -> None:
    async for chunk in chunks:
        into.append(chunk)


def _count_429() -> float:
    return mistral_tts.MISTRAL_429._value.get()


class TestPayload(unittest.TestCase):
    """Tests for _payload."""

    def test_payload_with_voice(self):
        with patch("mistral_tts.MODEL", "voxtral-mini-tts-3-0"), \
             patch("mistral_tts.VOICE", "voice-abc"):
            payload = mistral_tts._payload("Hallo")

        self.assertEqual(payload["input"], "Hallo")
        self.assertEqual(payload["model"], "voxtral-mini-tts-3-0")
        self.assertEqual(payload["response_format"], "mp3")
        self.assertTrue(payload["stream"])
        self.assertEqual(payload["voice_id"], "voice-abc")

    def test_payload_without_voice_has_no_voice_id(self):
        with patch("mistral_tts.VOICE", ""):
            payload = mistral_tts._payload("Hallo")

        self.assertNotIn("voice_id", payload)

    def test_payload_prefers_the_passed_voice_over_the_global_one(self):
        with patch("mistral_tts.VOICE", "global-voice"):
            payload = mistral_tts._payload("Hallo", voice_id="user-voice")

        self.assertEqual(payload["voice_id"], "user-voice")

    def test_payload_with_empty_passed_voice_falls_back_to_global(self):
        with patch("mistral_tts.VOICE", "global-voice"):
            payload = mistral_tts._payload("Hallo", voice_id="")

        self.assertEqual(payload["voice_id"], "global-voice")


class TestParseSseEvent(unittest.TestCase):
    """Tests for _parse_sse_event."""

    def test_done_event_returns_done(self):
        done, chunks = mistral_tts._parse_sse_event(['{"type": "speech.audio.done", "usage": {}}'])
        self.assertTrue(done)
        self.assertEqual(chunks, [])

    def test_audio_delta_decodes_base64(self):
        done, chunks = mistral_tts._parse_sse_event(
            [f'{{"type": "speech.audio.delta", "audio_data": "{_b64(b"chunk")}"}}']
        )
        self.assertFalse(done)
        self.assertEqual(chunks, [b"chunk"])

    def test_invalid_json_is_ignored(self):
        done, chunks = mistral_tts._parse_sse_event(["not json"])
        self.assertFalse(done)
        self.assertEqual(chunks, [])

    def test_missing_audio_data_is_ignored(self):
        done, chunks = mistral_tts._parse_sse_event(['{"type": "speech.audio.delta"}'])
        self.assertFalse(done)
        self.assertEqual(chunks, [])


class TestParseSseEventUnusableInput(unittest.TestCase):
    def test_unusable_events_give_no_audio_and_are_not_done(self):
        cases = {
            "no data lines": [],
            "empty data line": [""],
            "invalid base64": ['{"type": "speech.audio.delta", "audio_data": "abc"}'],
        }
        for name, data_lines in cases.items():
            with self.subTest(name):
                done, chunks = mistral_tts._parse_sse_event(data_lines)

                self.assertFalse(done)
                self.assertEqual(chunks, [])


class TestIterAudio(unittest.IsolatedAsyncioTestCase):
    """Tests for _iter_audio."""

    async def test_yields_decoded_chunks_and_stops_on_done(self):
        response = _FakeStreamResponse([b"chunk1", b"chunk2"])
        collected = [c async for c in mistral_tts._iter_audio(response)]
        self.assertEqual(collected, [b"chunk1", b"chunk2"])


class TestStream(unittest.IsolatedAsyncioTestCase):
    """Tests for stream()."""

    @patch("mistral_tts.httpx.AsyncClient")
    async def test_streams_audio_bytes(self, mock_client_class):
        _install_stream_mock(mock_client_class, [b"chunk1", b"chunk2"])

        collected = b"".join([c async for c in mistral_tts.stream("Hallo Welt")])

        self.assertEqual(collected, b"chunk1chunk2")

    @patch("mistral_tts._payload")
    @patch("mistral_tts.httpx.AsyncClient")
    async def test_stream_passes_the_user_voice_id(self, mock_client_class, mock_payload):
        _install_stream_mock(mock_client_class, [b"chunk1"])
        mock_payload.return_value = {"input": "x", "model": "m", "stream": True}

        b"".join([c async for c in mistral_tts.stream("Hallo", voice_id="user-voice")])

        mock_payload.assert_called_once_with("Hallo", "user-voice")


class TestIterAudioWithoutFinalBlankLine(unittest.IsolatedAsyncioTestCase):
    async def test_event_left_in_the_buffer_still_yields_its_audio(self):
        response = _LinesResponse([_audio_line(b"first"), "", _audio_line(b"last")])

        collected = [c async for c in mistral_tts._iter_audio(response)]

        self.assertEqual(collected, [b"first", b"last"])

    async def test_unusable_event_left_in_the_buffer_yields_nothing(self):
        response = _LinesResponse(["data: not json"])

        collected = [c async for c in mistral_tts._iter_audio(response)]

        self.assertEqual(collected, [])


class TestStreamHttpError(unittest.IsolatedAsyncioTestCase):
    async def _stream_failing(self, status=401, body="invalid key", text=f"Hallo {MARKER}"):
        with _answer_in_turn(_error(status, body=body)) as requests, _no_sleep() as sleep, LogCapture() as logs:
            chunks = mistral_tts.stream(text, voice_id="voice-1")
            with self.assertRaises(httpx.HTTPStatusError) as raised:
                _ = [c async for c in chunks]
        return raised.exception, logs.lines, requests, sleep

    async def test_stream_error_is_raised_to_the_caller(self):
        error, _, _, _ = await self._stream_failing(status=401)

        self.assertEqual(error.response.status_code, 401)

    async def test_stream_error_is_logged_with_status_voice_and_answer(self):
        _, lines, _, _ = await self._stream_failing(status=401, body="invalid key")

        warnings = [line for line in lines if "Mistral TTS failed" in line]
        self.assertEqual(len(warnings), 1, lines)
        self.assertIn("HTTP 401", warnings[0])
        self.assertIn("voice=voice-1", warnings[0])
        self.assertIn("invalid key", warnings[0])

    async def test_stream_error_never_logs_the_text(self):
        _, lines, _, _ = await self._stream_failing()

        self.assertTrue(any("TTS finished" in line for line in lines), lines)
        self.assertFalse([line for line in lines if MARKER in line])

    async def test_client_errors_other_than_429_are_not_retried(self):
        for status in (400, 401, 404):
            with self.subTest(status):
                _, lines, requests, sleep = await self._stream_failing(status=status)

                self.assertEqual(len(requests), 1)
                sleep.assert_not_awaited()
                self.assertFalse([line for line in lines if "Mistral busy" in line])


class TestStreamRetriesRateLimit(unittest.IsolatedAsyncioTestCase):
    async def _stream(self, *answers, text=f"Hallo {MARKER}"):
        with _answer_in_turn(*answers) as requests, _no_sleep() as sleep, LogCapture() as logs:
            collected = b"".join([c async for c in mistral_tts.stream(text, voice_id="voice-1")])
        return collected, logs.lines, requests, sleep

    async def _stream_failing(self, *answers, text=f"Hallo {MARKER}"):
        with _answer_in_turn(*answers) as requests, _no_sleep() as sleep, LogCapture() as logs:
            chunks = mistral_tts.stream(text, voice_id="voice-1")
            with self.assertRaises(httpx.HTTPStatusError) as raised:
                _ = [c async for c in chunks]
        return raised.exception, logs.lines, requests, sleep

    async def test_audio_is_streamed_after_two_429_answers(self):
        collected, _, requests, sleep = await self._stream(
            _error(429), _error(429), _audio(b"ok")
        )

        self.assertEqual(collected, b"ok")
        self.assertEqual(len(requests), 3)
        self.assertEqual(sleep.await_count, 2)

    async def test_every_429_attempt_is_logged_and_counted(self):
        before = _count_429()

        _, lines, _, _ = await self._stream(_error(429, body="slow down"), _error(429), _audio(b"ok"))

        warnings = [line for line in lines if "Mistral TTS failed" in line]
        self.assertEqual(len(warnings), 2, lines)
        self.assertTrue(all("HTTP 429" in line and "voice=voice-1" in line for line in warnings))
        self.assertIn("slow down", warnings[0])
        self.assertEqual(_count_429() - before, 2)

    async def test_every_retry_is_logged_with_its_number(self):
        _, lines, _, _ = await self._stream(_error(429), _error(429), _audio(b"ok"))

        retries = [line for line in lines if "Mistral busy" in line]
        self.assertEqual(len(retries), 2, lines)
        self.assertIn("retry 1/3", retries[0])
        self.assertIn("retry 2/3", retries[1])

    async def test_the_text_is_never_logged_while_retrying(self):
        _, lines, _, _ = await self._stream(_error(429), _audio(b"ok"))

        self.assertTrue(any("first audio" in line for line in lines), lines)
        self.assertFalse([line for line in lines if MARKER in line])

    async def test_the_waits_grow_between_the_retries(self):
        _, _, _, sleep = await self._stream(_error(429), _error(429), _error(429), _audio(b"ok"))

        waits = [call.args[0] for call in sleep.await_args_list]
        self.assertEqual(len(waits), 3)
        self.assertLess(waits[0], waits[1])
        self.assertLess(waits[1], waits[2])

    async def test_the_last_error_is_raised_after_all_retries(self):
        answers = [_error(429, body=f"try {n}") for n in range(mistral_tts.MAX_RETRIES + 1)]

        error, _, requests, sleep = await self._stream_failing(*answers)

        self.assertEqual(error.response.status_code, 429)
        self.assertEqual(error.response.text, f"try {mistral_tts.MAX_RETRIES}")
        self.assertEqual(len(requests), mistral_tts.MAX_RETRIES + 1)
        self.assertEqual(sleep.await_count, mistral_tts.MAX_RETRIES)

    async def test_giving_up_logs_every_attempt_but_never_the_text(self):
        attempts = mistral_tts.MAX_RETRIES + 1
        before = _count_429()

        _, lines, _, _ = await self._stream_failing(*[_error(429) for _ in range(attempts)])

        warnings = [line for line in lines if "Mistral TTS failed" in line]
        retries = [line for line in lines if "Mistral busy" in line]
        self.assertEqual(len(warnings), attempts, lines)
        self.assertEqual(len(retries), mistral_tts.MAX_RETRIES, lines)
        self.assertEqual(sum("TTS finished" in line for line in lines), 1, lines)
        self.assertFalse([line for line in lines if MARKER in line])
        self.assertEqual(_count_429() - before, attempts)

    async def test_retry_after_header_sets_the_wait(self):
        _, _, _, sleep = await self._stream(_error(429, {"Retry-After": "2"}), _audio(b"ok"))

        sleep.assert_awaited_once_with(2.0)


class TestStreamRetryBudget(unittest.IsolatedAsyncioTestCase):
    async def _stream(self, *answers, request_time=0.0, text=f"Hallo {MARKER}"):
        with _answer_in_turn(*answers) as requests, _fake_clock(request_time) as sleep, LogCapture() as logs:
            collected = b"".join([c async for c in mistral_tts.stream(text, voice_id="voice-1")])
        return collected, logs.lines, requests, sleep

    async def _stream_failing(self, *answers, request_time=0.0, text=f"Hallo {MARKER}"):
        with _answer_in_turn(*answers) as requests, _fake_clock(request_time) as sleep, LogCapture() as logs:
            chunks = mistral_tts.stream(text, voice_id="voice-1")
            with self.assertRaises(httpx.HTTPStatusError) as raised:
                _ = [c async for c in chunks]
        return raised.exception, logs.lines, requests, sleep

    async def test_the_normal_backoff_fits_in_the_budget_and_ends_with_audio(self):
        with patch("mistral_tts.random.uniform", return_value=0.25):
            collected, _, requests, sleep = await self._stream(
                _error(429), _error(429), _error(429), _audio(b"ok")
            )

        self.assertEqual(collected, b"ok")
        self.assertEqual(len(requests), 4)
        self.assertEqual(sleep.await_count, 3)

    async def test_a_long_retry_after_gives_up_at_once_without_waiting(self):
        error, lines, requests, sleep = await self._stream_failing(
            _error(429, {"Retry-After": "8"}, body="slow"), _audio(b"ok")
        )

        self.assertEqual(error.response.status_code, 429)
        self.assertEqual(error.response.text, "slow")
        self.assertEqual(len(requests), 1)
        sleep.assert_not_awaited()
        self.assertEqual(sum("retry budget used up" in line for line in lines), 1, lines)
        self.assertFalse([line for line in lines if "retry 1/" in line])

    async def test_it_gives_up_before_a_wait_that_would_cross_the_budget(self):
        answers = [_error(503), _error(503, {"Retry-After": "4.5"}), _audio(b"ok")]

        error, lines, requests, sleep = await self._stream_failing(*answers)

        self.assertEqual(error.response.status_code, 503)
        self.assertEqual(len(requests), 2)
        self.assertEqual(sleep.await_count, 1)
        self.assertEqual(sum("retry budget used up" in line for line in lines), 1, lines)

    async def test_the_time_of_the_failed_requests_counts_for_the_budget(self):
        answers = [_error(429), _error(429), _audio(b"ok")]

        _, _, requests, sleep = await self._stream_failing(*answers, request_time=2.0)

        self.assertEqual(len(requests), 2)
        self.assertEqual(sleep.await_count, 1)

    async def test_the_429_that_ended_in_budget_used_up_is_counted(self):
        before = _count_429()

        await self._stream_failing(_error(429, {"Retry-After": "8"}))

        self.assertEqual(_count_429() - before, 1)

    async def test_the_text_is_never_logged_when_the_budget_is_used_up(self):
        _, lines, _, _ = await self._stream_failing(_error(429, {"Retry-After": "8"}))

        self.assertTrue(any("retry budget used up" in line for line in lines), lines)
        self.assertTrue(any("TTS finished" in line for line in lines), lines)
        self.assertFalse([line for line in lines if MARKER in line])


class TestStreamRetriesServerErrors(unittest.IsolatedAsyncioTestCase):
    async def test_5xx_answers_are_retried_but_not_counted_as_429(self):
        before = _count_429()

        with _answer_in_turn(_error(500), _error(503), _audio(b"ok")) as requests, _no_sleep() as sleep:
            collected = b"".join([c async for c in mistral_tts.stream("Hallo")])

        self.assertEqual(collected, b"ok")
        self.assertEqual(len(requests), 3)
        self.assertEqual(sleep.await_count, 2)
        self.assertEqual(_count_429(), before)

    async def test_the_last_5xx_error_is_raised_after_all_retries(self):
        answers = [_error(502) for _ in range(mistral_tts.MAX_RETRIES + 1)]

        with _answer_in_turn(*answers) as requests, _no_sleep():
            chunks = mistral_tts.stream("Hallo")
            with self.assertRaises(httpx.HTTPStatusError) as raised:
                _ = [c async for c in chunks]

        self.assertEqual(raised.exception.response.status_code, 502)
        self.assertEqual(len(requests), mistral_tts.MAX_RETRIES + 1)


class TestStreamDoesNotRetryAfterAudioStarted(unittest.IsolatedAsyncioTestCase):
    async def test_an_error_in_the_middle_of_the_stream_is_raised_not_retried(self):
        received = []

        with _answer_in_turn(_audio_then_broken(b"first"), _audio(b"second")) as requests, _no_sleep() as sleep:
            chunks = mistral_tts.stream("Hallo")
            with self.assertRaises(httpx.ReadError):
                await _collect(chunks, received)

        self.assertEqual(received, [b"first"])
        self.assertEqual(len(requests), 1)
        sleep.assert_not_awaited()


class TestRetryDelay(unittest.TestCase):
    def test_retry_after_seconds_are_used(self):
        delay = mistral_tts._retry_delay(0, httpx.Response(429, headers={"Retry-After": "3"}))

        self.assertEqual(delay, 3.0)

    def test_retry_after_is_capped_at_the_maximum(self):
        delay = mistral_tts._retry_delay(0, httpx.Response(429, headers={"Retry-After": "120"}))

        self.assertEqual(delay, 8.0)

    def test_invalid_retry_after_falls_back_to_backoff_with_jitter(self):
        for value in ("soon", "", "Wed, 21 Oct 2026 07:28:00 GMT"):
            with self.subTest(value), patch("mistral_tts.random.uniform", return_value=0.1) as jitter:
                delay = mistral_tts._retry_delay(1, httpx.Response(429, headers={"Retry-After": value}))

                self.assertAlmostEqual(delay, mistral_tts.RETRY_BASE_DELAY * 2 + 0.1)
                jitter.assert_called_once_with(0, 0.25)

    def test_missing_retry_after_uses_backoff_with_jitter(self):
        with patch("mistral_tts.random.uniform", return_value=0.2):
            delays = [mistral_tts._retry_delay(n, httpx.Response(503)) for n in range(3)]

        self.assertEqual(delays, [0.7, 1.2, 2.2])

    def test_backoff_is_capped_at_the_maximum_plus_jitter(self):
        with patch("mistral_tts.random.uniform", return_value=0.25):
            delay = mistral_tts._retry_delay(9, httpx.Response(503))

        self.assertEqual(delay, mistral_tts.RETRY_MAX_DELAY + 0.25)


class TestIsRetryable(unittest.TestCase):
    def test_only_429_and_5xx_are_retryable(self):
        retryable = {400: False, 401: False, 404: False, 429: True, 500: True, 503: True}

        self.assertEqual({s: mistral_tts._is_retryable(s) for s in retryable}, retryable)


class TestMetrics(unittest.TestCase):
    def test_429_counter_is_exposed_at_metrics(self):
        from prometheus_client import generate_latest

        self.assertIn(b"mistral_429_total", generate_latest())


class TestFirstAudioMetric(unittest.IsolatedAsyncioTestCase):
    """The tts_first_audio_seconds histogram is filled only when a first audio chunk arrived."""

    @staticmethod
    def _count(provider):
        from prometheus_client import REGISTRY
        return REGISTRY.get_sample_value("tts_first_audio_seconds_count", {"provider": provider}) or 0

    async def _run(self, source, provider):
        import main
        with patch.object(main, "_schedule_usage"):  # no database needed
            async for _ in main._metered(source, "user", provider, None, 1):
                pass

    async def test_count_grows_for_the_right_provider(self):
        async def source():
            yield b"audio"

        mock_before, mistral_before = self._count("mock"), self._count("mistral")

        await self._run(source(), "mock")

        self.assertEqual(self._count("mock"), mock_before + 1)
        self.assertEqual(self._count("mistral"), mistral_before)

    async def test_count_does_not_grow_when_the_stream_fails_before_audio(self):
        async def source():
            raise httpx.ReadError("connection lost")
            yield b""  # makes this an async generator

        before = self._count("mock")
        stream = source()  # created outside the assertRaises block: only _run may raise

        with self.assertRaises(httpx.ReadError):
            await self._run(stream, "mock")

        self.assertEqual(self._count("mock"), before)

    async def test_count_does_not_grow_for_empty_audio(self):
        async def source():
            return
            yield b""  # makes this an async generator

        before = self._count("mock")

        await self._run(source(), "mock")

        self.assertEqual(self._count("mock"), before)

    async def test_metric_is_exposed_at_metrics_without_a_user_label(self):
        from prometheus_client import generate_latest

        async def source():
            yield b"audio"

        await self._run(source(), "mock")

        lines = [l for l in generate_latest().decode().splitlines() if l.startswith("tts_first_audio_seconds_count")]
        self.assertEqual(lines and lines[0].split("{")[1].split("}")[0], 'provider="mock"')


class TestWarmup(unittest.IsolatedAsyncioTestCase):
    """Tests for warm_up()."""

    async def test_warmup_is_a_noop(self):
        self.assertEqual(await mistral_tts.warm_up(), {"status": "warm"})


class TestHealth(unittest.IsolatedAsyncioTestCase):
    """Tests for check_health()."""

    @patch("mistral_tts.httpx.AsyncClient")
    async def test_health_ok(self, mock_client_class):
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.get.return_value = MagicMock(status_code=200, json=lambda: {"data": []})
        mock_client_class.return_value = mock_client

        self.assertEqual(await mistral_tts.check_health(), {"status": "ok"})

    @patch("mistral_tts.httpx.AsyncClient")
    async def test_health_timeout(self, mock_client_class):
        import httpx
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.get.side_effect = httpx.TimeoutException("Timeout")
        mock_client_class.return_value = mock_client

        result = await mistral_tts.check_health()

        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["message"], "Mistral API Timeout")

    @patch("mistral_tts.httpx.AsyncClient")
    async def test_health_http_error(self, mock_client_class):
        import httpx
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_resp = MagicMock()
        mock_resp.status_code = 401
        mock_client.get.side_effect = httpx.HTTPStatusError(
            "Unauthorized", request=MagicMock(), response=mock_resp
        )
        mock_client_class.return_value = mock_client

        result = await mistral_tts.check_health()

        self.assertEqual(result["status"], "error")
        self.assertIn("401", result["message"])

    @patch("mistral_tts.httpx.AsyncClient")
    async def test_health_generic_exception(self, mock_client_class):
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.get.side_effect = Exception("Unexpected")
        mock_client_class.return_value = mock_client

        result = await mistral_tts.check_health()

        self.assertEqual(result["status"], "error")
        self.assertEqual(result["message"], "Internal server error")


class TestCreateVoice(unittest.IsolatedAsyncioTestCase):
    """Tests for create_voice()."""

    @patch("mistral_tts.httpx.AsyncClient")
    async def test_posts_sample_and_returns_voice_id(self, mock_client_class):
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.__aexit__.return_value = False
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"id": "voice-123"}
        mock_client.post.return_value = mock_resp
        mock_client_class.return_value = mock_client

        voice_id = await mistral_tts.create_voice("aGVsbG8=", "sample.mp3", "My voice")

        self.assertEqual(voice_id, "voice-123")
        payload = mock_client.post.call_args.kwargs["json"]
        self.assertEqual(payload["name"], "My voice")
        self.assertEqual(payload["sample_audio"], "aGVsbG8=")
        self.assertEqual(payload["sample_filename"], "sample.mp3")
        self.assertEqual(payload["retention_notice"], 1)

    @patch("mistral_tts.httpx.AsyncClient")
    async def test_raises_on_mistral_error(self, mock_client_class):
        import httpx
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.__aexit__.return_value = False
        mock_resp = MagicMock()
        mock_resp.status_code = 400
        mock_client.post.side_effect = httpx.HTTPStatusError(
            "Bad Request", request=MagicMock(), response=mock_resp
        )
        mock_client_class.return_value = mock_client

        with self.assertRaises(httpx.HTTPStatusError):
            await mistral_tts.create_voice("aGVsbG8=", "sample.mp3", "My voice")


class TestCreateVoiceHttpError(unittest.IsolatedAsyncioTestCase):
    async def _create_failing(self):
        with _answer_with(400, "bad sample"), LogCapture() as logs:
            with self.assertRaises(httpx.HTTPStatusError) as raised:
                await mistral_tts.create_voice(MARKER, "sample.mp3", "My voice")
        return raised.exception, logs.lines

    async def test_http_error_is_raised_to_the_caller(self):
        error, _ = await self._create_failing()

        self.assertEqual(error.response.status_code, 400)

    async def test_http_error_is_logged_without_the_sample(self):
        _, lines = await self._create_failing()

        warnings = [line for line in lines if "Mistral create voice failed" in line]
        self.assertEqual(len(warnings), 1, lines)
        self.assertIn("HTTP 400", warnings[0])
        self.assertIn("bad sample", warnings[0])
        self.assertFalse([line for line in lines if MARKER in line])


class TestDeleteVoice(unittest.IsolatedAsyncioTestCase):
    """Tests for delete_voice()."""

    @patch("mistral_tts.httpx.AsyncClient")
    async def test_deletes_voice_by_id(self, mock_client_class):
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.__aexit__.return_value = False
        mock_client.delete.return_value = MagicMock()
        mock_client_class.return_value = mock_client

        await mistral_tts.delete_voice("voice-123")

        url = mock_client.delete.call_args.args[0]
        self.assertEqual(url, "https://api.eu.mistral.ai/v1/audio/voices/voice-123")


class TestBaseUrl(unittest.IsolatedAsyncioTestCase):
    """MISTRAL_BASE_URL is used for speech, models and voices."""

    def test_default_is_the_eu_endpoint(self):
        self.assertEqual(mistral_tts.BASE_URL, "https://api.eu.mistral.ai")

    def test_urls_follow_base_url(self):
        with patch("mistral_tts.BASE_URL", "https://example.test"):
            self.assertEqual(mistral_tts._url("audio/speech"), "https://example.test/v1/audio/speech")
            self.assertEqual(mistral_tts._url("models"), "https://example.test/v1/models")

    @patch("mistral_tts.httpx.AsyncClient")
    async def test_all_calls_use_base_url(self, mock_client_class):
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.__aexit__.return_value = False
        mock_client.get.return_value = MagicMock()
        mock_client.post.return_value = MagicMock(json=lambda: {"id": "v1"})
        mock_client.delete.return_value = MagicMock()
        mock_client_class.return_value = mock_client
        _install_stream_mock(mock_client_class, [b"a"])
        stream_client = mock_client_class.return_value
        stream_client.get = mock_client.get
        stream_client.post = mock_client.post
        stream_client.delete = mock_client.delete

        with patch("mistral_tts.BASE_URL", "https://example.test"):
            _ = [c async for c in mistral_tts.stream("Hi")]
            await mistral_tts.check_health()
            await mistral_tts.create_voice("aGk=", "s.mp3", "n")
            await mistral_tts.delete_voice("v1")

        self.assertEqual(stream_client.stream.call_args.args[1], "https://example.test/v1/audio/speech")
        self.assertEqual(stream_client.get.call_args.args[0], "https://example.test/v1/models")
        self.assertEqual(stream_client.post.call_args.args[0], "https://example.test/v1/audio/voices")
        self.assertEqual(stream_client.delete.call_args.args[0], "https://example.test/v1/audio/voices/v1")
