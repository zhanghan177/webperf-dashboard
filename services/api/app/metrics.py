"""Prometheus metrics definitions."""
from __future__ import annotations

from prometheus_client import Counter, Histogram

# HTTP-level metrics (labelled by method/path-template/status).
http_requests_total = Counter(
    "http_requests_total",
    "Total HTTP requests.",
    ["method", "path", "status"],
)

http_request_duration_seconds = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds.",
    ["method", "path"],
)

# Domain metrics.
events_produced_total = Counter(
    "events_produced_total",
    "Total events successfully produced to Kafka.",
)

events_produce_errors_total = Counter(
    "events_produce_errors_total",
    "Total errors while producing events to Kafka.",
)
