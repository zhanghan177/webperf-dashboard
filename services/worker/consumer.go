package main

import (
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"strconv"
	"sync/atomic"
	"time"

	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"
)

// Consumer reads from the events topic as part of the `aggregators` group,
// writes each record to Postgres, and commits offsets only after a successful
// DB write (at-least-once delivery).
type Consumer struct {
	client  *kgo.Client
	admin   *kadm.Client
	store   *Store
	metrics *Metrics
	cfg     Config
	log     *slog.Logger

	// connected tracks broker reachability for the health endpoint.
	connected atomic.Bool
}

func newConsumer(cfg Config, store *Store, metrics *Metrics, log *slog.Logger) (*Consumer, error) {
	opts := []kgo.Opt{
		kgo.SeedBrokers(cfg.KafkaBrokers...),
		kgo.ConsumerGroup(cfg.Group),
		kgo.ConsumeTopics(cfg.Topic),
		// Manual commits: we commit only after the DB write succeeds.
		kgo.DisableAutoCommit(),
		kgo.ConsumeResetOffset(kgo.NewOffset().AtStart()),
	}
	client, err := kgo.NewClient(opts...)
	if err != nil {
		return nil, err
	}

	return &Consumer{
		client:  client,
		admin:   kadm.NewClient(client),
		store:   store,
		metrics: metrics,
		cfg:     cfg,
		log:     log,
	}, nil
}

func (c *Consumer) Close() {
	if c.client != nil {
		c.client.Close()
	}
}

// Connected reports the last-observed Kafka reachability for liveness.
func (c *Consumer) Connected() bool { return c.connected.Load() }

// Run is the main poll loop. It blocks until ctx is cancelled.
func (c *Consumer) Run(ctx context.Context) {
	go c.lagLoop(ctx)

	for {
		if ctx.Err() != nil {
			return
		}

		fetches := c.client.PollFetches(ctx)
		if errs := fetches.Errors(); len(errs) > 0 {
			// Context cancellation surfaces here on shutdown; treat as clean.
			if ctx.Err() != nil {
				return
			}
			c.connected.Store(false)
			for _, e := range errs {
				if errors.Is(e.Err, context.Canceled) {
					continue
				}
				c.log.Warn("fetch error", "topic", e.Topic, "partition", e.Partition, "error", e.Err)
			}
			continue
		}
		c.connected.Store(true)

		var processed bool
		fetches.EachRecord(func(r *kgo.Record) {
			if ctx.Err() != nil {
				return
			}
			if c.processRecord(ctx, r) {
				processed = true
			}
		})

		// Commit only what we have successfully written.
		if processed {
			if err := c.client.CommitUncommittedOffsets(ctx); err != nil {
				if ctx.Err() == nil {
					c.log.Error("offset commit failed", "error", err)
				}
			}
		}
	}
}

// processRecord decodes, persists, and records metrics for one record.
// Returns true if it should count toward the committable offset (i.e. either
// written successfully or a permanent decode error we choose to skip).
func (c *Consumer) processRecord(ctx context.Context, r *kgo.Record) bool {
	var ev Event
	if err := json.Unmarshal(r.Value, &ev); err != nil {
		// Poison message: log and skip so the group is not stuck forever.
		c.log.Error("skipping undecodable record",
			"error", err, "partition", r.Partition, "offset", r.Offset)
		return true
	}

	start := time.Now()
	if err := c.writeWithRetry(ctx, ev); err != nil {
		c.metrics.DBWriteErrors.Inc()
		c.log.Error("db write failed; will not commit offset",
			"error", err, "site_id", ev.SiteID, "page_url", ev.PageURL,
			"partition", r.Partition, "offset", r.Offset)
		return false
	}
	c.metrics.ProcessLatency.Observe(time.Since(start).Seconds())
	c.metrics.EventsConsumed.Inc()
	c.log.Debug("event persisted",
		"site_id", ev.SiteID, "page_url", ev.PageURL, "lcp_ms", ev.LCPMs)
	return true
}

// writeWithRetry retries transient DB failures a few times before giving up
// (in which case the offset is not committed and the record is redelivered).
func (c *Consumer) writeWithRetry(ctx context.Context, ev Event) error {
	const attempts = 3
	var err error
	for i := 0; i < attempts; i++ {
		if err = c.store.WriteEvent(ctx, ev); err == nil {
			return nil
		}
		if ctx.Err() != nil {
			return err
		}
		select {
		case <-ctx.Done():
			return err
		case <-time.After(time.Duration(i+1) * 200 * time.Millisecond):
		}
	}
	return err
}

// lagLoop periodically samples consumer-group lag and publishes it as a gauge.
func (c *Consumer) lagLoop(ctx context.Context) {
	ticker := time.NewTicker(15 * time.Second)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			c.sampleLag(ctx)
		}
	}
}

func (c *Consumer) sampleLag(ctx context.Context) {
	cctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()

	lags, err := c.admin.Lag(cctx, c.cfg.Group)
	if err != nil {
		c.log.Debug("lag query failed", "error", err)
		return
	}
	for _, gl := range lags {
		if gl.Lag == nil {
			continue
		}
		gl.Lag.Each(func(l kadm.GroupMemberLag) {
			c.metrics.ConsumerGroupLag.WithLabelValues(
				l.Topic, strconv.Itoa(int(l.Partition)),
			).Set(float64(l.Lag))
		})
	}
}
