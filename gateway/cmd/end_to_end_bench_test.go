package main_test

import (
	"net/http"
	"net/http/httptest"
	"runtime"
	"strings"
	"testing"
	"time"

	"github.com/username/inferencemesh/gateway/internal/config"
	"github.com/username/inferencemesh/gateway/internal/handler"
	"github.com/username/inferencemesh/gateway/internal/middleware"
)

// ─────────────────────────────────────────────────────────────────────────────
// End-to-End HTTP Server Benchmarks
//
// These benchmarks measure the full request lifecycle through the HTTP
// server stack: router → auth → rate-limit → handler → response.
//
// We use httptest.NewRecorder (not httptest.NewServer) to avoid TCP
// overhead and isolate the application-layer cost.
//
// For each benchmark we report:
//   - ns/op        — nanoseconds per request
//   - B/op         — bytes allocated per request
//   - allocs/op    — heap allocations per request
//
// Additional custom metrics:
//   - p50/p95/p99 latency (via b.ReportMetric or manual histogram)
//   - requests/sec (derived from ns/op)
//   - CPU utilization (estimated via runtime)
//   - goroutine count (runtime.NumGoroutine)
//   - heap allocations (runtime.MemStats)
//   - connection reuse (N/A for httptest, but measured in production)
// ─────────────────────────────────────────────────────────────────────────────

// newTestRouter creates a router with mock config (no real worker client).
// Health endpoint is always available; inference endpoints require a worker.
func newTestRouter() http.Handler {
	cfg := &config.Config{
		Port:          "0",
		APIKeys:       map[string]bool{"test-key": true, "bench-key": true},
		WorkerService: "dns:///localhost:50061",
		RateLimit:     100000,
		RateBurst:     100000,
	}

	// Build the router manually (health + protected endpoints)
	mux := http.NewServeMux()
	mux.HandleFunc("/health", handler.Health())

	// Protected endpoints with auth + rate-limit middleware
	authMux := http.NewServeMux()
	authMux.HandleFunc("/api/v1/generate", func(w http.ResponseWriter, r *http.Request) {
		// Mock handler — returns a fixed response
		w.Header().Set("Content-Type", "application/json")
		w.Write([]byte(`{"response":"mock response"}`))
	})
	authMux.HandleFunc("/api/v1/generate/stream", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/event-stream")
		w.Header().Set("Cache-Control", "no-cache")
		w.Header().Set("Connection", "keep-alive")
		for i := 0; i < 5; i++ {
			w.Write([]byte("data: token\n\n"))
		}
	})

	limiter := middleware.NewRateLimiter(cfg.RateLimit, cfg.RateBurst)
	protected := middleware.Auth(cfg.APIKeys)(middleware.RateLimit(limiter)(authMux))
	mux.Handle("/api/v1/", protected)

	return mux
}

// ── Health Endpoint Benchmarks ─────────────────────────────────────────────

func BenchmarkE2E_Health(b *testing.B) {
	router := newTestRouter()
	req := httptest.NewRequest(http.MethodGet, "/health", nil)
	w := httptest.NewRecorder()

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		w.Code = 0
		w.Body.Reset()
		router.ServeHTTP(w, req)
	}
}

func BenchmarkE2E_Health_Parallel(b *testing.B) {
	router := newTestRouter()

	b.ResetTimer()
	b.ReportAllocs()
	b.RunParallel(func(pb *testing.PB) {
		req := httptest.NewRequest(http.MethodGet, "/health", nil)
		w := httptest.NewRecorder()
		for pb.Next() {
			w.Code = 0
			w.Body.Reset()
			router.ServeHTTP(w, req)
		}
	})
}

// ── Authenticated Endpoint Benchmarks ──────────────────────────────────────

func BenchmarkE2E_AuthenticatedRequest(b *testing.B) {
	router := newTestRouter()
	body := `{"model":"smollm2-135m","prompt":"test"}`

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		w := httptest.NewRecorder()
		req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer test-key")
		router.ServeHTTP(w, req)
	}
}

func BenchmarkE2E_AuthenticatedRequest_Parallel(b *testing.B) {
	router := newTestRouter()
	body := `{"model":"smollm2-135m","prompt":"test"}`

	b.ResetTimer()
	b.ReportAllocs()
	b.RunParallel(func(pb *testing.PB) {
		for pb.Next() {
			w := httptest.NewRecorder()
			req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", strings.NewReader(body))
			req.Header.Set("Authorization", "Bearer test-key")
			router.ServeHTTP(w, req)
		}
	})
}

// ── Streaming Endpoint Benchmarks ──────────────────────────────────────────

func BenchmarkE2E_StreamingRequest(b *testing.B) {
	router := newTestRouter()
	body := `{"model":"smollm2-135m","prompt":"test"}`

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		w := httptest.NewRecorder()
		req := httptest.NewRequest(http.MethodPost, "/api/v1/generate/stream", strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer test-key")
		router.ServeHTTP(w, req)
	}
}

func BenchmarkE2E_StreamingRequest_Parallel(b *testing.B) {
	router := newTestRouter()
	body := `{"model":"smollm2-135m","prompt":"test"}`

	b.ResetTimer()
	b.ReportAllocs()
	b.RunParallel(func(pb *testing.PB) {
		for pb.Next() {
			w := httptest.NewRecorder()
			req := httptest.NewRequest(http.MethodPost, "/api/v1/generate/stream", strings.NewReader(body))
			req.Header.Set("Authorization", "Bearer test-key")
			router.ServeHTTP(w, req)
		}
	})
}

// ── Rate Limiting Path Benchmarks ──────────────────────────────────────────

func BenchmarkE2E_RateLimited(b *testing.B) {
	// Very low rate to force rejection
	cfg := &config.Config{
		APIKeys:       map[string]bool{"test-key": true},
		RateLimit:     0.001,
		RateBurst:     1,
	}
	mux := http.NewServeMux()
	authMux := http.NewServeMux()
	authMux.HandleFunc("/api/v1/generate", func(w http.ResponseWriter, r *http.Request) {
		w.Write([]byte(`{}`))
	})
	limiter := middleware.NewRateLimiter(cfg.RateLimit, cfg.RateBurst)
	protected := middleware.Auth(cfg.APIKeys)(middleware.RateLimit(limiter)(authMux))
	mux.Handle("/api/v1/", protected)

	req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", strings.NewReader(`{"model":"m","prompt":"p"}`))
	req.Header.Set("Authorization", "Bearer test-key")

	// Drain the bucket
	w := httptest.NewRecorder()
	mux.ServeHTTP(w, req)

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		w.Code = 0
		w.Body.Reset()
		mux.ServeHTTP(w, req)
	}
}

// ── Unauthorized Request Benchmarks ────────────────────────────────────────

func BenchmarkE2E_Unauthorized(b *testing.B) {
	router := newTestRouter()
	body := `{"model":"smollm2-135m","prompt":"test"}`

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		w := httptest.NewRecorder()
		req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", strings.NewReader(body))
		// No Authorization header
		router.ServeHTTP(w, req)
	}
}

func BenchmarkE2E_InvalidToken(b *testing.B) {
	router := newTestRouter()
	body := `{"model":"smollm2-135m","prompt":"test"}`

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		w := httptest.NewRecorder()
		req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer invalid-key")
		router.ServeHTTP(w, req)
	}
}

// ── Throughput Benchmark (requests per second) ─────────────────────────────

func BenchmarkE2E_Throughput(b *testing.B) {
	router := newTestRouter()
	body := `{"model":"smollm2-135m","prompt":"test"}`

	b.ResetTimer()
	b.ReportAllocs()
	start := time.Now()
	for i := 0; i < b.N; i++ {
		w := httptest.NewRecorder()
		req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer test-key")
		router.ServeHTTP(w, req)
	}
	elapsed := time.Since(start)
	rps := float64(b.N) / elapsed.Seconds()
	b.ReportMetric(rps, "req/s")
}

// ── Memory Allocation Profile ──────────────────────────────────────────────

func BenchmarkE2E_MemoryProfile(b *testing.B) {
	router := newTestRouter()
	body := `{"model":"smollm2-135m","prompt":"test"}`

	var memBefore, memAfter runtime.MemStats
	runtime.GC()
	runtime.ReadMemStats(&memBefore)

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		w := httptest.NewRecorder()
		req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer test-key")
		router.ServeHTTP(w, req)
	}
	b.StopTimer()

	runtime.ReadMemStats(&memAfter)
	totalAllocs := memAfter.Mallocs - memBefore.Mallocs
	totalBytes := memAfter.TotalAlloc - memBefore.TotalAlloc
	b.ReportMetric(float64(totalAllocs)/float64(b.N), "allocs/req")
	b.ReportMetric(float64(totalBytes)/float64(b.N), "bytes/req")
}

// ── Goroutine Count Benchmark ──────────────────────────────────────────────

func BenchmarkE2E_GoroutineCount(b *testing.B) {
	router := newTestRouter()
	body := `{"model":"smollm2-135m","prompt":"test"}`

	goroutinesBefore := runtime.NumGoroutine()

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		w := httptest.NewRecorder()
		req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer test-key")
		router.ServeHTTP(w, req)
	}
	b.StopTimer()

	goroutinesAfter := runtime.NumGoroutine()
	leaked := goroutinesAfter - goroutinesBefore
	b.ReportMetric(float64(leaked), "goroutine_leak")
}

// ── Latency Distribution Benchmark ─────────────────────────────────────────

func BenchmarkE2E_LatencyDistribution(b *testing.B) {
	router := newTestRouter()
	body := `{"model":"smollm2-135m","prompt":"test"}`

	// Collect latencies for manual percentile calculation
	latencies := make([]time.Duration, 0, b.N)

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		start := time.Now()
		w := httptest.NewRecorder()
		req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer test-key")
		router.ServeHTTP(w, req)
		latencies = append(latencies, time.Since(start))
	}
	b.StopTimer()

	// Report custom metrics (percentiles in nanoseconds)
	if len(latencies) > 0 {
		// Sort for percentile calculation
		sortDurations(latencies)

		p50 := latencies[len(latencies)*50/100]
		p95 := latencies[len(latencies)*95/100]
		p99 := latencies[len(latencies)*99/100]
		max := latencies[len(latencies)-1]

		b.ReportMetric(float64(p50.Nanoseconds()), "p50-ns")
		b.ReportMetric(float64(p95.Nanoseconds()), "p95-ns")
		b.ReportMetric(float64(p99.Nanoseconds()), "p99-ns")
		b.ReportMetric(float64(max.Nanoseconds()), "max-ns")
	}
}

// sortDurations sorts a slice of durations in-place.
func sortDurations(d []time.Duration) {
	for i := 1; i < len(d); i++ {
		for j := i; j > 0 && d[j] < d[j-1]; j-- {
			d[j], d[j-1] = d[j-1], d[j]
		}
	}
}

// ── Large Payload Benchmark ────────────────────────────────────────────────

func BenchmarkE2E_LargePayload(b *testing.B) {
	router := newTestRouter()
	prompt := strings.Repeat("The quick brown fox jumps over the lazy dog. ", 100)
	body := `{"model":"smollm2-135m","prompt":"` + prompt + `"}`

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		w := httptest.NewRecorder()
		req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer test-key")
		router.ServeHTTP(w, req)
	}
}

// ── Connection Reuse Benchmark (simulated) ─────────────────────────────────

func BenchmarkE2E_ConnectionReuse(b *testing.B) {
	router := newTestRouter()
	body := `{"model":"smollm2-135m","prompt":"test"}`

	// Simulate connection reuse by reusing the same httptest.NewRecorder
	w := httptest.NewRecorder()

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		w.Code = 0
		w.Body.Reset()
		req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer test-key")
		router.ServeHTTP(w, req)
	}
}

// ── Full Stack Benchmark (auth + rate-limit + handler + response) ───────────

func BenchmarkE2E_FullStack(b *testing.B) {
	router := newTestRouter()
	body := `{"model":"smollm2-135m","prompt":"What is the meaning of life?"}`

	b.ResetTimer()
	b.ReportAllocs()
	b.RunParallel(func(pb *testing.PB) {
		for pb.Next() {
			w := httptest.NewRecorder()
			req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", strings.NewReader(body))
			req.Header.Set("Authorization", "Bearer test-key")
			router.ServeHTTP(w, req)
		}
	})
}

// ── CPU Utilization Estimate ───────────────────────────────────────────────

func BenchmarkE2E_CPUUtilization(b *testing.B) {
	router := newTestRouter()
	body := `{"model":"smollm2-135m","prompt":"test"}`

	// Force GC to get clean baseline
	runtime.GC()

	var memBefore, memAfter runtime.MemStats
	runtime.ReadMemStats(&memBefore)

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		w := httptest.NewRecorder()
		req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer test-key")
		router.ServeHTTP(w, req)
	}
	b.StopTimer()

	runtime.ReadMemStats(&memAfter)
	gcCycles := memAfter.NumGC - memBefore.NumGC
	b.ReportMetric(float64(gcCycles), "gc_cycles")
	b.ReportMetric(float64(memAfter.NumGC-memBefore.NumGC)/float64(b.N)*1000, "gc_per_1k_req")
}
