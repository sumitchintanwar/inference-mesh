package handler_test

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/username/inferencemesh/gateway/internal/handler"
)

// ─────────────────────────────────────────────────────────────────────────────
// Health Handler Benchmarks
//
// The /health endpoint is the Kubernetes liveness probe. It must be fast
// and allocation-free to avoid being killed under load.
//
// Measures:
//   - ns/op        — time to serve one health check
//   - B/op         — bytes allocated per check
//   - allocs/op    — heap allocations per check
// ─────────────────────────────────────────────────────────────────────────────

func BenchmarkHealth_GET(b *testing.B) {
	handler := handler.Health()
	req := httptest.NewRequest(http.MethodGet, "/health", nil)
	w := httptest.NewRecorder()

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		w.Code = 0
		w.Body.Reset()
		handler.ServeHTTP(w, req)
	}
}

func BenchmarkHealth_Parallel(b *testing.B) {
	handler := handler.Health()

	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		req := httptest.NewRequest(http.MethodGet, "/health", nil)
		w := httptest.NewRecorder()
		for pb.Next() {
			w.Code = 0
			w.Body.Reset()
			handler.ServeHTTP(w, req)
		}
	})
}

func BenchmarkHealth_WrongMethod(b *testing.B) {
	handler := handler.Health()
	req := httptest.NewRequest(http.MethodPost, "/health", nil)
	w := httptest.NewRecorder()

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		w.Code = 0
		w.Body.Reset()
		handler.ServeHTTP(w, req)
	}
}
