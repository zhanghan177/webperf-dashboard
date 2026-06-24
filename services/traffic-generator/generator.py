"""Traffic generator: mimics the SDK by streaming example events to the API.

Loads a fixed set of realistic payloads, then on each tick picks one, stamps it
with the current timestamp, jitters lcp_ms, sometimes mints a fresh session_id,
and POSTs it to {API_URL}/events. Exercises the full pipeline (no Kafka shortcut).

Config via env:
  API_URL        base URL of the API (default http://api:8000)
  RATE_PER_SEC   events/sec across all sites (default 10)
  DURATION_SEC   how long to run; 0 = forever (default 0)
  LOG_LEVEL      logging level (default INFO)

Logs concise JSON lines to stdout (Loki-friendly via Docker log driver).
"""

import json
import logging
import os
import random
import sys
import time
import uuid
from pathlib import Path

import httpx

PAYLOADS_PATH = Path(__file__).resolve().parent / "payloads.json"

# Realistic clamps for LCP so jitter never produces nonsense values.
LCP_MIN_MS = 200
LCP_MAX_MS = 15000

# Probability that a tick mints a fresh session_id instead of reusing the seed.
FRESH_SESSION_PROB = 0.7


class JsonLogFormatter(logging.Formatter):
    """Render log records as single-line JSON for structured ingestion."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(record.created)),
            "level": record.levelname,
            "service": "traffic-generator",
            "msg": record.getMessage(),
        }
        extra = getattr(record, "extra_fields", None)
        if extra:
            payload.update(extra)
        return json.dumps(payload, separators=(",", ":"))


def get_logger() -> logging.Logger:
    logger = logging.getLogger("traffic-generator")
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    logger.setLevel(getattr(logging, level, logging.INFO))
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter())
    logger.handlers.clear()
    logger.addHandler(handler)
    logger.propagate = False
    return logger


log = get_logger()


def log_event(level: int, msg: str, **fields) -> None:
    log.log(level, msg, extra={"extra_fields": fields})


def load_config() -> dict:
    api_url = os.environ.get("API_URL", "http://api:8000").rstrip("/")
    try:
        rate = float(os.environ.get("RATE_PER_SEC", "10"))
    except ValueError:
        rate = 10.0
    if rate <= 0:
        rate = 10.0
    try:
        duration = float(os.environ.get("DURATION_SEC", "0"))
    except ValueError:
        duration = 0.0
    return {"api_url": api_url, "rate": rate, "duration": duration}


def load_payloads() -> list[dict]:
    with PAYLOADS_PATH.open("r", encoding="utf-8") as fh:
        payloads = json.load(fh)
    if not isinstance(payloads, list) or not payloads:
        raise ValueError("payloads.json must be a non-empty JSON array")
    return payloads


def jitter_lcp(base_lcp: int) -> int:
    """Apply lognormal-ish jitter around 1.0 and clamp to sane bounds."""
    factor = random.lognormvariate(0.0, 0.18)  # median 1.0, gentle spread
    value = int(round(base_lcp * factor))
    return max(LCP_MIN_MS, min(LCP_MAX_MS, value))


def build_event(seed: dict) -> dict:
    session_id = (
        f"sess-{uuid.uuid4().hex[:12]}"
        if random.random() < FRESH_SESSION_PROB
        else seed["session_id"]
    )
    return {
        "site_id": seed["site_id"],
        "page_url": seed["page_url"],
        "lcp_ms": jitter_lcp(int(seed["lcp_ms"])),
        "timestamp": int(time.time()),
        "session_id": session_id,
    }


def wait_for_api(client: httpx.Client, api_url: str) -> None:
    """Block (with backoff) until the API is reachable; it may start after us."""
    attempt = 0
    delay = 1.0
    while True:
        attempt += 1
        try:
            resp = client.get(f"{api_url}/healthz", timeout=5.0)
            if resp.status_code < 500:
                log_event(
                    logging.INFO,
                    "api reachable",
                    api_url=api_url,
                    status=resp.status_code,
                    attempts=attempt,
                )
                return
            reason = f"status {resp.status_code}"
        except httpx.HTTPError as exc:
            reason = type(exc).__name__
        log_event(
            logging.WARNING,
            "waiting for api",
            api_url=api_url,
            attempt=attempt,
            reason=reason,
            retry_in_s=round(delay, 1),
        )
        time.sleep(delay)
        delay = min(delay * 1.5, 10.0)


def run() -> None:
    cfg = load_config()
    payloads = load_payloads()
    interval = 1.0 / cfg["rate"]

    log_event(
        logging.INFO,
        "starting traffic generator",
        api_url=cfg["api_url"],
        rate_per_sec=cfg["rate"],
        duration_sec=cfg["duration"],
        payloads=len(payloads),
    )

    with httpx.Client(timeout=10.0) as client:
        wait_for_api(client, cfg["api_url"])

        events_url = f"{cfg['api_url']}/events"
        sent = 0
        errors = 0
        start = time.monotonic()
        last_report = start
        report_every = 5.0  # seconds

        while True:
            tick_start = time.monotonic()

            event = build_event(random.choice(payloads))
            try:
                resp = client.post(events_url, json=event)
                if resp.status_code >= 400:
                    errors += 1
                    log_event(
                        logging.WARNING,
                        "post rejected",
                        status=resp.status_code,
                        site_id=event["site_id"],
                        page_url=event["page_url"],
                    )
                else:
                    sent += 1
            except httpx.HTTPError as exc:
                errors += 1
                log_event(
                    logging.WARNING,
                    "post failed",
                    error=type(exc).__name__,
                    site_id=event["site_id"],
                )

            now = time.monotonic()
            if now - last_report >= report_every:
                elapsed = now - start
                log_event(
                    logging.INFO,
                    "progress",
                    sent=sent,
                    errors=errors,
                    target_rate=cfg["rate"],
                    actual_rate=round(sent / elapsed, 2) if elapsed > 0 else 0.0,
                    elapsed_s=round(elapsed, 1),
                )
                last_report = now

            if cfg["duration"] > 0 and (now - start) >= cfg["duration"]:
                break

            # Pace to the target rate; skip sleeping if we're already behind.
            sleep_for = interval - (time.monotonic() - tick_start)
            if sleep_for > 0:
                time.sleep(sleep_for)

        elapsed = time.monotonic() - start
        log_event(
            logging.INFO,
            "finished",
            sent=sent,
            errors=errors,
            elapsed_s=round(elapsed, 1),
            actual_rate=round(sent / elapsed, 2) if elapsed > 0 else 0.0,
        )


if __name__ == "__main__":
    try:
        run()
    except KeyboardInterrupt:
        log_event(logging.INFO, "interrupted, shutting down")
