"""Tracing is off by default and never records the message text (G8)."""
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

import tracing
from testutils import MARKER


def _app() -> FastAPI:
    app = FastAPI()

    @app.get("/stream/tts")
    async def tts(text: str):
        return {"ok": True}

    @app.get("/health")
    async def health():
        return {"ok": True}

    return app


class TestTracing(unittest.TestCase):
    def test_off_without_endpoint(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertFalse(tracing.setup_tracing(FastAPI()))

    def test_query_text_never_reaches_a_span(self):
        exporter = InMemorySpanExporter()
        app = _app()
        self.assertTrue(
            tracing.setup_tracing(app, processor=SimpleSpanProcessor(exporter), instrument_httpx=False)
        )
        TestClient(app).get(f"/stream/tts?text={MARKER}")

        spans = exporter.get_finished_spans()
        self.assertTrue(spans, "the request should create a span")
        dump = json.dumps(
            [{"name": s.name, "attrs": {k: str(v) for k, v in s.attributes.items()}} for s in spans]
        )
        self.assertNotIn(MARKER, dump)
        self.assertIn("/stream/tts", dump)

    def test_health_is_not_traced(self):
        exporter = InMemorySpanExporter()
        app = _app()
        tracing.setup_tracing(app, processor=SimpleSpanProcessor(exporter), instrument_httpx=False)
        TestClient(app).get("/health")
        self.assertEqual(exporter.get_finished_spans(), ())



class _FakeSpan:
    """Records attributes like a span does."""

    def __init__(self, recording=True):
        self.recording = recording
        self.attrs = {}

    def is_recording(self):
        return self.recording

    def set_attribute(self, key, value):
        self.attrs[key] = value


def _all_attribute_text(spans) -> str:
    """Names, attributes and events of all spans as one string."""
    return json.dumps(
        [
            {
                "name": s.name,
                "attrs": {k: str(v) for k, v in s.attributes.items()},
                "events": [
                    {"name": e.name, "attrs": {k: str(v) for k, v in e.attributes.items()}}
                    for e in s.events
                ],
                "status": str(s.status.description),
            }
            for s in spans
        ]
    )


class TestRedactRequest(unittest.TestCase):
    def test_url_attributes_have_no_query(self):
        span = _FakeSpan()
        scope = {
            "scheme": "https",
            "path": "/stream/tts",
            "query_string": f"text={MARKER}".encode(),
            "headers": [(b"host", b"example.org")],
        }
        tracing._redact_request(span, scope)
        self.assertEqual(span.attrs["http.url"], "https://example.org/stream/tts")
        self.assertEqual(span.attrs["url.full"], "https://example.org/stream/tts")
        self.assertEqual(span.attrs["http.target"], "/stream/tts")
        self.assertEqual(span.attrs["url.query"], "")
        self.assertNotIn(MARKER, str(span.attrs))

    def test_none_span_does_nothing(self):
        tracing._redact_request(None, {"path": "/x"})  # must not raise

    def test_span_not_recording_is_left_alone(self):
        span = _FakeSpan(recording=False)
        tracing._redact_request(span, {"path": "/x", "headers": []})
        self.assertEqual(span.attrs, {})

    def test_missing_host_header_does_not_crash(self):
        span = _FakeSpan()
        tracing._redact_request(span, {"path": "/x", "headers": [(b"accept", b"*/*")]})
        self.assertEqual(span.attrs["http.target"], "/x")
        self.assertTrue(span.attrs["http.url"].endswith("/x"))

    def test_scope_without_headers_key_does_not_crash(self):
        span = _FakeSpan()
        tracing._redact_request(span, {})
        self.assertEqual(span.attrs["url.query"], "")


class TestSampling(unittest.TestCase):
    def test_ratio_zero_creates_no_spans(self):
        exporter = InMemorySpanExporter()
        app = _app()
        with patch.dict("os.environ", {"OTEL_TRACES_SAMPLE_RATIO": "0"}):
            tracing.setup_tracing(app, processor=SimpleSpanProcessor(exporter), instrument_httpx=False)
        TestClient(app).get("/stream/tts?text=hello")
        self.assertEqual(exporter.get_finished_spans(), ())


class TestNoLeaks(unittest.TestCase):
    def test_authorization_header_and_body_never_reach_a_span(self):
        exporter = InMemorySpanExporter()
        app = _app()

        @app.post("/chats")
        async def create(payload: dict):
            return {"ok": True}

        tracing.setup_tracing(app, processor=SimpleSpanProcessor(exporter), instrument_httpx=False)
        TestClient(app).post(
            "/chats?text=" + MARKER,
            headers={"Authorization": "Bearer token-" + MARKER},
            json={"text": MARKER},
        )
        spans = exporter.get_finished_spans()
        self.assertTrue(spans)
        dump = _all_attribute_text(spans)
        self.assertNotIn(MARKER, dump)
        self.assertNotIn("Bearer", dump)

    def test_server_error_is_recorded_without_the_query_text(self):
        exporter = InMemorySpanExporter()
        app = _app()

        @app.get("/boom")
        async def boom(text: str):
            raise RuntimeError("tts failed")

        tracing.setup_tracing(app, processor=SimpleSpanProcessor(exporter), instrument_httpx=False)
        resp = TestClient(app, raise_server_exceptions=False).get(f"/boom?text={MARKER}")
        self.assertEqual(resp.status_code, 500)

        spans = exporter.get_finished_spans()
        self.assertTrue(spans)
        server_spans = [s for s in spans if s.attributes.get("http.status_code") == 500
                        or s.attributes.get("http.response.status_code") == 500]
        error_spans = [s for s in spans if s.status.status_code.name == "ERROR"]
        self.assertTrue(server_spans or error_spans, "the 500 should be visible on a span")
        self.assertNotIn(MARKER, _all_attribute_text(spans))


class TestSetupSwitch(unittest.TestCase):
    def test_off_leaves_the_app_without_otel_middleware(self):
        app = _app()
        before = len(app.user_middleware)
        with patch.dict("os.environ", {}, clear=True):
            self.assertFalse(tracing.setup_tracing(app))
        self.assertEqual(len(app.user_middleware), before)

    def test_empty_endpoint_counts_as_off(self):
        app = _app()
        before = len(app.user_middleware)
        with patch.dict("os.environ", {"OTEL_EXPORTER_OTLP_ENDPOINT": ""}, clear=True):
            self.assertFalse(tracing.setup_tracing(app))
        self.assertEqual(len(app.user_middleware), before)

    def test_main_app_is_not_instrumented_without_otel_env(self):
        # Do not reload main here: other tests patch "main.<name>" by string, and a second
        # copy of the module in sys.modules would make those patches miss the real app.
        import main

        self.assertIs(main.setup_tracing, tracing.setup_tracing)
        if not os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
            self.assertFalse(getattr(main.app, "_is_instrumented_by_opentelemetry", False))


class _OkHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):  # keep the test output quiet
        pass


class TestHttpxInstrumentation(unittest.TestCase):
    def tearDown(self):
        HTTPXClientInstrumentor().uninstrument()

    def test_httpx_is_instrumented_by_default_and_can_be_skipped(self):
        with patch.object(tracing, "HTTPXClientInstrumentor") as instrumentor:
            tracing.setup_tracing(_app(), processor=SimpleSpanProcessor(InMemorySpanExporter()))
            instrumentor.return_value.instrument.assert_called_once()
        with patch.object(tracing, "HTTPXClientInstrumentor") as instrumentor:
            tracing.setup_tracing(
                _app(), processor=SimpleSpanProcessor(InMemorySpanExporter()), instrument_httpx=False
            )
            instrumentor.return_value.instrument.assert_not_called()

    def test_outgoing_call_makes_a_span_without_body_or_headers(self):
        exporter = InMemorySpanExporter()
        server = HTTPServer(("127.0.0.1", 0), _OkHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            tracing.setup_tracing(_app(), processor=SimpleSpanProcessor(exporter))
            url = f"http://127.0.0.1:{server.server_port}/v1/audio/speech"
            httpx.post(url, json={"input": MARKER}, headers={"Authorization": "Bearer " + MARKER})
        finally:
            server.shutdown()
            server.server_close()

        spans = exporter.get_finished_spans()
        self.assertTrue(spans, "the outgoing call should create a client span")
        dump = _all_attribute_text(spans)
        self.assertNotIn(MARKER, dump)
        self.assertNotIn("Bearer", dump)


if __name__ == "__main__":
    unittest.main()
