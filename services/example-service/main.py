"""Minimal 4th service — exists to demonstrate the platform's add-a-service
convention. Exposes /healthz + /metrics (Prometheus) and logs JSON to stdout, so
it is auto-discovered for metrics, logs, and dashboards with no platform changes."""
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest

PORT = int(os.environ.get("PORT", "9300"))
requests_total = Counter("example_requests_total", "Requests handled", ["path"])
heartbeats_total = Counter("example_heartbeats_total", "Background heartbeats emitted")


def log(**kw):
    print(json.dumps({"ts": time.time(), "service": "example-service", **kw}), flush=True)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/metrics":
            self.send_response(200)
            self.send_header("Content-Type", CONTENT_TYPE_LATEST)
            self.end_headers()
            self.wfile.write(generate_latest())
            return
        requests_total.labels(path).inc()
        if path == "/healthz":
            self._json(200, {"status": "ok"})
        else:
            self._json(200, {"service": "example-service", "msg": "hello from the 4th service"})

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence default stderr access logs
        pass


def heartbeat():
    while True:
        heartbeats_total.inc()
        log(level="info", event="heartbeat")
        time.sleep(15)


if __name__ == "__main__":
    threading.Thread(target=heartbeat, daemon=True).start()
    log(level="info", event="starting", port=PORT)
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
