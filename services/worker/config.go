package main

import (
	"log/slog"
	"os"
	"strings"
	"time"
)

// Config holds all runtime configuration, sourced strictly from environment
// variables per the platform contract.
type Config struct {
	KafkaBrokers []string
	DatabaseURL  string
	Port         string
	LogLevel     slog.Level
	Topic        string
	Group        string

	// Consumer-group failover tuning. Short session timeout + frequent heartbeats
	// so the coordinator detects a dead worker and reassigns its partitions to
	// survivors within seconds (not the ~45s Kafka default). Must stay within the
	// broker's group.min/max.session.timeout.ms bounds.
	SessionTimeout    time.Duration
	HeartbeatInterval time.Duration
	RebalanceTimeout  time.Duration

	// Tracing (OpenTelemetry) — additive observability only. Disabling it via
	// OTEL_TRACES_ENABLED=false (or an unreachable collector) never affects
	// consume / DB-write / offset-commit behavior.
	TracesEnabled   bool
	OTLPEndpoint    string
	OTELServiceName string
}

const (
	defaultPort         = "9100"
	defaultTopic        = "events"
	defaultGroup        = "aggregators"
	defaultOTLPEndpoint = "otel-collector:4317"
	defaultServiceName  = "worker"
)

// loadConfig reads configuration from the environment, applying sane defaults.
func loadConfig() Config {
	cfg := Config{
		KafkaBrokers: splitBrokers(getenv("KAFKA_BROKERS", "localhost:9092")),
		DatabaseURL:  getenv("DATABASE_URL", "postgres://app:app@localhost:5432/app"),
		Port:         getenv("PORT", defaultPort),
		LogLevel:     parseLevel(getenv("LOG_LEVEL", "info")),
		Topic:        defaultTopic,
		Group:        defaultGroup,

		SessionTimeout:    parseDuration(getenv("KAFKA_SESSION_TIMEOUT", "10s"), 10*time.Second),
		HeartbeatInterval: parseDuration(getenv("KAFKA_HEARTBEAT_INTERVAL", "3s"), 3*time.Second),
		RebalanceTimeout:  parseDuration(getenv("KAFKA_REBALANCE_TIMEOUT", "20s"), 20*time.Second),

		TracesEnabled:   parseBool(getenv("OTEL_TRACES_ENABLED", "true")),
		OTLPEndpoint:    getenv("OTEL_EXPORTER_OTLP_ENDPOINT", defaultOTLPEndpoint),
		OTELServiceName: getenv("OTEL_SERVICE_NAME", defaultServiceName),
	}
	return cfg
}

func parseDuration(s string, fallback time.Duration) time.Duration {
	if d, err := time.ParseDuration(strings.TrimSpace(s)); err == nil && d > 0 {
		return d
	}
	return fallback
}

func parseBool(s string) bool {
	switch strings.ToLower(strings.TrimSpace(s)) {
	case "0", "false", "no", "off":
		return false
	default:
		return true
	}
}

func getenv(key, fallback string) string {
	if v, ok := os.LookupEnv(key); ok && v != "" {
		return v
	}
	return fallback
}

func splitBrokers(raw string) []string {
	parts := strings.Split(raw, ",")
	out := make([]string, 0, len(parts))
	for _, p := range parts {
		if p = strings.TrimSpace(p); p != "" {
			out = append(out, p)
		}
	}
	return out
}

func parseLevel(s string) slog.Level {
	switch strings.ToLower(strings.TrimSpace(s)) {
	case "debug":
		return slog.LevelDebug
	case "warn", "warning":
		return slog.LevelWarn
	case "error":
		return slog.LevelError
	default:
		return slog.LevelInfo
	}
}
