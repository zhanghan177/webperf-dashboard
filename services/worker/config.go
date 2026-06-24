package main

import (
	"log/slog"
	"os"
	"strings"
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
}

const (
	defaultPort  = "9100"
	defaultTopic = "events"
	defaultGroup = "aggregators"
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
	}
	return cfg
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
