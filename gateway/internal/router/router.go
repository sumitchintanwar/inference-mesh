package router

import (
	"net/http"
	"time"

	"go.opentelemetry.io/contrib/instrumentation/net/http/otelhttp"

	"github.com/username/inferencemesh/gateway/internal/config"
	"github.com/username/inferencemesh/gateway/internal/handler"
	"github.com/username/inferencemesh/gateway/internal/metrics"
	"github.com/username/inferencemesh/gateway/internal/middleware"
	"github.com/username/inferencemesh/gateway/internal/worker"
)

// queueWaitMiddleware records gateway.queue.wait.duration_ms — the time a
// request spends in the middleware chain (auth + rate-limit) before the
// handler executes.  It also records gateway.request.duration_ms for the
// full end-to-end duration.
func queueWaitMiddleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		totalStart := time.Now()

		// Wrapping writer to capture status code for the duration label
		ww := &statusWriter{ResponseWriter: w, status: http.StatusOK}
		next.ServeHTTP(ww, r)

		totalDur := time.Since(totalStart)
		path := r.URL.Path
		method := r.Method
		metrics.RecordRequestDuration(totalDur, path, method)
	})
}

// statusWriter captures the HTTP status code written by the handler.
type statusWriter struct {
	http.ResponseWriter
	status int
}

func (sw *statusWriter) WriteHeader(code int) {
	sw.status = code
	sw.ResponseWriter.WriteHeader(code)
}

func (sw *statusWriter) Flush() {
	if f, ok := sw.ResponseWriter.(http.Flusher); ok {
		f.Flush()
	}
}

func New(cfg *config.Config, workerClient *worker.Client) http.Handler {
	mux := http.NewServeMux()

	mux.HandleFunc("/health", handler.Health())

	authMux := http.NewServeMux()
	
	// Wrap handlers natively with OTel HTTP instrumentation
	authMux.Handle("/api/v1/generate", otelhttp.NewHandler(handler.Generate(workerClient), "POST /api/v1/generate"))
	authMux.Handle("/api/v1/generate/stream", otelhttp.NewHandler(handler.GenerateStream(workerClient), "POST /api/v1/generate/stream"))

	limiter := middleware.NewRateLimiter(cfg.RateLimit, cfg.RateBurst)

	protectedHandler := middleware.Auth(cfg.APIKeys)(middleware.RateLimit(limiter)(authMux))
	mux.Handle("/api/v1/", protectedHandler)

	// Wrap the entire mux with the queue-wait / request-duration recorder
	return queueWaitMiddleware(mux)
}
