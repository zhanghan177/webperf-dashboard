"""Async Kafka producer (aiokafka) with lazy, retrying startup.

The API may boot before the broker is reachable. We never block app startup on
Kafka: a background task keeps trying to start the producer, and /healthz reports
readiness. Producing while not-ready raises, which the route turns into a 503.
"""
from __future__ import annotations

import asyncio
import json

from aiokafka import AIOKafkaProducer
from aiokafka.errors import KafkaError

from .logging_config import get_logger
from .tracing import inject_trace_context_headers

log = get_logger("api.kafka")


class KafkaProducer:
    def __init__(self, brokers: str, topic: str) -> None:
        self._brokers = brokers
        self._topic = topic
        self._producer: AIOKafkaProducer | None = None
        self._ready = False
        self._connect_task: asyncio.Task | None = None
        self._stopping = False

    @property
    def ready(self) -> bool:
        return self._ready

    def start_background_connect(self) -> None:
        """Kick off a background task that connects with retry/backoff."""
        if self._connect_task is None:
            self._connect_task = asyncio.create_task(self._connect_with_retry())

    async def _connect_with_retry(self) -> None:
        backoff = 1.0
        max_backoff = 30.0
        while not self._stopping and not self._ready:
            producer = AIOKafkaProducer(
                bootstrap_servers=self._brokers,
                value_serializer=lambda v: json.dumps(v).encode("utf-8"),
                key_serializer=lambda k: k.encode("utf-8") if k is not None else None,
                enable_idempotence=True,
                acks="all",
            )
            try:
                await producer.start()
                self._producer = producer
                self._ready = True
                log.info(
                    "kafka producer started",
                    extra={"extra": {"brokers": self._brokers, "topic": self._topic}},
                )
                return
            except (KafkaError, OSError, asyncio.TimeoutError) as exc:
                # Clean up the partially-started producer to avoid leaking sockets.
                try:
                    await producer.stop()
                except Exception:  # noqa: BLE001
                    pass
                log.warning(
                    "kafka producer connect failed, retrying",
                    extra={"extra": {"error": str(exc), "retry_in_s": backoff}},
                )
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, max_backoff)

    async def produce(self, key: str, value: dict) -> None:
        """Produce an event. Raises if the producer is not ready.

        Wraps the send in a "events publish" span and injects the current trace
        context into the Kafka record headers (W3C "traceparent") so a consumer
        can continue the same trace.
        """
        if not self._ready or self._producer is None:
            raise RuntimeError("kafka producer not ready")

        from opentelemetry import trace
        from opentelemetry.trace import SpanKind

        tracer = trace.get_tracer("api.kafka")
        with tracer.start_as_current_span(
            "events publish", kind=SpanKind.PRODUCER
        ) as span:
            span.set_attribute("messaging.system", "kafka")
            span.set_attribute("messaging.destination", self._topic)
            span.set_attribute("messaging.destination_kind", "topic")
            # Inject the active trace context into Kafka headers (after the span
            # is current, so the child consumer links to THIS span).
            headers = inject_trace_context_headers()
            # send_and_wait gives us per-message delivery confirmation.
            await self._producer.send_and_wait(
                self._topic, key=key, value=value, headers=headers
            )

    async def stop(self) -> None:
        self._stopping = True
        if self._connect_task is not None:
            self._connect_task.cancel()
            try:
                await self._connect_task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        if self._producer is not None:
            await self._producer.stop()
            self._producer = None
        self._ready = False
