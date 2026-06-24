# example-service

A minimal service that exists to demonstrate the platform's **add-a-service
convention** (see [docs/user-guide.md](../../docs/user-guide.md)). It was added
with zero changes to any platform file.

- `GET /` → hello JSON
- `GET /healthz` → liveness
- `GET /metrics` → Prometheus (`example_requests_total`, `example_heartbeats_total`)
- logs structured JSON to stdout (picked up by Loki)

Exposed on http://localhost:8090. Build/run via the platform: `make deploy
SERVICE=example-service` (or just `make up`, which includes it via the glob).

Delete the `services/example-service/` folder to remove it — nothing else
references it.
