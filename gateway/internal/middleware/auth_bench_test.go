package middleware_test

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/username/inferencemesh/gateway/internal/middleware"
)

// ─────────────────────────────────────────────────────────────────────────────
// Auth Middleware Benchmarks
//
// Measures the overhead of Bearer token validation on every inbound request.
// The auth middleware performs:
//   1. Header extraction (string split)
//   2. Map lookup against valid API keys
//   3. OTel span creation (no-op in benchmark since no provider is set)
//
// Reported metrics per iteration:
//   - ns/op          — nanoseconds per authentication check
//   - B/op           — bytes allocated per operation
//   - allocs/op      — number of heap allocations per operation
// ─────────────────────────────────────────────────────────────────────────────

// noopHandler is the terminal handler used in middleware chain benchmarks.
var noopHandler = http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
	w.WriteHeader(http.StatusOK)
})

func BenchmarkAuth_ValidKey(b *testing.B) {
	validKeys := map[string]bool{"test-key-1": true, "test-key-2": true}
	handler := middleware.Auth(validKeys)(noopHandler)

	req := httptest.NewRequest(http.MethodGet, "/api/v1/generate", nil)
	req.Header.Set("Authorization", "Bearer test-key-1")
	w := httptest.NewRecorder()

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		w.Code = 0
		handler.ServeHTTP(w, req)
	}
}

func BenchmarkAuth_InvalidKey(b *testing.B) {
	validKeys := map[string]bool{"test-key-1": true}
	handler := middleware.Auth(validKeys)(noopHandler)

	req := httptest.NewRequest(http.MethodGet, "/api/v1/generate", nil)
	req.Header.Set("Authorization", "Bearer wrong-key")
	w := httptest.NewRecorder()

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		w.Code = 0
		handler.ServeHTTP(w, req)
	}
}

func BenchmarkAuth_MissingHeader(b *testing.B) {
	validKeys := map[string]bool{"test-key-1": true}
	handler := middleware.Auth(validKeys)(noopHandler)

	req := httptest.NewRequest(http.MethodGet, "/api/v1/generate", nil)
	w := httptest.NewRecorder()

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		w.Code = 0
		handler.ServeHTTP(w, req)
	}
}

func BenchmarkAuth_MalformedHeader(b *testing.B) {
	validKeys := map[string]bool{"test-key-1": true}
	handler := middleware.Auth(validKeys)(noopHandler)

	req := httptest.NewRequest(http.MethodGet, "/api/v1/generate", nil)
	req.Header.Set("Authorization", "NotBearer token")
	w := httptest.NewRecorder()

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		w.Code = 0
		handler.ServeHTTP(w, req)
	}
}

// BenchmarkAuth_Parallel measures auth middleware under concurrent load.
func BenchmarkAuth_Parallel(b *testing.B) {
	validKeys := map[string]bool{"test-key-1": true}
	handler := middleware.Auth(validKeys)(noopHandler)

	req := httptest.NewRequest(http.MethodGet, "/api/v1/generate", nil)
	req.Header.Set("Authorization", "Bearer test-key-1")

	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		w := httptest.NewRecorder()
		for pb.Next() {
			w.Code = 0
			handler.ServeHTTP(w, req)
		}
	})
}

// BenchmarkAuth_WithLargeKeyMap measures performance with many registered keys.
func BenchmarkAuth_WithLargeKeyMap(b *testing.B) {
	validKeys := make(map[string]bool, 1000)
	for i := 0; i < 1000; i++ {
		validKeys["key-"+string(rune('A'+i%26))+string(rune('0'+i/26))] = true
	}
	validKeys["benchmark-key"] = true

	handler := middleware.Auth(validKeys)(noopHandler)

	req := httptest.NewRequest(http.MethodGet, "/api/v1/generate", nil)
	req.Header.Set("Authorization", "Bearer benchmark-key")
	w := httptest.NewRecorder()

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		w.Code = 0
		handler.ServeHTTP(w, req)
	}
}
