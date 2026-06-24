"""FastAPI application: ingest events to Kafka, serve read endpoints from Postgres."""
from __future__ import annotations

import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from .config import settings
from .db import Database
from .kafka_producer import KafkaProducer
from .logging_config import configure_logging, get_logger
from .metrics import (
    events_produce_errors_total,
    events_produced_total,
    http_request_duration_seconds,
    http_requests_total,
)
from .schemas import ConfigResponse, Event, PageRow, TrendPoint
from .tracing import init_tracing, instrument_fastapi

configure_logging(settings.log_level)
log = get_logger("api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Tracing first so spans cover startup-time produces. Resilient: never blocks.
    init_tracing()
    instrument_fastapi(app)
    # Lazy/retrying connections: app must not crash-loop if deps are down.
    app.state.producer = KafkaProducer(settings.kafka_brokers, settings.kafka_topic)
    app.state.producer.start_background_connect()
    app.state.db = Database(settings.database_url)
    await app.state.db.start()
    log.info("api started", extra={"extra": {"port": settings.port}})
    try:
        yield
    finally:
        await app.state.producer.stop()
        await app.state.db.stop()
        log.info("api stopped")


app = FastAPI(title="Web Performance Monitoring API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    # Use the matched route template (e.g. "/sites/{site_id}/pages") as the label
    # to keep cardinality bounded; fall back to raw path before routing resolves.
    start = time.perf_counter()
    response = await call_next(request)
    elapsed = time.perf_counter() - start
    route = request.scope.get("route")
    path = getattr(route, "path", request.url.path)
    http_requests_total.labels(request.method, path, str(response.status_code)).inc()
    http_request_duration_seconds.labels(request.method, path).observe(elapsed)
    return response


@app.post("/events", status_code=202)
async def post_events(event: Event, request: Request):
    producer: KafkaProducer = request.app.state.producer
    try:
        # Key by session_id (high cardinality) so events spread evenly across
        # partitions -> worker replicas share load. Per-site ordering isn't needed:
        # the worker recomputes aggregates from the DB (order-independent, idempotent).
        await producer.produce(key=event.session_id, value=event.model_dump())
        events_produced_total.inc()
    except RuntimeError:
        # Producer not ready yet (broker unreachable).
        events_produce_errors_total.inc()
        raise HTTPException(status_code=503, detail="event ingestion temporarily unavailable")
    except Exception as exc:  # noqa: BLE001
        events_produce_errors_total.inc()
        log.error("failed to produce event", extra={"extra": {"error": str(exc)}})
        raise HTTPException(status_code=502, detail="failed to produce event")
    return {"status": "accepted"}


@app.get("/config/{site_id}", response_model=ConfigResponse)
async def get_config(site_id: str, request: Request):
    db: Database = request.app.state.db
    row = await db.get_site_config(site_id)
    if row is None:
        raise HTTPException(status_code=404, detail="site config not found")
    return ConfigResponse(sampling_rate=row["sampling_rate"], experiments=row["experiments"])


@app.get("/sites/{site_id}/pages", response_model=list[PageRow])
async def get_pages(
    site_id: str,
    request: Request,
    limit: int = Query(10, ge=1, le=100),
):
    db: Database = request.app.state.db
    rows = await db.get_top_pages(site_id, limit)
    return [PageRow(**r) for r in rows]


@app.get("/sites/{site_id}/trend", response_model=list[TrendPoint])
async def get_trend(
    site_id: str,
    request: Request,
    page_url: str = Query(..., description="Page URL, e.g. /home"),
):
    db: Database = request.app.state.db
    rows = await db.get_trend(site_id, page_url)
    return [TrendPoint(**r) for r in rows]


@app.get("/healthz")
async def healthz(request: Request):
    # Liveness returns 200. We also surface dependency readiness for visibility.
    producer: KafkaProducer = request.app.state.producer
    db: Database = request.app.state.db
    db_ready = await db.ready()
    body = {
        "status": "ok",
        "kafka_ready": producer.ready,
        "db_ready": db_ready,
    }
    return JSONResponse(content=body, status_code=200)


@app.get("/metrics")
async def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
