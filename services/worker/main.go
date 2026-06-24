package main

import (
	"context"
	"log/slog"
	"os"
	"os/signal"
	"sync"
	"syscall"
	"time"
)

func main() {
	cfg := loadConfig()

	logger := slog.New(slog.NewJSONHandler(os.Stdout, &slog.HandlerOptions{
		Level: cfg.LogLevel,
	}))
	slog.SetDefault(logger)

	logger.Info("starting worker",
		"topic", cfg.Topic,
		"group", cfg.Group,
		"brokers", cfg.KafkaBrokers,
		"port", cfg.Port,
	)

	// Root context cancelled on SIGINT/SIGTERM for graceful shutdown.
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	metrics := newMetrics()

	// Tracing is additive: a failure here must not prevent the worker from
	// consuming. Set up the TracerProvider best-effort and log on error.
	tracingShutdown, err := initTracing(ctx, cfg, logger)
	if err != nil {
		logger.Warn("tracing init failed; continuing without tracing", "error", err)
		tracingShutdown = func(context.Context) error { return nil }
	}

	// Connect to Postgres, retrying until the platform has applied migrations.
	store, err := connectStore(ctx, cfg.DatabaseURL, logger)
	if err != nil {
		logger.Error("could not connect to postgres", "error", err)
		os.Exit(1)
	}
	defer store.Close()

	consumer, err := newConsumer(cfg, store, metrics, logger)
	if err != nil {
		logger.Error("could not create kafka consumer", "error", err)
		os.Exit(1)
	}
	defer consumer.Close()

	server := newServer(cfg, store, consumer, metrics, logger)

	var wg sync.WaitGroup

	// HTTP server.
	wg.Add(1)
	go func() {
		defer wg.Done()
		if err := server.Start(); err != nil {
			logger.Error("http server error", "error", err)
			stop()
		}
	}()

	// Kafka consume loop.
	wg.Add(1)
	go func() {
		defer wg.Done()
		consumer.Run(ctx)
		logger.Info("consumer loop stopped")
	}()

	<-ctx.Done()
	logger.Info("shutdown signal received, draining")

	shutdownCtx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	if err := server.Shutdown(shutdownCtx); err != nil {
		logger.Error("http shutdown error", "error", err)
	}

	wg.Wait()

	// Flush any buffered spans on the way out (bounded inside initTracing).
	if err := tracingShutdown(context.Background()); err != nil {
		logger.Warn("tracing shutdown error", "error", err)
	}

	logger.Info("worker stopped cleanly")
}
