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
            try:
                producer = AIOKafkaProducer(
                    bootstrap_servers=self._brokers,
                    value_serializer=lambda v: json.dumps(v).encode("utf-8"),
                    key_serializer=lambda k: k.encode("utf-8") if k is not None else None,
                    enable_idempotence=True,
                    acks="all",
                )
                await producer.start()
                self._producer = producer
                self._ready = True
                log.info(
                    "kafka producer started",
                    extra={"extra": {"brokers": self._brokers, "topic": self._topic}},
                )
                return
            except (KafkaError, OSError, asyncio.TimeoutError) as exc:
                log.warning(
                    "kafka producer connect failed, retrying",
                    extra={"extra": {"error": str(exc), "retry_in_s": backoff}},
                )
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, max_backoff)

    async def produce(self, key: str, value: dict) -> None:
        """Produce an event. Raises if the producer is not ready."""
        if not self._ready or self._producer is None:
            raise RuntimeError("kafka producer not ready")
        # send_and_wait gives us per-message delivery confirmation.
        await self._producer.send_and_wait(self._topic, key=key, value=value)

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
