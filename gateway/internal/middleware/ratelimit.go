package middleware

import (
	"net/http"
	"strings"
	"sync"
	"time"

	"github.com/username/inferencemesh/gateway/internal/metrics"
)

// tokenBucket implements a fast, thread-safe rate limit algorithm.
type tokenBucket struct {
	tokens     float64
	lastRefill time.Time
	refillRate float64
	burst      float64
	mu         sync.Mutex
}

// allow checks if a token is available, replenishing tokens based on time elapsed.
func (tb *tokenBucket) allow() bool {
	tb.mu.Lock()
	defer tb.mu.Unlock()

	now := time.Now()
	elapsed := now.Sub(tb.lastRefill).Seconds()

	// Replenish tokens
	tb.tokens += elapsed * tb.refillRate
	if tb.tokens > tb.burst {
		tb.tokens = tb.burst // Cap at maximum burst
	}
	tb.lastRefill = now

	// Consume a token if available
	if tb.tokens >= 1.0 {
		tb.tokens -= 1.0
		return true
	}
	return false
}

// RateLimiter manages individual token buckets per API Key.
type RateLimiter struct {
	mu      sync.RWMutex
	buckets map[string]*tokenBucket
	rate    float64
	burst   float64
}

// NewRateLimiter initializes a global rate limiter.
func NewRateLimiter(rate float64, burst int) *RateLimiter {
	return &RateLimiter{
		buckets: make(map[string]*tokenBucket),
		rate:    rate,
		burst:   float64(burst),
	}
}

// getBucket retrieves or lazy-instantiates a token bucket for a specific API key.
func (rl *RateLimiter) getBucket(key string) *tokenBucket {
	rl.mu.RLock()
	bucket, exists := rl.buckets[key]
	rl.mu.RUnlock()

	if !exists {
		rl.mu.Lock()
		defer rl.mu.Unlock()
		// Double-checked locking to avoid race condition on instantiation
		bucket, exists = rl.buckets[key]
		if !exists {
			bucket = &tokenBucket{
				tokens:     rl.burst, // Buckets start completely full
				lastRefill: time.Now(),
				refillRate: rl.rate,
				burst:      rl.burst,
			}
			rl.buckets[key] = bucket
		}
	}
	return bucket
}

// RateLimit is an HTTP middleware that throttles traffic per API key.
// It records gateway.rate_limit.duration_ms and gateway.rate_limit.rejections.total.
func RateLimit(rl *RateLimiter) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			rlStart := time.Now()

			// Extract API key (assuming Auth middleware already validated it)
			authHeader := r.Header.Get("Authorization")
			if authHeader == "" {
				metrics.RecordRateLimitDuration(time.Since(rlStart))
				next.ServeHTTP(w, r)
				return
			}

			parts := strings.Split(authHeader, " ")
			if len(parts) != 2 || parts[0] != "Bearer" {
				metrics.RecordRateLimitDuration(time.Since(rlStart))
				next.ServeHTTP(w, r)
				return
			}
			apiKey := parts[1]

			bucket := rl.getBucket(apiKey)
			if !bucket.allow() {
				metrics.RecordRateLimitDuration(time.Since(rlStart))
				metrics.RecordRateLimitRejection()
				// We return an HTTP 429 Too Many Requests response
				w.Header().Set("Retry-After", "1") // Ask client to wait 1 second
				w.Header().Set("Content-Type", "application/json")
				w.WriteHeader(http.StatusTooManyRequests)
				w.Write([]byte(`{"error": "Too Many Requests"}`))
				return
			}

			metrics.RecordRateLimitDuration(time.Since(rlStart))
			next.ServeHTTP(w, r)
		})
	}
}
