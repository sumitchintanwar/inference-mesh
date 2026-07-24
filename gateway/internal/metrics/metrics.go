package metrics

import (
	"context"
	"log/slog"
	"runtime"
	"sync/atomic"
	"time"

	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/metric"
)

// ============================================================================
// METRICS REFERENCE — Every metric collected by the Go gateway
// ============================================================================
//
// COUNTERS (monotonically increasing):
//   gateway.requests.total            — Total inbound HTTP requests processed
//   gateway.retries.total             — Total gRPC retry attempts (transparent retries by gRPC client)
//   gateway.failures.total            — Total failed requests (gRPC errors, validation errors, etc.)
//   gateway.worker_failures.total     — Total gRPC call failures (worker unreachable / returned error)
//   gateway.rate_limit.rejections.total — Requests rejected by the token-bucket rate limiter (HTTP 429)
//
// HISTOGRAMS (latency distributions in milliseconds):
//   gateway.request.duration_ms              — End-to-end request duration (arrive → respond)
//   gateway.queue.wait.duration_ms           — Time request waited before entering handler (middleware chain time)
//   gateway.gateway.processing.duration_ms   — Time spent inside the handler itself (after middleware)
//   gateway.auth.duration_ms                 — Time spent validating the Bearer token
//   gateway.rate_limit.duration_ms           — Time spent checking the rate limiter bucket
//   gateway.worker.selection.duration_ms     — Time the least-loaded balancer took to pick a SubConn
//   gateway.grpc.network.duration_ms         — Raw gRPC round-trip time (send request → receive response)
//   gateway.inference.execution.duration_ms  — Worker-side inference time as reported in gRPC Response.latency
//   gateway.health.duration_ms               — Time to respond to /health
//   gateway.shutdown.duration_ms             — Time from SIGTERM to server.Stop() completion
//   gateway.retry.duration_ms                — Cumulative time spent in retry backoffs
//   gateway.streaming.first_token.duration_ms — Time from stream start to first token received
//   gateway.streaming.total.duration_ms       — Total wall-clock time of a streaming RPC
//
// GAUGES (point-in-time values):
//   gateway.inflight.requests        — Number of requests currently being processed
//   gateway.memory.alloc_bytes       — Go runtime heap allocation (runtime.MemStats.Alloc)
//   gateway.memory.sys_bytes         — Go runtime memory obtained from OS (runtime.MemStats.Sys)
//   gateway.memory.num_gc            — Number of completed GC cycles (runtime.MemStats.NumGC)
//   gateway.goroutines.count         — Number of live goroutines (runtime.NumGoroutine)
//
// ============================================================================

// Metrics maintains fast, thread-safe counters for production observability.
// Legacy atomic counters are kept for backward compatibility with LogStats().
type Metrics struct {
	TotalRequests  uint64
	TotalRetries   uint64
	TotalFailures  uint64
	WorkerFailures uint64
	TotalLatencyMs uint64
	LatencyCount   uint64
}

// Global metrics instance
var Global = &Metrics{}

// otel instruments — initialized once via InitMetrics()
var (
	// Counters
 CounterRequests            metric.Int64Counter
	counterRetries            metric.Int64Counter
	counterFailures           metric.Int64Counter
	counterWorkerFailures     metric.Int64Counter
	counterRateLimitRejections metric.Int64Counter

	// Histograms (latency)
	histRequestDuration       metric.Float64Histogram
	histQueueWaitDuration     metric.Float64Histogram
	histGatewayProcessing     metric.Float64Histogram
	histAuthDuration          metric.Float64Histogram
	histRateLimitDuration     metric.Float64Histogram
	histWorkerSelection       metric.Float64Histogram
	histGRPCNetworkDuration   metric.Float64Histogram
	histInferenceExecution    metric.Float64Histogram
	histHealthDuration        metric.Float64Histogram
	histShutdownDuration      metric.Float64Histogram
	histRetryDuration         metric.Float64Histogram
	histStreamingFirstToken   metric.Float64Histogram
	histStreamingTotal        metric.Float64Histogram

	// Gauges (async)
	gaugeInflightRequests metric.Int64ObservableGauge
	gaugeAllocBytes       metric.Int64ObservableGauge
	gaugeSysBytes         metric.Int64ObservableGauge
	gaugeNumGC            metric.Int64ObservableGauge
	gaugeGoroutines        metric.Int64ObservableGauge

	// in-flight counter (sync, for the gauge callback)
 inflightCount atomic.Int64
)

// InitMetrics creates all OTel instruments. Call once at startup after the
// TracerProvider / MeterProvider is configured.
func InitMetrics(meter metric.Meter) {
	// ── Counters ────────────────────────────────────────────────────────
	CounterRequests, _ = meter.Int64Counter("gateway.requests.total",
		metric.WithDescription("Total inbound HTTP requests processed"))

	counterRetries, _ = meter.Int64Counter("gateway.retries.total",
		metric.WithDescription("Total gRPC retry attempts"))

	counterFailures, _ = meter.Int64Counter("gateway.failures.total",
		metric.WithDescription("Total failed requests"))

	counterWorkerFailures, _ = meter.Int64Counter("gateway.worker_failures.total",
		metric.WithDescription("Total gRPC call failures to workers"))

	counterRateLimitRejections, _ = meter.Int64Counter("gateway.rate_limit.rejections.total",
		metric.WithDescription("Requests rejected by rate limiter"))

	// ── Histograms ──────────────────────────────────────────────────────
	histRequestDuration, _ = meter.Float64Histogram("gateway.request.duration_ms",
		metric.WithDescription("End-to-end request duration in milliseconds"),
		metric.WithUnit("ms"))

	histQueueWaitDuration, _ = meter.Float64Histogram("gateway.queue.wait.duration_ms",
		metric.WithDescription("Time request waited in middleware chain before handler in milliseconds"),
		metric.WithUnit("ms"))

	histGatewayProcessing, _ = meter.Float64Histogram("gateway.gateway.processing.duration_ms",
		metric.WithDescription("Time spent inside handler logic in milliseconds"),
		metric.WithUnit("ms"))

	histAuthDuration, _ = meter.Float64Histogram("gateway.auth.duration_ms",
		metric.WithDescription("Time spent validating Bearer token in milliseconds"),
		metric.WithUnit("ms"))

	histRateLimitDuration, _ = meter.Float64Histogram("gateway.rate_limit.duration_ms",
		metric.WithDescription("Time spent checking rate limiter bucket in milliseconds"),
		metric.WithUnit("ms"))

	histWorkerSelection, _ = meter.Float64Histogram("gateway.worker.selection.duration_ms",
		metric.WithDescription("Time the least-loaded balancer took to pick a SubConn in milliseconds"),
		metric.WithUnit("ms"))

	histGRPCNetworkDuration, _ = meter.Float64Histogram("gateway.grpc.network.duration_ms",
		metric.WithDescription("Raw gRPC round-trip time in milliseconds"),
		metric.WithUnit("ms"))

	histInferenceExecution, _ = meter.Float64Histogram("gateway.inference.execution.duration_ms",
		metric.WithDescription("Worker-reported inference execution time in milliseconds"),
		metric.WithUnit("ms"))

	histHealthDuration, _ = meter.Float64Histogram("gateway.health.duration_ms",
		metric.WithDescription("Time to respond to /health endpoint in milliseconds"),
		metric.WithUnit("ms"))

	histShutdownDuration, _ = meter.Float64Histogram("gateway.shutdown.duration_ms",
		metric.WithDescription("Time from SIGTERM to server.Stop() completion in milliseconds"),
		metric.WithUnit("ms"))

	histRetryDuration, _ = meter.Float64Histogram("gateway.retry.duration_ms",
		metric.WithDescription("Cumulative time spent in retry backoffs in milliseconds"),
		metric.WithUnit("ms"))

	histStreamingFirstToken, _ = meter.Float64Histogram("gateway.streaming.first_token.duration_ms",
		metric.WithDescription("Time from stream RPC start to first token received in milliseconds"),
		metric.WithUnit("ms"))

	histStreamingTotal, _ = meter.Float64Histogram("gateway.streaming.total.duration_ms",
		metric.WithDescription("Total wall-clock time of a streaming RPC in milliseconds"),
		metric.WithUnit("ms"))

	// ── Async Gauges (polled from runtime) ──────────────────────────────
	gaugeInflightRequests, _ = meter.Int64ObservableGauge("gateway.inflight.requests",
		metric.WithDescription("Number of requests currently being processed"),
		metric.WithInt64Callback(func(_ context.Context, o metric.Int64Observer) error {
			o.Observe(inflightCount.Load())
			return nil
		}))

	gaugeAllocBytes, _ = meter.Int64ObservableGauge("gateway.memory.alloc_bytes",
		metric.WithDescription("Go runtime heap allocation in bytes"),
		metric.WithInt64Callback(func(_ context.Context, o metric.Int64Observer) error {
			var m runtime.MemStats
			runtime.ReadMemStats(&m)
			o.Observe(int64(m.Alloc))
			return nil
		}))

	gaugeSysBytes, _ = meter.Int64ObservableGauge("gateway.memory.sys_bytes",
		metric.WithDescription("Go runtime memory obtained from OS in bytes"),
		metric.WithInt64Callback(func(_ context.Context, o metric.Int64Observer) error {
			var m runtime.MemStats
			runtime.ReadMemStats(&m)
			o.Observe(int64(m.Sys))
			return nil
		}))

	gaugeNumGC, _ = meter.Int64ObservableGauge("gateway.memory.num_gc",
		metric.WithDescription("Number of completed GC cycles"),
		metric.WithInt64Callback(func(_ context.Context, o metric.Int64Observer) error {
			var m runtime.MemStats
			runtime.ReadMemStats(&m)
			o.Observe(int64(m.NumGC))
			return nil
		}))

	gaugeGoroutines, _ = meter.Int64ObservableGauge("gateway.goroutines.count",
		metric.WithDescription("Number of live goroutines"),
		metric.WithInt64Callback(func(_ context.Context, o metric.Int64Observer) error {
			o.Observe(int64(runtime.NumGoroutine()))
			return nil
		}))
}

// ── In-flight helpers ────────────────────────────────────────────────────

// InflightInc atomically increments the in-flight request gauge.
func InflightInc() { inflightCount.Add(1) }

// InflightDec atomically decrements the in-flight request gauge.
func InflightDec() { inflightCount.Add(-1) }

// ── Legacy atomic counter helpers (kept for LogStats backward compat) ─────

func (m *Metrics) RecordRequest() {
	atomic.AddUint64(&m.TotalRequests, 1)
}

func (m *Metrics) RecordRetry() {
	atomic.AddUint64(&m.TotalRetries, 1)
}

func (m *Metrics) RecordFailure() {
	atomic.AddUint64(&m.TotalFailures, 1)
}

func (m *Metrics) RecordWorkerFailure() {
	atomic.AddUint64(&m.WorkerFailures, 1)
}

func (m *Metrics) RecordLatency(d time.Duration) {
	atomic.AddUint64(&m.TotalLatencyMs, uint64(d.Milliseconds()))
	atomic.AddUint64(&m.LatencyCount, 1)
}

// ── OTel recording helpers (thin wrappers for callers) ───────────────────
// All helpers are nil-safe: if InitMetrics() was never called, they are no-ops.

func msFromDuration(d time.Duration) float64 {
	return float64(d.Microseconds()) / 1000.0
}

// RecordRequestDuration records the end-to-end request latency.
func RecordRequestDuration(duration time.Duration, path, method string) {
	if histRequestDuration != nil {
		histRequestDuration.Record(context.Background(), msFromDuration(duration),
			metric.WithAttributes(attribute.String("path", path), attribute.String("method", method)))
	}
}

// RecordQueueWaitDuration records time spent in middleware chain before handler.
func RecordQueueWaitDuration(duration time.Duration, path string) {
	if histQueueWaitDuration != nil {
		histQueueWaitDuration.Record(context.Background(), msFromDuration(duration),
			metric.WithAttributes(attribute.String("path", path)))
	}
}

// RecordGatewayProcessingDuration records time spent inside the handler.
func RecordGatewayProcessingDuration(duration time.Duration, path string) {
	if histGatewayProcessing != nil {
		histGatewayProcessing.Record(context.Background(), msFromDuration(duration),
			metric.WithAttributes(attribute.String("path", path)))
	}
}

// RecordAuthDuration records time spent in authentication middleware.
func RecordAuthDuration(duration time.Duration, success bool) {
	if histAuthDuration != nil {
		histAuthDuration.Record(context.Background(), msFromDuration(duration),
			metric.WithAttributes(attribute.Bool("success", success)))
	}
}

// RecordRateLimitDuration records time spent checking the rate limiter.
func RecordRateLimitDuration(duration time.Duration) {
	if histRateLimitDuration != nil {
		histRateLimitDuration.Record(context.Background(), msFromDuration(duration))
	}
}

// RecordRateLimitRejection increments the rate-limit rejection counter.
func RecordRateLimitRejection() {
	if counterRateLimitRejections != nil {
		counterRateLimitRejections.Add(context.Background(), 1)
	}
}

// RecordWorkerSelectionDuration records time the balancer took to pick a SubConn.
func RecordWorkerSelectionDuration(duration time.Duration) {
	if histWorkerSelection != nil {
		histWorkerSelection.Record(context.Background(), msFromDuration(duration))
	}
}

// RecordGRPCNetworkDuration records raw gRPC round-trip time.
func RecordGRPCNetworkDuration(duration time.Duration, model, method string) {
	if histGRPCNetworkDuration != nil {
		histGRPCNetworkDuration.Record(context.Background(), msFromDuration(duration),
			metric.WithAttributes(attribute.String("model", model), attribute.String("grpc_method", method)))
	}
}

// RecordInferenceExecution records worker-reported inference time.
func RecordInferenceExecution(duration time.Duration, model string) {
	if histInferenceExecution != nil {
		histInferenceExecution.Record(context.Background(), msFromDuration(duration),
			metric.WithAttributes(attribute.String("model", model)))
	}
}

// RecordHealthDuration records /health endpoint latency.
func RecordHealthDuration(duration time.Duration) {
	if histHealthDuration != nil {
		histHealthDuration.Record(context.Background(), msFromDuration(duration))
	}
}

// RecordShutdownDuration records graceful shutdown time.
func RecordShutdownDuration(duration time.Duration) {
	if histShutdownDuration != nil {
		histShutdownDuration.Record(context.Background(), msFromDuration(duration))
	}
}

// RecordRetryDuration records time spent in a single retry backoff.
func RecordRetryDuration(duration time.Duration) {
	if histRetryDuration != nil {
		histRetryDuration.Record(context.Background(), msFromDuration(duration))
	}
}

// RecordStreamingFirstToken records time to first token in a stream.
func RecordStreamingFirstToken(duration time.Duration, model string) {
	if histStreamingFirstToken != nil {
		histStreamingFirstToken.Record(context.Background(), msFromDuration(duration),
			metric.WithAttributes(attribute.String("model", model)))
	}
}

// RecordStreamingTotal records total streaming RPC duration.
func RecordStreamingTotal(duration time.Duration, model string) {
	if histStreamingTotal != nil {
		histStreamingTotal.Record(context.Background(), msFromDuration(duration),
			metric.WithAttributes(attribute.String("model", model)))
	}
}

// RecordRequest increments the request counter (OTel).
func RecordRequest(path, method string) {
	if CounterRequests != nil {
		CounterRequests.Add(context.Background(), 1,
			metric.WithAttributes(attribute.String("path", path), attribute.String("method", method)))
	}
}

// RecordRetry increments the retry counter (OTel).
func RecordRetry() {
	if counterRetries != nil {
		counterRetries.Add(context.Background(), 1)
	}
}

// RecordFailure increments the failure counter (OTel).
func RecordFailure() {
	if counterFailures != nil {
		counterFailures.Add(context.Background(), 1)
	}
}

// RecordWorkerFailure increments the worker failure counter (OTel).
func RecordWorkerFailure() {
	if counterWorkerFailures != nil {
		counterWorkerFailures.Add(context.Background(), 1)
	}
}

// LogStats periodically dumps metrics to stdout (legacy JSON format).
func (m *Metrics) LogStats() {
	req := atomic.LoadUint64(&m.TotalRequests)
	retries := atomic.LoadUint64(&m.TotalRetries)
	failures := atomic.LoadUint64(&m.TotalFailures)
	workerFailures := atomic.LoadUint64(&m.WorkerFailures)
	latMs := atomic.LoadUint64(&m.TotalLatencyMs)
	count := atomic.LoadUint64(&m.LatencyCount)

	avgLat := uint64(0)
	if count > 0 {
		avgLat = latMs / count
	}

	var mem runtime.MemStats
	runtime.ReadMemStats(&mem)

	slog.Info("Metrics Snapshot",
		"total_requests", req,
		"failures", failures,
		"retries", retries,
		"worker_crashes", workerFailures,
		"avg_latency_ms", avgLat,
		"inflight", inflightCount.Load(),
		"heap_alloc_mb", float64(mem.Alloc)/1024/1024,
		"heap_sys_mb", float64(mem.Sys)/1024/1024,
		"num_gc", mem.NumGC,
		"goroutines", runtime.NumGoroutine(),
	)
}
