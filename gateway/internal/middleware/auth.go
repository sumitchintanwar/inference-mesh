package middleware

import (
	"net/http"
	"strings"
	"time"

	"go.opentelemetry.io/otel"

	"github.com/username/inferencemesh/gateway/internal/metrics"
)

// Auth is a middleware that verifies Bearer API keys.
// It records gateway.auth.duration_ms (time to validate the token).
func Auth(validKeys map[string]bool) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			authStart := time.Now()

			// Start an authentication span
			ctx, span := otel.Tracer("gateway").Start(r.Context(), "authentication")
			defer span.End()

			authHeader := r.Header.Get("Authorization")
			if authHeader == "" {
				metrics.RecordAuthDuration(time.Since(authStart), false)
				http.Error(w, `{"error": "Unauthorized: Missing Authorization header"}`, http.StatusUnauthorized)
				return
			}

			parts := strings.Split(authHeader, " ")
			if len(parts) != 2 || parts[0] != "Bearer" {
				metrics.RecordAuthDuration(time.Since(authStart), false)
				http.Error(w, `{"error": "Unauthorized: Invalid token format"}`, http.StatusUnauthorized)
				return
			}

			key := parts[1]
			if !validKeys[key] {
				metrics.RecordAuthDuration(time.Since(authStart), false)
				http.Error(w, `{"error": "Unauthorized: Invalid API key"}`, http.StatusUnauthorized)
				return
			}

			metrics.RecordAuthDuration(time.Since(authStart), true)

			// Pass the enriched context down the chain
			next.ServeHTTP(w, r.WithContext(ctx))
		})
	}
}
