# Runbook — worker down / consumer lag growing

**Scope:** the aggregation worker has stopped consuming (crash, bad deploy, or
killed pod) and Kafka consumer lag is climbing. The dashboard's numbers go stale
while ingestion keeps accepting events.

## Symptoms

- Grafana **Platform Overview** → **Consumer group lag** climbing steadily.
- **Active workers** = 0 (or fewer than expected).
- **Process rate** (events consumed/sec) drops to ~0 while **Ingest rate** stays up.
- Dashboard (http://localhost:8080) p75/top-pages stop updating (`last_seen` ages).

## Impact

Low urgency, no data loss. Events keep being accepted by the API and durably
queued in Redpanda. Aggregates are stale but will catch up once a worker runs —
the worker reads from its last committed offset and replays the backlog. Nothing
is dropped because offsets are committed only after a successful DB write
(at-least-once), and aggregates are recomputed idempotently from the event table.

## First: check Grafana (start here)

Open **Grafana → Dashboards → Platform Overview** (http://localhost:3000). Read
these panels, in order:

1. **Consumer group lag** (top row) — the primary signal. Is the line climbing? A
   steadily rising lag means events are arriving but not being processed. Note
   *which* partitions are lagging.
2. **Active workers** (stat) — how many replicas are alive? `0` = total stall;
   fewer than expected = a replica died and the rest are absorbing its partitions.
3. **Process rate PER WORKER** — is a worker flat at `0` while others carry load?
   That pinpoints the dead/stuck replica. After recovery, the survivors' lines
   should rise (catching up) then settle, and lag should fall back toward 0.
4. **Ingest rate** — if ingest is still healthy while process rate dropped, the
   API is fine and the problem is isolated to the worker tier.

Cross-check the logs from the same screen: **Explore → Loki**, `{service="worker"}`
— look for panics, DB-connect errors, or a crash loop.

## Then confirm at the source (CLI)

```bash
make ps                                   # is worker Up? how many replicas?
make logs SERVICE=worker                  # crash loop? DB/broker errors?
docker exec webperf-platform-redpanda-1 \
  rpk group describe aggregators --brokers redpanda:9092   # LAG + members per partition
```
LAG per partition > 0 and rising, with few/no members, confirms it.

## Diagnose → Resolve

| Cause | Tell | Fix |
|---|---|---|
| Worker crashed / not running | `make ps` shows worker exited; logs show panic | `make start SERVICE=worker` (or `make restart SERVICE=worker`) |
| Bad deploy | lag started right after a `make deploy SERVICE=worker`; logs show new error | `make rollback SERVICE=worker` |
| Postgres unreachable | worker logs: DB connect/write errors; `make ps` Postgres unhealthy | recover Postgres first (`make logs-infra SERVICE=postgres`), then worker recovers on its own (it retries) |
| Under-provisioned (lag grows under load even while healthy) | one worker can't keep up | `make scale-worker N=2` (or higher) — partitions spread across replicas |

For a single crashed/killed worker the first action is almost always:
```bash
make restart SERVICE=worker
```

## Verify recovery

- Grafana: **Consumer group lag** falls back toward 0; **Process rate** > **Ingest
  rate** until it catches up; **Active workers** ≥ 1.
- Dashboard `last_seen` becomes current again.
- `rpk group describe aggregators` shows LAG returning to ~0.

## Why this is safe (the design that makes it boring)

- **Durable queue:** Redpanda retains events; a down worker just stops *reading*.
- **Replay from offset:** on restart the worker resumes at its last committed
  offset and drains the backlog.
- **Commit-after-write:** offsets advance only after the DB write succeeds, so an
  in-flight event at crash time is redelivered, not lost.
- **Idempotent aggregates:** the worker recomputes from the `events` table, so
  redelivery can't double-count.
- **Fast failover (scaled case):** with ≥2 replicas, a dead worker's partitions
  reassign to survivors in ~12s (tuned session timeout + cooperative-sticky
  balancer) — usually no human action needed.

## Follow-up / prevention

- If recurring under load, raise the baseline replica count (`make scale-worker`).
- The crash auto-restarts (`restart: unless-stopped`); persistent crash-looping
  needs a code fix — inspect `make logs SERVICE=worker`.
- Not yet built (see [design.md](design.md)): an alert on `consumer_group_lag`
  crossing a threshold so this pages instead of being noticed on the dashboard.
