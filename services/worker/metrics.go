package main

import (
	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promauto"
)

// Metrics bundles the Prometheus collectors exposed on /metrics.
type Metrics struct {
	EventsConsumed   prometheus.Counter
	DBWriteErrors    prometheus.Counter
	ProcessLatency   prometheus.Histogram
	ConsumerGroupLag *prometheus.GaugeVec
	registry         *prometheus.Registry
}

func newMetrics() *Metrics {
	reg := prometheus.NewRegistry()
	factory := promauto.With(reg)

	// Default process/go collectors for baseline observability.
	reg.MustRegister(prometheus.NewGoCollector())
	reg.MustRegister(prometheus.NewProcessCollector(prometheus.ProcessCollectorOpts{}))

	return &Metrics{
		registry: reg,
		EventsConsumed: factory.NewCounter(prometheus.CounterOpts{
			Name: "events_consumed_total",
			Help: "Total number of events successfully consumed and persisted.",
		}),
		DBWriteErrors: factory.NewCounter(prometheus.CounterOpts{
			Name: "db_write_errors_total",
			Help: "Total number of database write transaction failures.",
		}),
		ProcessLatency: factory.NewHistogram(prometheus.HistogramOpts{
			Name:    "event_processing_latency_seconds",
			Help:    "End-to-end latency of processing a single event (DB transaction).",
			Buckets: prometheus.DefBuckets,
		}),
		ConsumerGroupLag: factory.NewGaugeVec(prometheus.GaugeOpts{
			Name: "consumer_group_lag",
			Help: "Consumer group lag (uncommitted records) per topic partition.",
		}, []string{"topic", "partition"}),
	}
}
