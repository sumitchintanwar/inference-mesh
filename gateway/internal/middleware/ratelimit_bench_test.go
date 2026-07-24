package middleware_test

import (
	"net/http"
	"net/http/httptest"
	"sync"
	"testing"

	"github.com/username/inferencemesh/gateway/internal/middleware"
)

// ─────────────────────────────────────────────────────────────────────────────
// Rate Limiter Benchmarks
//
// Measures the overhead of the token-bucket rate limiter per request.
// The rate limiter performs:
//   1. API key extraction from Authorization header
//   2. Bucket lookup (RWMutex + map)
//   3. Token replenishment (time arithmetic)
//   4. Token consumption
//
// Scenarios:
//   - Allowed: request passes (bucket has tokens)
//   - Rejected: request denied (bucket empty, HTTP 429)
//   - MultiKey: many concurrent clients with different API keys
//   - Contention: many goroutines hitting the same bucket
// ─────────────────────────────────────────────────────────────────────────────

func BenchmarkRateLimit_Allowed(b *testing.B) {
	rl := middleware.NewRateLimiter(10000, 100000) // high rate so never throttle
	handler := middleware.RateLimit(rl)(noopHandler)

	req := httptest.NewRequest(http.MethodGet, "/api/v1/generate", nil)
	req.Header.Set("Authorization", "Bearer bench-key")
	w := httptest.NewRecorder()

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		w.Code = 0
		handler.ServeHTTP(w, req)
	}
}

func BenchmarkRateLimit_Rejected(b *testing.B) {
	rl := middleware.NewRateLimiter(0.001, 1) // very low rate to force rejection
	handler := middleware.RateLimit(rl)(noopHandler)

	req := httptest.NewRequest(http.MethodGet, "/api/v1/generate", nil)
	req.Header.Set("Authorization", "Bearer bench-key")
	w := httptest.NewRecorder()

	// Drain the bucket first
	handler.ServeHTTP(w, req)

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		w.Code = 0
		handler.ServeHTTP(w, req)
	}
}

func BenchmarkRateLimit_MultiKey(b *testing.B) {
	rl := middleware.NewRateLimiter(10000, 100000)
	handler := middleware.RateLimit(rl)(noopHandler)

	keys := make([]string, 100)
	for i := range keys {
		keys[i] = "key-" + string(rune('A'+i%26)) + string(rune('0'+i/26))
	}

	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		i := 0
		w := httptest.NewRecorder()
		for pb.Next() {
			key := keys[i%len(keys)]
			req := httptest.NewRequest(http.MethodGet, "/api/v1/generate", nil)
			req.Header.Set("Authorization", "Bearer "+key)
			w.Code = 0
			handler.ServeHTTP(w, req)
			i++
		}
	})
}

func BenchmarkRateLimit_Contention(b *testing.B) {
	rl := middleware.NewRateLimiter(10000, 100000)
	handler := middleware.RateLimit(rl)(noopHandler)

	req := httptest.NewRequest(http.MethodGet, "/api/v1/generate", nil)
	req.Header.Set("Authorization", "Bearer shared-key")

	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		w := httptest.NewRecorder()
		for pb.Next() {
			w.Code = 0
			handler.ServeHTTP(w, req)
		}
	})
}

func BenchmarkRateLimit_NoAuthHeader(b *testing.B) {
	rl := middleware.NewRateLimiter(10000, 100000)
	handler := middleware.RateLimit(rl)(noopHandler)

	req := httptest.NewRequest(http.MethodGet, "/api/v1/generate", nil)
	// No Authorization header — rate limiter should pass through
	w := httptest.NewRecorder()

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		w.Code = 0
		handler.ServeHTTP(w, req)
	}
}

// BenchmarkRateLimit_BucketAllocation measures the cost of lazy bucket creation.
func BenchmarkRateLimit_BucketAllocation(b *testing.B) {
	rl := middleware.NewRateLimiter(10000, 100000)
	handler := middleware.RateLimit(rl)(noopHandler)

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		key := "unique-key-" + string(rune(i))
		req := httptest.NewRequest(http.MethodGet, "/api/v1/generate", nil)
		req.Header.Set("Authorization", "Bearer "+key)
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, req)
	}
}

// BenchmarkRateLimit_ParallelMixed measures throughput with a mix of
// allowed and rejected requests across many keys.
func BenchmarkRateLimit_ParallelMixed(b *testing.B) {
	rl := middleware.NewRateLimiter(100, 5) // moderate rate
	handler := middleware.RateLimit(rl)(noopHandler)

	var mu sync.Mutex
	callCount := 0

	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		w := httptest.NewRecorder()
		for pb.Next() {
			mu.Lock()
			callCount++
			n := callCount
			mu.Unlock()

			key := "key-" + string(rune('A'+n%26))
			req := httptest.NewRequest(http.MethodGet, "/api/v1/generate", nil)
			req.Header.Set("Authorization", "Bearer "+key)
			w.Code = 0
			handler.ServeHTTP(w, req)
		}
	})
}
