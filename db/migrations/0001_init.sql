-- Platform-owned schema. Applied by the one-shot `migrate` step at `make up`.
-- Idempotent (IF NOT EXISTS + ON CONFLICT) so re-running is safe; we skip a
-- migration-version table at MVP scale (a deliberate simplification — see design.md).

-- Raw events (written by the worker on consume; at-least-once, dupes tolerated).
CREATE TABLE IF NOT EXISTS events (
  id          BIGSERIAL PRIMARY KEY,
  site_id     TEXT        NOT NULL,
  page_url    TEXT        NOT NULL,
  lcp_ms      INTEGER     NOT NULL,
  ts          TIMESTAMPTZ NOT NULL,
  session_id  TEXT        NOT NULL,
  ingested_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_events_site_page_ts ON events (site_id, page_url, ts DESC);

-- Rolling aggregates per (site_id, page_url) (maintained by the worker).
CREATE TABLE IF NOT EXISTS page_aggregates (
  site_id     TEXT        NOT NULL,
  page_url    TEXT        NOT NULL,
  event_count BIGINT      NOT NULL,
  p75_lcp_ms  DOUBLE PRECISION,
  last_seen   TIMESTAMPTZ NOT NULL,
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (site_id, page_url)
);

-- p75 LCP trend, 1-minute buckets (maintained by the worker).
CREATE TABLE IF NOT EXISTS lcp_trend (
  site_id     TEXT        NOT NULL,
  page_url    TEXT        NOT NULL,
  bucket_ts   TIMESTAMPTZ NOT NULL,
  p75_lcp_ms  DOUBLE PRECISION NOT NULL,
  event_count BIGINT      NOT NULL,
  PRIMARY KEY (site_id, page_url, bucket_ts)
);

-- SDK config per site (read by API GET /config; seeded below).
CREATE TABLE IF NOT EXISTS site_config (
  site_id       TEXT PRIMARY KEY,
  sampling_rate DOUBLE PRECISION NOT NULL DEFAULT 1.0,
  experiments   JSONB NOT NULL DEFAULT '[]'
);

-- Seed the two demo sites so GET /config + the dashboard work right after `make up`.
INSERT INTO site_config (site_id, sampling_rate, experiments) VALUES
  ('acme',   1.0, '[{"id":"exp_hero","name":"hero-cta-color","variant":"B"}]'::jsonb),
  ('globex', 0.5, '[{"id":"exp_checkout","name":"one-page-checkout","variant":"A"},
                    {"id":"exp_pricing","name":"annual-default","variant":"B"}]'::jsonb)
ON CONFLICT (site_id) DO NOTHING;
