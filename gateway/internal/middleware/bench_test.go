package middleware_test

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"go.opentelemetry.io/contrib/instrumentation/net/http/otelhttp"

	"github.com/username/inferencemesh/gateway/internal/middleware"
)

// mockHandler simulates a backend handler that completes immediately.
var mockHandler = http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
	w.WriteHeader(http.StatusOK)
})

func BenchmarkHandler_NoMiddleware(b *testing.B) {
	req := httptest.NewRequest(http.MethodGet, "/health", nil)
	rr := httptest.NewRecorder()

	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		mockHandler.ServeHTTP(rr, req)
	}
}

func BenchmarkHandler_Auth(b *testing.B) {
	apiKeys := map[string]bool{"valid_key": true}
	authHandler := middleware.Auth(apiKeys)(mockHandler)

	req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", nil)
	req.Header.Set("Authorization", "Bearer valid_key")
	rr := httptest.NewRecorder()

	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		authHandler.ServeHTTP(rr, req)
	}
}

func BenchmarkHandler_RateLimit(b *testing.B) {
	// Extremely high rate limit to ensure it never hits a 429 during benchmark
	rl := middleware.NewRateLimiter(1000000.0, 1000000)
	rlHandler := middleware.RateLimit(rl)(mockHandler)

	req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", nil)
	req.Header.Set("Authorization", "Bearer valid_key")
	rr := httptest.NewRecorder()

	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		rlHandler.ServeHTTP(rr, req)
	}
}

func BenchmarkHandler_OTel(b *testing.B) {
	otelHandler := otelhttp.NewHandler(mockHandler, "POST /api/v1/generate")

	req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", nil)
	rr := httptest.NewRecorder()

	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		otelHandler.ServeHTTP(rr, req)
	}
}

func BenchmarkHandler_All(b *testing.B) {
	// 1. OTel Wrap
	otelHandler := otelhttp.NewHandler(mockHandler, "POST /api/v1/generate")
	
	// 2. Rate Limiter Wrap
	rl := middleware.NewRateLimiter(1000000.0, 1000000)
	rlHandler := middleware.RateLimit(rl)(otelHandler)

	// 3. Auth Wrap
	apiKeys := map[string]bool{"valid_key": true}
	allHandler := middleware.Auth(apiKeys)(rlHandler)

	req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", nil)
	req.Header.Set("Authorization", "Bearer valid_key")
	rr := httptest.NewRecorder()

	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		allHandler.ServeHTTP(rr, req)
	}
}

func BenchmarkHandler_All_Parallel(b *testing.B) {
	otelHandler := otelhttp.NewHandler(mockHandler, "POST /api/v1/generate")
	rl := middleware.NewRateLimiter(1000000.0, 1000000)
	rlHandler := middleware.RateLimit(rl)(otelHandler)
	apiKeys := map[string]bool{"valid_key": true}
	allHandler := middleware.Auth(apiKeys)(rlHandler)

	req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", nil)
	req.Header.Set("Authorization", "Bearer valid_key")

	b.ReportAllocs()
	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		for pb.Next() {
			rr := httptest.NewRecorder()
			allHandler.ServeHTTP(rr, req)
		}
	})
}

