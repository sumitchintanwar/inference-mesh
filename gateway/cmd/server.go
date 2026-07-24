package main

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"runtime"
	"strings"
	"syscall"
	"time"

	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/exporters/otlp/otlptrace/otlptracegrpc"
	"go.opentelemetry.io/otel/propagation"
	"go.opentelemetry.io/otel/sdk/resource"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
	semconv "go.opentelemetry.io/otel/semconv/v1.17.0"

	"github.com/username/inferencemesh/gateway/internal/config"
	"github.com/username/inferencemesh/gateway/internal/metrics"
	"github.com/username/inferencemesh/gateway/internal/router"
	"github.com/username/inferencemesh/gateway/internal/worker"
)

func initLogger(logLevel string) {
	var level slog.Level
	switch strings.ToUpper(logLevel) {
	case "DEBUG":
		level = slog.LevelDebug
	case "INFO":
		level = slog.LevelInfo
	case "WARN":
		level = slog.LevelWarn
	case "ERROR":
		level = slog.LevelError
	default:
		level = slog.LevelInfo
	}

	opts := &slog.HandlerOptions{
		Level: level,
	}
	
	logger := slog.New(slog.NewJSONHandler(os.Stdout, opts))
	slog.SetDefault(logger)
}

func initTracer(ctx context.Context) (*sdktrace.TracerProvider, error) {
	exporter, err := otlptracegrpc.New(ctx)
	if err != nil {
		return nil, err
	}

	tp := sdktrace.NewTracerProvider(
		sdktrace.WithBatcher(exporter),
		sdktrace.WithResource(resource.NewWithAttributes(
			semconv.SchemaURL,
			semconv.ServiceName("inferencemesh-gateway"),
		)),
	)
	
	otel.SetTracerProvider(tp)
	otel.SetTextMapPropagator(propagation.NewCompositeTextMapPropagator(propagation.TraceContext{}, propagation.Baggage{}))
	return tp, nil
}

func main() {
	startTime := time.Now()
	cfg := config.Load()
	initLogger(cfg.LogLevel)

	slog.Info("Initializing gateway", "port", cfg.Port, "worker_service", cfg.WorkerService)

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	tp, err := initTracer(ctx)
	if err == nil {
		defer func() { _ = tp.Shutdown(ctx) }()
	} else {
		slog.Warn("OTel initialization failed (traces will be disabled)", "error", err)
	}

	// Initialize OTel metrics instruments using the global meter
	meter := otel.Meter("inferencemesh-gateway")
	metrics.InitMetrics(meter)

	workerClient, err := worker.NewClient(cfg)
	if err != nil {
		slog.Error("Failed to initialize worker client", "error", err)
		os.Exit(1)
	}
	defer workerClient.Close()

	startupDuration := time.Since(startTime)
	slog.Info("Gateway startup complete", "startup_duration_ms", startupDuration.Milliseconds())
	
	go func() {
		for {
			time.Sleep(10 * time.Second)
			metrics.Global.LogStats()
		}
	}()

	r := router.New(cfg, workerClient)

	srv := &http.Server{
		Addr:    ":" + cfg.Port,
		Handler: r,
	}

	stop := make(chan os.Signal, 1)
	signal.Notify(stop, os.Interrupt, syscall.SIGTERM)

	go func() {
		slog.Info("Starting Production Go API Gateway", "port", cfg.Port)
		if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			slog.Error("Server failed", "error", err)
			os.Exit(1)
		}
	}()

	sig := <-stop
	slog.Info("Received signal, initiating graceful shutdown...", "signal", sig.String())

	shutdownStart := time.Now()
	shutdownCtx, shutdownCancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer shutdownCancel()

	if err := srv.Shutdown(shutdownCtx); err != nil {
		slog.Error("HTTP server Shutdown error", "error", err)
	}

	shutdownDuration := time.Since(shutdownStart)
	metrics.RecordShutdownDuration(shutdownDuration)

	var mem runtime.MemStats
	runtime.ReadMemStats(&mem)
	slog.Info("Graceful shutdown complete. Exiting.",
		"shutdown_duration_ms", shutdownDuration.Milliseconds(),
		"heap_alloc_mb", float64(mem.Alloc)/1024/1024,
		"goroutines_at_exit", runtime.NumGoroutine(),
	)
}
