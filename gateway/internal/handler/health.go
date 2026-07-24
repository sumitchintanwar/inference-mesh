package handler

import (
	"encoding/json"
	"net/http"
	"time"

	"github.com/username/inferencemesh/gateway/internal/metrics"
)

// Health handles liveness probe requests.
// It records gateway.health.duration_ms (time to respond to /health).
func Health() http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		if r.Method != http.MethodGet {
			http.Error(w, "Method not allowed", http.StatusMethodNotAllowed)
			return
		}

		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(map[string]string{"status": "healthy"})

		metrics.RecordHealthDuration(time.Since(start))
	}
}
