"""Configuration sourced strictly from environment variables (12-factor)."""
from __future__ import annotations

import os


class Settings:
    """Runtime settings. All config comes from env, with sane defaults."""

    def __init__(self) -> None:
        # Kafka bootstrap servers, comma-separated (e.g. "redpanda:9092").
        self.kafka_brokers: str = os.getenv("KAFKA_BROKERS", "localhost:9092")
        # Postgres DSN (e.g. "postgres://app:app@postgres:5432/app").
        self.database_url: str = os.getenv("DATABASE_URL", "postgres://app:app@localhost:5432/app")
        # HTTP port to listen on.
        self.port: int = int(os.getenv("PORT", "8000"))
        # Log level for structured logging.
        self.log_level: str = os.getenv("LOG_LEVEL", "INFO").upper()
        # Kafka topic events are produced to.
        self.kafka_topic: str = os.getenv("KAFKA_TOPIC", "events")
        # CORS allowed origins, comma-separated. "*" allows all (dev default).
        self.cors_origins: str = os.getenv("CORS_ORIGINS", "*")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
