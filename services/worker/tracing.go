package main

import (
	"context"
	"log/slog"
	"strings"
	"time"

	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/exporters/otlp/otlptrace/otlptracegrpc"
	"go.opentelemetry.io/otel/propagation"
	"go.opentelemetry.io/otel/sdk/resource"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	semconv "go.opentelemetry.io/otel/semconv/v1.26.0"
	"go.opentelemetry.io/otel/trace"
)

// tracerName is the instrumentation scope name for spans this service creates.
const tracerName = "github.com/coframe/worker"

// initTracing wires up an OpenTelemetry TracerProvider that exports spans over
// OTLP/gRPC and continues traces started upstream (the API) via the W3C
// TraceContext propagator.
//
// It is intentionally fail-open: tracing is purely additive. If disabled, or if
// the collector is unreachable, the worker still consumes and writes events. The
// BatchSpanProcessor + exporter retry/drop in the background and never block the
// consume loop.
//
// It always sets the global W3C TraceContext propagator (even when tracing is
// disabled) so header extraction is a cheap, harmless no-op in that case, and
// always returns a non-nil shutdown func so callers can defer it unconditionally.
func initTracing(ctx context.Context, cfg Config, log *slog.Logger) (shutdown func(context.Context) error, err error) {
	// W3C TraceContext is what the API injects ("traceparent" header). Setting it
	// globally lets otel.GetTextMapPropagator().Extract continue that trace.
	otel.SetTextMapPropagator(propagation.TraceContext{})

	if !cfg.TracesEnabled {
		log.Info("tracing disabled (OTEL_TRACES_ENABLED=false)")
		return func(context.Context) error { return nil }, nil
	}

	endpoint := strings.TrimPrefix(strings.TrimPrefix(cfg.OTLPEndpoint, "http://"), "https://")

	exporter, err := otlptracegrpc.New(ctx,
		otlptracegrpc.WithEndpoint(endpoint),
		otlptracegrpc.WithInsecure(),
	)
	if err != nil {
		return nil, err
	}

	res, err := resource.New(ctx,
		resource.WithAttributes(
			semconv.ServiceName(cfg.OTELServiceName),
		),
	)
	if err != nil {
		// Fall back to a minimal resource rather than failing startup.
		res = resource.NewSchemaless(semconv.ServiceName(cfg.OTELServiceName))
	}

	tp := sdktrace.NewTracerProvider(
		// Batched, asynchronous export — never blocks the caller.
		sdktrace.WithBatcher(exporter),
		sdktrace.WithResource(res),
	)
	otel.SetTracerProvider(tp)

	log.Info("tracing enabled",
		"endpoint", endpoint,
		"service_name", cfg.OTELServiceName,
	)

	return func(ctx context.Context) error {
		// Bound shutdown so a dead collector can't stall graceful shutdown.
		ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
		defer cancel()
		return tp.Shutdown(ctx)
	}, nil
}

// tracer returns the package tracer from the (possibly no-op) global provider.
func tracer() trace.Tracer {
	return otel.Tracer(tracerName)
}
