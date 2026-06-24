"""OpenTelemetry distributed tracing setup (additive, resilient).

Sets up a TracerProvider exporting OTLP spans over gRPC to a collector. The setup
never blocks app startup or requests: the BatchSpanProcessor exports in the
background and silently drops/retries if the collector is unreachable.

Tracing is toggleable via OTEL_TRACES_ENABLED (default "true"). When disabled,
init_tracing() is a no-op and no provider/exporter is created.

Env vars:
- OTEL_TRACES_ENABLED            enable/disable tracing (default "true")
- OTEL_SERVICE_NAME              resource service.name (default "api")
- OTEL_EXPORTER_OTLP_ENDPOINT    collector gRPC endpoint
                                 (default "http://otel-collector:4317")
"""
from __future__ import annotations

import os

from .logging_config import get_logger

log = get_logger("api.tracing")

# Header key used to carry W3C trace context on Kafka messages. The Go worker
# reads this header to continue the same trace when it consumes the event.
TRACEPARENT_HEADER = "traceparent"

_initialized = False


def traces_enabled() -> bool:
    return os.getenv("OTEL_TRACES_ENABLED", "true").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


def init_tracing() -> None:
    """Configure the global TracerProvider. Safe to call once at startup.

    Never raises: any failure leaves tracing disabled but the app running.
    """
    global _initialized
    if _initialized:
        return
    if not traces_enabled():
        log.info("tracing disabled (OTEL_TRACES_ENABLED)")
        return

    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
            OTLPSpanExporter,
        )
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        endpoint = os.getenv(
            "OTEL_EXPORTER_OTLP_ENDPOINT", "http://otel-collector:4317"
        )
        service_name = os.getenv("OTEL_SERVICE_NAME", "api")

        resource = Resource.create({"service.name": service_name})
        provider = TracerProvider(resource=resource)
        # insecure=True: plaintext gRPC to the in-cluster collector.
        exporter = OTLPSpanExporter(endpoint=endpoint, insecure=True)
        # BatchSpanProcessor exports off the request path and drops on failure,
        # so an unreachable collector never blocks startup or requests.
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)

        _initialized = True
        log.info(
            "tracing initialized",
            extra={"extra": {"endpoint": endpoint, "service_name": service_name}},
        )
    except Exception as exc:  # noqa: BLE001
        # Tracing must never take down the app.
        log.warning(
            "tracing init failed; continuing without tracing",
            extra={"extra": {"error": str(exc)}},
        )


def instrument_fastapi(app) -> None:
    """Add incoming-request spans, excluding /healthz and /metrics."""
    if not _initialized:
        return
    try:
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

        # excluded_urls: comma-separated regexes matched against the request path.
        FastAPIInstrumentor.instrument_app(
            app, excluded_urls="healthz,metrics"
        )
        log.info("fastapi instrumented for tracing")
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "fastapi instrumentation failed; continuing",
            extra={"extra": {"error": str(exc)}},
        )


def inject_trace_context_headers(
    headers: list[tuple[str, bytes]] | None = None,
) -> list[tuple[str, bytes]]:
    """Inject the current trace context into Kafka-style headers.

    Returns a list of (key, bytes) tuples suitable for aiokafka's
    ``headers=`` argument, carrying a W3C ``traceparent`` header. If tracing is
    disabled or no active context exists, returns the input unchanged.
    """
    out = list(headers) if headers else []
    if not _initialized:
        return out
    try:
        from opentelemetry.trace.propagation.tracecontext import (
            TraceContextTextMapPropagator,
        )

        carrier: dict[str, str] = {}
        TraceContextTextMapPropagator().inject(carrier)
        for key, value in carrier.items():
            out.append((key, value.encode("utf-8")))
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "trace context injection failed; producing without headers",
            extra={"extra": {"error": str(exc)}},
        )
    return out
