package metrics_test

import (
	"runtime"
	"sync/atomic"
	"testing"
	"time"

	"github.com/username/inferencemesh/gateway/internal/metrics"
)

// ─────────────────────────────────────────────────────────────────────────────
// Metrics Recording Benchmarks
//
// These benchmarks measure the overhead of every metrics recording path.
// The metrics module uses two recording mechanisms:
//
//   1. Legacy atomic counters (Metrics.RecordRequest, etc.)
//      — used by LogStats() for periodic JSON snapshots
//
//   2. OTel instruments (metrics.RecordRequestDuration, etc.)
//      — exported to Jaeger/OTLP; nil-safe (no-op if InitMetrics not called)
//
// Both paths must be fast enough to not bottleneck the hot path.
// ─────────────────────────────────────────────────────────────────────────────

// ── Legacy Atomic Counter Benchmarks ───────────────────────────────────────

func BenchmarkMetrics_RecordRequest(b *testing.B) {
	m := &metrics.Metrics{}

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		m.RecordRequest()
	}
}

func BenchmarkMetrics_RecordRequest_Parallel(b *testing.B) {
	m := &metrics.Metrics{}

	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		for pb.Next() {
			m.RecordRequest()
		}
	})
}

func BenchmarkMetrics_RecordRetry(b *testing.B) {
	m := &metrics.Metrics{}

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		m.RecordRetry()
	}
}

func BenchmarkMetrics_RecordFailure(b *testing.B) {
	m := &metrics.Metrics{}

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		m.RecordFailure()
	}
}

func BenchmarkMetrics_RecordWorkerFailure(b *testing.B) {
	m := &metrics.Metrics{}

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		m.RecordWorkerFailure()
	}
}

func BenchmarkMetrics_RecordLatency(b *testing.B) {
	m := &metrics.Metrics{}
	d := 42 * time.Millisecond

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		m.RecordLatency(d)
	}
}

func BenchmarkMetrics_RecordLatency_Parallel(b *testing.B) {
	m := &metrics.Metrics{}
	d := 42 * time.Millisecond

	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		for pb.Next() {
			m.RecordLatency(d)
		}
	})
}

// ── OTel Instrument Benchmarks (nil-safe, no provider) ─────────────────────

func BenchmarkOTel_RecordRequestDuration(b *testing.B) {
	d := 42 * time.Millisecond

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		metrics.RecordRequestDuration(d, "/api/v1/generate", "POST")
	}
}

func BenchmarkOTel_RecordRequestDuration_Parallel(b *testing.B) {
	d := 42 * time.Millisecond

	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		for pb.Next() {
			metrics.RecordRequestDuration(d, "/api/v1/generate", "POST")
		}
	})
}

func BenchmarkOTel_RecordAuthDuration(b *testing.B) {
	d := 5 * time.Millisecond

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		metrics.RecordAuthDuration(d, true)
	}
}

func BenchmarkOTel_RecordRateLimitDuration(b *testing.B) {
	d := 1 * time.Microsecond

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		metrics.RecordRateLimitDuration(d)
	}
}

func BenchmarkOTel_RecordRateLimitRejection(b *testing.B) {
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		metrics.RecordRateLimitRejection()
	}
}

func BenchmarkOTel_RecordWorkerSelectionDuration(b *testing.B) {
	d := 500 * time.Nanosecond

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		metrics.RecordWorkerSelectionDuration(d)
	}
}

func BenchmarkOTel_RecordGRPCNetworkDuration(b *testing.B) {
	d := 15 * time.Millisecond

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		metrics.RecordGRPCNetworkDuration(d, "smollm2-135m", "Generate")
	}
}

func BenchmarkOTel_RecordInferenceExecution(b *testing.B) {
	d := 100 * time.Millisecond

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		metrics.RecordInferenceExecution(d, "smollm2-135m")
	}
}

func BenchmarkOTel_RecordHealthDuration(b *testing.B) {
	d := 100 * time.Microsecond

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		metrics.RecordHealthDuration(d)
	}
}

func BenchmarkOTel_RecordShutdownDuration(b *testing.B) {
	d := 2 * time.Second

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		metrics.RecordShutdownDuration(d)
	}
}

func BenchmarkOTel_RecordStreamingFirstToken(b *testing.B) {
	d := 200 * time.Millisecond

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		metrics.RecordStreamingFirstToken(d, "smollm2-135m")
	}
}

func BenchmarkOTel_RecordStreamingTotal(b *testing.B) {
	d := 5 * time.Second

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		metrics.RecordStreamingTotal(d, "smollm2-135m")
	}
}

func BenchmarkOTel_RecordRequest(b *testing.B) {
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		metrics.RecordRequest("/api/v1/generate", "POST")
	}
}

func BenchmarkOTel_RecordRetry(b *testing.B) {
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		metrics.RecordRetry()
	}
}

func BenchmarkOTel_RecordFailure(b *testing.B) {
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		metrics.RecordFailure()
	}
}

func BenchmarkOTel_RecordWorkerFailure(b *testing.B) {
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		metrics.RecordWorkerFailure()
	}
}

// ── Inflight Counter Benchmarks ────────────────────────────────────────────

func BenchmarkInflight_IncDec(b *testing.B) {
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		metrics.InflightInc()
		metrics.InflightDec()
	}
}

func BenchmarkInflight_IncDec_Parallel(b *testing.B) {
	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		for pb.Next() {
			metrics.InflightInc()
			metrics.InflightDec()
		}
	})
}

// ── LogStats Benchmarks ────────────────────────────────────────────────────

func BenchmarkLogStats(b *testing.B) {
	m := &metrics.Metrics{}
	for i := 0; i < 1000; i++ {
		m.RecordRequest()
		m.RecordLatency(42 * time.Millisecond)
	}

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		m.LogStats()
	}
}

// ── Combined Recording Benchmark (simulates a real request path) ────────────

func BenchmarkRecording_FullRequestPath(b *testing.B) {
	m := &metrics.Metrics{}
	d := 42 * time.Millisecond

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		// Legacy counters
		m.RecordRequest()
		m.RecordLatency(d)

		// OTel instruments
		metrics.RecordRequest("/api/v1/generate", "POST")
		metrics.RecordAuthDuration(5*time.Millisecond, true)
		metrics.RecordRateLimitDuration(1 * time.Microsecond)
		metrics.RecordWorkerSelectionDuration(500 * time.Nanosecond)
		metrics.RecordGRPCNetworkDuration(15*time.Millisecond, "smollm2-135m", "Generate")
		metrics.RecordInferenceExecution(100*time.Millisecond, "smollm2-135m")
		metrics.RecordRequestDuration(d, "/api/v1/generate", "POST")

		// Inflight
		metrics.InflightInc()
		metrics.InflightDec()
	}
}

func BenchmarkRecording_FullRequestPath_Parallel(b *testing.B) {
	m := &metrics.Metrics{}
	d := 42 * time.Millisecond

	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		for pb.Next() {
			m.RecordRequest()
			m.RecordLatency(d)
			metrics.RecordRequest("/api/v1/generate", "POST")
			metrics.RecordAuthDuration(5*time.Millisecond, true)
			metrics.RecordRateLimitDuration(1 * time.Microsecond)
			metrics.RecordWorkerSelectionDuration(500 * time.Nanosecond)
			metrics.RecordGRPCNetworkDuration(15*time.Millisecond, "smollm2-135m", "Generate")
			metrics.RecordInferenceExecution(100*time.Millisecond, "smollm2-135m")
			metrics.RecordRequestDuration(d, "/api/v1/generate", "POST")
			metrics.InflightInc()
			metrics.InflightDec()
		}
	})
}

// ── Memory Allocation Profiling ────────────────────────────────────────────

func BenchmarkMetrics_AllocationProfile(b *testing.B) {
	m := &metrics.Metrics{}

	var memBefore, memAfter runtime.MemStats
	runtime.GC()
	runtime.ReadMemStats(&memBefore)

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		m.RecordRequest()
		m.RecordLatency(42 * time.Millisecond)
		metrics.RecordRequest("/api/v1/generate", "POST")
		metrics.RecordRequestDuration(42*time.Millisecond, "/api/v1/generate", "POST")
		metrics.InflightInc()
		metrics.InflightDec()
	}
	b.StopTimer()

	runtime.ReadMemStats(&memAfter)
	allocs := memAfter.Mallocs - memBefore.Mallocs
	bytes := memAfter.TotalAlloc - memBefore.TotalAlloc
	b.ReportMetric(float64(allocs)/float64(b.N), "allocs/req")
	b.ReportMetric(float64(bytes)/float64(b.N), "bytes/req")
}

// ── Atomic Counter Stress Test ─────────────────────────────────────────────

func BenchmarkAtomicCounter_Contention(b *testing.B) {
	for _, goroutines := range []int{1, 2, 4, 8, 16} {
		b.Run("g="+string(rune('0'+goroutines)), func(b *testing.B) {
			var counter uint64

			b.ResetTimer()
			b.RunParallel(func(pb *testing.PB) {
				for pb.Next() {
					atomic.AddUint64(&counter, 1)
					_ = atomic.LoadUint64(&counter)
					atomic.AddUint64(&counter, ^uint64(0))
				}
			})
		})
	}
}
