"""Optional OpenTelemetry tracing. Off unless OTEL_EXPORTER_OTLP_ENDPOINT is set.

Privacy (G8): GET /stream/tts?text=... carries the message text in the query string.
The query must never reach a span, so the request hook below overwrites every URL attribute.
"""
import logging
import os

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanProcessor
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased

logger = logging.getLogger("myecho.tracing")

# Health checks (Gatus, every 30 s) and metrics scrapes would only add noise.
EXCLUDED_URLS = "health,metrics"


def _redact_request(span, scope: dict) -> None:
    """Server request hook: keeps scheme, host and path, drops the query string."""
    if span is None or not span.is_recording():
        return
    path = scope.get("path", "")
    host = next((v.decode() for k, v in scope.get("headers", []) if k == b"host"), "")
    url = f"{scope.get('scheme', 'http')}://{host}{path}"
    # Old and new semantic convention names, so it works with either.
    span.set_attribute("http.url", url)
    span.set_attribute("url.full", url)
    span.set_attribute("http.target", path)
    span.set_attribute("url.query", "")


def setup_tracing(
    app: FastAPI,
    processor: SpanProcessor | None = None,
    instrument_httpx: bool = True,
) -> bool:
    """Turns tracing on when OTEL_EXPORTER_OTLP_ENDPOINT is set. Returns True when it is on.

    `processor` and `instrument_httpx` exist for tests only.
    """
    if processor is None and not os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return False

    ratio = float(os.getenv("OTEL_TRACES_SAMPLE_RATIO", "1.0"))
    resource = Resource.create({"service.name": os.getenv("OTEL_SERVICE_NAME", "myecho-backend")})
    provider = TracerProvider(resource=resource, sampler=ParentBased(TraceIdRatioBased(ratio)))
    # The OTLP exporter reads the endpoint from OTEL_EXPORTER_OTLP_ENDPOINT itself.
    provider.add_span_processor(processor or BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)

    FastAPIInstrumentor.instrument_app(
        app,
        tracer_provider=provider,
        excluded_urls=EXCLUDED_URLS,
        server_request_hook=_redact_request,
    )
    if instrument_httpx:
        # Shows the call to Mistral as a child span. Bodies and headers are not recorded.
        HTTPXClientInstrumentor().instrument(tracer_provider=provider)
    logger.info("tracing on, sample ratio %s", ratio)
    return True
