package worker_test

import (
	"math"
	"strconv"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// ─────────────────────────────────────────────────────────────────────────────
// Least-Loaded Balancer Benchmarks
//
// The least-loaded balancer is the core routing decision for every gRPC call.
// On each Pick() it:
//   1. Iterates all SubConns, reading atomic load counters
//   2. Finds the minimum load
//   3. Breaks ties via round-robin
//   4. Atomically increments the chosen SubConn's counter
//
// We benchmark the atomic counter operations (the true hot path), the
// min-load search, tie-breaking, and the Done callback hard-sync path.
// ─────────────────────────────────────────────────────────────────────────────

// BenchmarkAtomicLoadStore benchmarks the core atomic counter operations
// used by the balancer to track per-SubConn load.
func BenchmarkAtomicLoadStore(b *testing.B) {
	var counter uint64

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		atomic.AddUint64(&counter, 1)
		_ = atomic.LoadUint64(&counter)
		atomic.AddUint64(&counter, ^uint64(0))
	}
}

// BenchmarkAtomicLoadStore_Parallel benchmarks atomic counter operations
// under concurrent access (simulating multiple goroutines picking workers).
func BenchmarkAtomicLoadStore_Parallel(b *testing.B) {
	var counter uint64

	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		for pb.Next() {
			atomic.AddUint64(&counter, 1)
			_ = atomic.LoadUint64(&counter)
			atomic.AddUint64(&counter, ^uint64(0))
		}
	})
}

// BenchmarkTrailingMetadataParse benchmarks the parsing of x-active-requests
// from gRPC trailing metadata (the Done callback hard-sync path).
func BenchmarkTrailingMetadataParse(b *testing.B) {
	val := "42"

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		_, _ = strconv.ParseUint(val, 10, 64)
	}
}

// BenchmarkTrailingMetadataParse_Realistic benchmarks parsing with
// realistic trailing metadata structures.
func BenchmarkTrailingMetadataParse_Realistic(b *testing.B) {
	type trailerEntry struct {
		key   string
		value string
	}
	trailer := []trailerEntry{
		{key: "x-active-requests", value: "7"},
		{key: "content-type", value: "application/grpc"},
	}

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		for _, entry := range trailer {
			if entry.key == "x-active-requests" {
				_, _ = strconv.ParseUint(entry.value, 10, 64)
			}
		}
	}
}

// BenchmarkMinLoadSearch benchmarks finding the minimum load across N workers.
func BenchmarkMinLoadSearch(b *testing.B) {
	for _, n := range []int{2, 5, 10, 25} {
		b.Run("workers="+strconv.Itoa(n), func(b *testing.B) {
			loads := make([]uint64, n)
			for i := range loads {
				loads[i] = uint64(i * 10)
			}

			b.ResetTimer()
			for i := 0; i < b.N; i++ {
				minLoad := uint64(math.MaxUint64)
				for _, load := range loads {
					if load < minLoad {
						minLoad = load
					}
				}
			}
		})
	}
}

// BenchmarkMinLoadSearch_Atomic benchmarks the real balancer pattern:
// atomic loads from a slice of counters.
func BenchmarkMinLoadSearch_Atomic(b *testing.B) {
	for _, n := range []int{2, 5, 10, 25} {
		b.Run("workers="+strconv.Itoa(n), func(b *testing.B) {
			counters := make([]uint64, n)
			for i := range counters {
				counters[i] = uint64(i * 10)
			}

			b.ResetTimer()
			for i := 0; i < b.N; i++ {
				minLoad := uint64(math.MaxUint64)
				for j := range counters {
					load := atomic.LoadUint64(&counters[j])
					if load < minLoad {
						minLoad = load
					}
				}
			}
		})
	}
}

// BenchmarkMinLoadSearch_Parallel benchmarks concurrent min-load searches.
func BenchmarkMinLoadSearch_Parallel(b *testing.B) {
	counters := make([]uint64, 5)
	for i := range counters {
		counters[i] = uint64(i * 10)
	}

	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		for pb.Next() {
			minLoad := uint64(math.MaxUint64)
			for j := range counters {
				load := atomic.LoadUint64(&counters[j])
				if load < minLoad {
					minLoad = load
				}
			}
		}
	})
}

// BenchmarkTieBreaking benchmarks the round-robin tie-breaking logic.
func BenchmarkTieBreaking(b *testing.B) {
	var next uint32
	candidates := make([]int, 5)
	for i := range candidates {
		candidates[i] = i
	}

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		idx := next % uint32(len(candidates))
		next++
		_ = candidates[idx]
	}
}

// BenchmarkTieBreaking_Parallel benchmarks concurrent round-robin tie-breaking.
func BenchmarkTieBreaking_Parallel(b *testing.B) {
	var next uint32
	candidates := make([]int, 5)
	for i := range candidates {
		candidates[i] = i
	}

	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		for pb.Next() {
			idx := atomic.AddUint32(&next, 1) % uint32(len(candidates))
			_ = candidates[idx]
		}
	})
}

// BenchmarkDoneCallback benchmarks the full Done callback path including
// atomic decrement and trailing metadata sync.
func BenchmarkDoneCallback(b *testing.B) {
	var counter uint64
	atomic.StoreUint64(&counter, 5)

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		// Simulate: decrement local counter
		atomic.AddUint64(&counter, ^uint64(0))
		// Simulate: parse trailing metadata and hard-sync
		val := "4"
		parsed, _ := strconv.ParseUint(val, 10, 64)
		atomic.StoreUint64(&counter, parsed)
	}
}

// BenchmarkPickerContention benchmarks the full picker under high contention.
func BenchmarkPickerContention(b *testing.B) {
	for _, goroutines := range []int{1, 4, 8, 16, 32} {
		b.Run("goroutines="+strconv.Itoa(goroutines), func(b *testing.B) {
			var mu sync.Mutex
			candidates := make([]int, 0, 5)
			var next uint32
			loads := make([]uint64, 5)

			b.ResetTimer()
			b.RunParallel(func(pb *testing.PB) {
				for pb.Next() {
					mu.Lock()
					candidates = candidates[:0]
					minLoad := uint64(math.MaxUint64)

					for j := range loads {
						load := atomic.LoadUint64(&loads[j])
						if load < minLoad {
							minLoad = load
							candidates = candidates[:0]
							candidates = append(candidates, j)
						} else if load == minLoad {
							candidates = append(candidates, j)
						}
					}

					if len(candidates) > 0 {
						idx := next % uint32(len(candidates))
						next++
						selected := candidates[idx]
						atomic.AddUint64(&loads[selected], 1)
						_ = selected
					}
					mu.Unlock()
				}
			})
		})
	}
}

// BenchmarkOptimisticIncrement benchmarks the optimistic increment pattern
// used to prevent thundering herd.
func BenchmarkOptimisticIncrement(b *testing.B) {
	var counter uint64

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		atomic.AddUint64(&counter, 1)
	}
}

// BenchmarkOptimisticIncrement_Parallel benchmarks optimistic increment
// under concurrent access.
func BenchmarkOptimisticIncrement_Parallel(b *testing.B) {
	var counter uint64

	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		for pb.Next() {
			atomic.AddUint64(&counter, 1)
		}
	})
}

// BenchmarkDecrement simulates the RPC completion decrement.
func BenchmarkDecrement(b *testing.B) {
	var counter uint64
	atomic.StoreUint64(&counter, 1000)

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		atomic.AddUint64(&counter, ^uint64(0))
		if i%1000 == 0 {
			atomic.StoreUint64(&counter, 1000) // refill to avoid underflow
		}
	}
}

// BenchmarkHardSync benchmarks the StoreUint64 used for hard-sync with metadata.
func BenchmarkHardSync(b *testing.B) {
	var counter uint64

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		atomic.StoreUint64(&counter, uint64(i%100))
	}
}

// BenchmarkSliceReset benchmarks the reusable slice reset pattern.
func BenchmarkSliceReset(b *testing.B) {
	slice := make([]int, 0, 100)

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		slice = slice[:0]
		for j := 0; j < 5; j++ {
			slice = append(slice, j)
		}
	}
}

// BenchmarkTimeNow benchmarks time.Now() calls used in latency measurements.
func BenchmarkTimeNow(b *testing.B) {
	for i := 0; i < b.N; i++ {
		_ = time.Now()
	}
}

// BenchmarkTimeSince benchmarks time.Since() calls used in latency measurements.
func BenchmarkTimeSince(b *testing.B) {
	start := time.Now()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		_ = time.Since(start)
	}
}
