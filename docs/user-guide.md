# User Guide — using the platform day-to-day

For the engineering team. Everything is driven by `make` (run `make help` for the
full list). No SSHing into anything.

## Bring it up / take it down

```bash
make up        # build + start platform, then apps; waits until the API is ready
make down      # stop + remove everything (KEEPS data + network)
make clean     # full reset: also deletes volumes + network (wipes aggregates)
make ps        # status of both stacks
```

`make up` is idempotent — run it after pulling changes to rebuild and reconcile.

## Where to look

| Surface | URL | Use it for |
|---|---|---|
| Dashboard (product) | http://localhost:8080 | what customers see — top pages, p75 LCP, experiments |
| Grafana | http://localhost:3000 | platform health, throughput, consumer lag, traces, logs |
| API docs | http://localhost:8000/docs | poke the API directly |
| Prometheus | http://localhost:9090 | raw metric queries |

In Grafana: **Dashboards → Platform Overview** (service health, ingest/process
rate, consumer lag, p75 LCP). **Explore → Loki** with `{service="api"}` for logs.
**Explore → Tempo** to follow a request `api → worker` across Kafka.

## Tail logs

```bash
make logs SERVICE=worker        # an app service (api, worker, frontend)
make logs-infra SERVICE=grafana # a platform service
```

Or use Grafana → Explore → Loki (`{service="..."}`) — same logs, searchable.

## Deploy a change

```bash
make deploy SERVICE=api          # build new image, recreate, wait until healthy
```

The image is tagged with the git SHA; the prior image is retained as `:previous`.
If the new version doesn't come up healthy, the command tells you to roll back.

## Roll back

```bash
make rollback SERVICE=api         # revert to the previous image, recreate
```

Instant revert to the last-known image — no rebuild.

## Scale the worker

```bash
make scale-worker N=3             # run 3 worker replicas (same consumer group)
make scale-worker N=1             # scale back down
```

Partitions rebalance across replicas automatically; watch **Active workers** and
the per-worker rate panel in Grafana. A dead replica's partitions reassign to
survivors in ~12s.

## Demo data

```bash
make traffic        # start the synthetic traffic generator
make traffic-stop   # stop it
```

## Add a new service (the 4th-service path, < 15 min, no platform changes)

You never edit `compose.infra.yaml`, the `Makefile`, or any observability config.
A working example lives in `services/example-service/`. Steps:

1. **Create the folder + Dockerfile.**
   ```
   services/<name>/Dockerfile        # however your service builds
   ```
2. **Add `services/<name>/service.compose.yaml`** (copy an existing one). Minimum:
   ```yaml
   services:
     <name>:
       build: ./services/<name>
       image: webperf/<name>:current
       environment: { PORT: "9300" }
       labels:                       # <-- gets you metrics + dashboards
         prometheus.scrape: "true"
         prometheus.port: "9300"
       restart: unless-stopped
       networks: [platform]
   ```
3. **Expose `/metrics`** (Prometheus format) on that port if you want metrics.
   Logs (anything on stdout) and traces (OTLP → `otel-collector:4317`) need
   nothing extra. To reach Kafka/Postgres, use `KAFKA_BROKERS` / `DATABASE_URL`.
4. **Deploy it:** `make deploy SERVICE=<name>`.

The Makefile glob picks up the fragment; Prometheus auto-discovers the target by
label; promtail ships its logs to Loki. Done — no platform edits.
