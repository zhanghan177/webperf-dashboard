-- Platform-owned schema for the web-performance-monitoring platform.
-- Applied at `make up` by the one-shot `migrate` step (see compose.base.yaml),
-- in filename order. Idempotent (IF NOT EXISTS) so re-running `make up` is safe.
--
-- Ownership (see docs/contracts.md):
--   worker = writer of events / page_aggregates / lcp_trend
--   api    = reader (+ reads site_config)
-- Neither service creates or migrates tables; the platform owns this file.

-- Raw events (written by worker on consume; at-least-once, dupes tolerated).
CREATE TABLE IF NOT EXISTS events (
  id          BIGSERIAL PRIMARY KEY,
  site_id     TEXT        NOT NULL,
  page_url    TEXT        NOT NULL,
  lcp_ms      INTEGER     NOT NULL,
  ts          TIMESTAMPTZ NOT NULL,        -- from event.timestamp (epoch s)
  session_id  TEXT        NOT NULL,
  ingested_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_events_site_page_ts ON events (site_id, page_url, ts DESC);

-- Rolling aggregates per (site_id, page_url) (maintained by worker).
CREATE TABLE IF NOT EXISTS page_aggregates (
  site_id     TEXT        NOT NULL,
  page_url    TEXT        NOT NULL,
  event_count BIGINT      NOT NULL,
  p75_lcp_ms  DOUBLE PRECISION,
  last_seen   TIMESTAMPTZ NOT NULL,
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (site_id, page_url)
);

-- p75 LCP trend, 1-minute buckets (maintained by worker).
CREATE TABLE IF NOT EXISTS lcp_trend (
  site_id     TEXT        NOT NULL,
  page_url    TEXT        NOT NULL,
  bucket_ts   TIMESTAMPTZ NOT NULL,        -- date_trunc('minute', ts)
  p75_lcp_ms  DOUBLE PRECISION NOT NULL,
  event_count BIGINT      NOT NULL,
  PRIMARY KEY (site_id, page_url, bucket_ts)
);

-- SDK config per site (read by API GET /config; seeded by 002_seed.sql).
CREATE TABLE IF NOT EXISTS site_config (
  site_id       TEXT PRIMARY KEY,
  sampling_rate DOUBLE PRECISION NOT NULL DEFAULT 1.0,
  experiments   JSONB NOT NULL DEFAULT '[]'    -- [{ "id","name","variant" }, ...]
);
