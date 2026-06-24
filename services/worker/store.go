package main

import (
	"context"
	"fmt"
	"log/slog"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

// Store wraps the Postgres connection pool and the write logic for a single
// event. The worker is the sole writer for events / page_aggregates / lcp_trend.
type Store struct {
	pool *pgxpool.Pool
	log  *slog.Logger
}

// connectStore dials Postgres, retrying until it succeeds (the platform may
// still be applying migrations / starting PG when the worker boots). It does
// NOT create tables — it assumes the contract schema exists.
func connectStore(ctx context.Context, dsn string, log *slog.Logger) (*Store, error) {
	cfg, err := pgxpool.ParseConfig(dsn)
	if err != nil {
		return nil, fmt.Errorf("parse DATABASE_URL: %w", err)
	}

	backoff := time.Second
	const maxBackoff = 15 * time.Second
	for {
		pool, perr := pgxpool.NewWithConfig(ctx, cfg)
		if perr == nil {
			if pingErr := pool.Ping(ctx); pingErr == nil {
				log.Info("connected to postgres")
				return &Store{pool: pool, log: log}, nil
			} else {
				pool.Close()
				perr = pingErr
			}
		}

		select {
		case <-ctx.Done():
			return nil, ctx.Err()
		default:
		}

		log.Warn("postgres not ready, retrying", "error", perr, "retry_in", backoff.String())
		select {
		case <-ctx.Done():
			return nil, ctx.Err()
		case <-time.After(backoff):
		}
		if backoff < maxBackoff {
			backoff *= 2
			if backoff > maxBackoff {
				backoff = maxBackoff
			}
		}
	}
}

func (s *Store) Close() {
	if s.pool != nil {
		s.pool.Close()
	}
}

// Ping reports DB connectivity for liveness checks.
func (s *Store) Ping(ctx context.Context) error {
	return s.pool.Ping(ctx)
}

// Event is the decoded Kafka message value (see contract).
type Event struct {
	SiteID    string `json:"site_id"`
	PageURL   string `json:"page_url"`
	LCPMs     int    `json:"lcp_ms"`
	Timestamp int64  `json:"timestamp"` // epoch SECONDS
	SessionID string `json:"session_id"`
}

// WriteEvent persists one event in a single transaction:
//  1. INSERT raw row into events.
//  2. Recompute + upsert page_aggregates for (site_id, page_url).
//  3. Recompute + upsert the minute bucket in lcp_trend.
//
// All three statements run in one transaction so the row inserted in step 1 is
// visible to the percentile recomputation in steps 2 & 3. The upserts use
// ON CONFLICT DO UPDATE so at-least-once redelivery stays idempotent-friendly
// (a duplicate insert simply re-derives the same aggregates from the table).
func (s *Store) WriteEvent(ctx context.Context, ev Event) error {
	ts := time.Unix(ev.Timestamp, 0).UTC()

	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return fmt.Errorf("begin tx: %w", err)
	}
	defer tx.Rollback(ctx) //nolint:errcheck // no-op after commit

	// 1. Raw insert.
	if _, err := tx.Exec(ctx,
		`INSERT INTO events (site_id, page_url, lcp_ms, ts, session_id)
		 VALUES ($1, $2, $3, $4, $5)`,
		ev.SiteID, ev.PageURL, ev.LCPMs, ts, ev.SessionID,
	); err != nil {
		return fmt.Errorf("insert event: %w", err)
	}

	// 2. Recompute all-time aggregate for this (site_id, page_url) and upsert.
	if _, err := tx.Exec(ctx,
		`INSERT INTO page_aggregates (site_id, page_url, event_count, p75_lcp_ms, last_seen, updated_at)
		 SELECT $1, $2,
		        count(*),
		        percentile_cont(0.75) WITHIN GROUP (ORDER BY lcp_ms),
		        max(ts),
		        now()
		 FROM events
		 WHERE site_id = $1 AND page_url = $2
		 ON CONFLICT (site_id, page_url) DO UPDATE SET
		   event_count = EXCLUDED.event_count,
		   p75_lcp_ms  = EXCLUDED.p75_lcp_ms,
		   last_seen   = EXCLUDED.last_seen,
		   updated_at  = EXCLUDED.updated_at`,
		ev.SiteID, ev.PageURL,
	); err != nil {
		return fmt.Errorf("upsert page_aggregates: %w", err)
	}

	// 3. Recompute the affected minute bucket and upsert.
	bucket := ts.Truncate(time.Minute)
	if _, err := tx.Exec(ctx,
		`INSERT INTO lcp_trend (site_id, page_url, bucket_ts, p75_lcp_ms, event_count)
		 SELECT $1, $2, $3,
		        percentile_cont(0.75) WITHIN GROUP (ORDER BY lcp_ms),
		        count(*)
		 FROM events
		 WHERE site_id = $1 AND page_url = $2
		   AND date_trunc('minute', ts) = $3
		 ON CONFLICT (site_id, page_url, bucket_ts) DO UPDATE SET
		   p75_lcp_ms  = EXCLUDED.p75_lcp_ms,
		   event_count = EXCLUDED.event_count`,
		ev.SiteID, ev.PageURL, bucket,
	); err != nil {
		return fmt.Errorf("upsert lcp_trend: %w", err)
	}

	if err := tx.Commit(ctx); err != nil {
		return fmt.Errorf("commit tx: %w", err)
	}
	return nil
}
