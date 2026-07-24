package worker

import (
	"math"
	"strconv"
	"sync"
	"sync/atomic"
	"time"

	"google.golang.org/grpc/balancer"
	"google.golang.org/grpc/balancer/base"

	"github.com/username/inferencemesh/gateway/internal/metrics"
)

const Name = "least_loaded"

// GetPickerBuilder returns the registered picker builder for testing/benchmarking.
func GetPickerBuilder() balancer.Builder {
	return balancer.Get(Name)
}

func init() {
	// Register the custom load balancer with gRPC
	balancer.Register(base.NewBalancerBuilder(Name, &llPickerBuilder{}, base.Config{HealthCheck: true}))
}

type llPickerBuilder struct{}

func (b *llPickerBuilder) Build(info base.PickerBuildInfo) balancer.Picker {
	if len(info.ReadySCs) == 0 {
		return base.NewErrPicker(balancer.ErrNoSubConnAvailable)
	}

	scs := make([]balancer.SubConn, 0, len(info.ReadySCs))
	for sc := range info.ReadySCs {
		scs = append(scs, sc)
	}

	return &llPicker{
		subConns:   scs,
		loads:      make(map[balancer.SubConn]*uint64),
		candidates: make([]balancer.SubConn, 0, len(info.ReadySCs)),
	}
}

type llPicker struct {
	subConns   []balancer.SubConn
	mu         sync.Mutex
	loads      map[balancer.SubConn]*uint64 // tracks active requests per SubConn
	next       uint32                       // round-robin counter for tie-breaking
	candidates []balancer.SubConn           // reusable slice to avoid heap allocations
}

// Pick intercepts the RPC routing decision.
// It records gateway.worker.selection.duration_ms — the time the least-loaded
// balancer took to select a SubConn.
func (p *llPicker) Pick(info balancer.PickInfo) (balancer.PickResult, error) {
	pickStart := time.Now()

	p.mu.Lock()
	defer p.mu.Unlock()

	// Reset reusable slice to zero length (retains capacity, avoiding allocations)
	p.candidates = p.candidates[:0]
	minLoad := uint64(math.MaxUint64)

	// 1. Find all SubConns tied for the absolute minimum load
	for _, sc := range p.subConns {
		loadPtr, ok := p.loads[sc]
		if !ok {
			val := uint64(0)
			loadPtr = &val
			p.loads[sc] = loadPtr
		}

		currentLoad := atomic.LoadUint64(loadPtr)
		if currentLoad < minLoad {
			minLoad = currentLoad
			p.candidates = p.candidates[:0] // Reset candidates list
			p.candidates = append(p.candidates, sc)
		} else if currentLoad == minLoad {
			p.candidates = append(p.candidates, sc) // Tie
		}
	}

	if len(p.candidates) == 0 {
		return balancer.PickResult{}, balancer.ErrNoSubConnAvailable
	}

	// 2. Deterministic Tie-Breaking (Round-Robin amongst tied candidates)
	idx := p.next % uint32(len(p.candidates))
	p.next++
	selected := p.candidates[idx]

	// 3. Optimistically increment the local load counter to prevent a thundering herd
	loadPtr := p.loads[selected]
	atomic.AddUint64(loadPtr, 1)

	// Record worker selection latency
	metrics.RecordWorkerSelectionDuration(time.Since(pickStart))

	return balancer.PickResult{
		SubConn: selected,
		Done: func(info balancer.DoneInfo) {
			// 4. Decrement local counter when the RPC finishes
			atomic.AddUint64(loadPtr, ^uint64(0))

			// 5. Hard-sync with the absolute truth reported by the Python worker via trailing metadata
			if info.Trailer != nil {
				if vals := info.Trailer.Get("x-active-requests"); len(vals) > 0 {
					if parsed, err := strconv.ParseUint(vals[0], 10, 64); err == nil {
						atomic.StoreUint64(loadPtr, parsed)
					}
				}
			}
		},
	}, nil
}
