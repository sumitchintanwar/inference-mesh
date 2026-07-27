package handler

import (
	"encoding/json"
	"fmt"
	"log/slog"
	"net/http"
	"time"

	"github.com/google/uuid"
	"go.opentelemetry.io/otel"

	"github.com/username/inferencemesh/gateway/internal/metrics"
	"github.com/username/inferencemesh/gateway/internal/worker"
)

type GenerateRequest struct {
	Model  string `json:"model"`
	Prompt string `json:"prompt"`
}

type GenerateResponse struct {
	Response string `json:"response"`
}

// Generate handles unary inference requests.
// Metrics recorded:
//   - gateway.request.duration_ms (end-to-end, from handler entry to response written)
//   - gateway.gateway.processing.duration_ms (time spent in handler logic, excluding middleware)
func Generate(workerClient *worker.Client) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		reqID := uuid.New().String()
		logger := slog.With("request_id", reqID)
		
		tracer := otel.Tracer("gateway")
		ctx := r.Context()

		handlerStart := time.Now()

		valCtx, valSpan := tracer.Start(ctx, "request validation")
		var req GenerateRequest
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			valSpan.End()
			logger.Warn("Invalid JSON received", "error", err.Error(), "status_code", http.StatusBadRequest)
			http.Error(w, `{"error": "Invalid JSON"}`, http.StatusBadRequest)
			return
		}
		if req.Model == "" || req.Prompt == "" {
			valSpan.End()
			logger.Warn("Missing model or prompt", "status_code", http.StatusBadRequest)
			http.Error(w, `{"error": "Missing model or prompt"}`, http.StatusBadRequest)
			return
		}
		valSpan.End()

		logger.Info("Executing inference request", "model", req.Model)

		respText, err := workerClient.Generate(valCtx, reqID, req.Model, req.Prompt)
		if err != nil {
			metrics.RecordGatewayProcessingDuration(time.Since(handlerStart), "/api/v1/generate")
			logger.Error("Worker inference failed", "error", err.Error(), "status_code", http.StatusInternalServerError)
			http.Error(w, `{"error": "Worker inference failed"}`, http.StatusInternalServerError)
			return
		}

		_, respSpan := tracer.Start(valCtx, "response generation")
		defer respSpan.End()

		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(GenerateResponse{Response: respText})

		metrics.RecordGatewayProcessingDuration(time.Since(handlerStart), "/api/v1/generate")
	}
}

// GenerateStream handles server-streaming inference requests.
// Metrics recorded:
//   - gateway.request.duration_ms (end-to-end, from handler entry to stream close)
//   - gateway.gateway.processing.duration_ms (time spent in handler logic)
//   - gateway.streaming.first_token.duration_ms (time to first flushed token)
//   - gateway.streaming.total.duration_ms (total streaming wall-clock time)
func GenerateStream(workerClient *worker.Client) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		reqID := uuid.New().String()
		logger := slog.With("request_id", reqID)

		tracer := otel.Tracer("gateway")
		ctx := r.Context()

		handlerStart := time.Now()

		valCtx, valSpan := tracer.Start(ctx, "request validation")
		var req GenerateRequest
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			valSpan.End()
			logger.Warn("Invalid JSON received", "error", err.Error(), "status_code", http.StatusBadRequest)
			http.Error(w, `{"error": "Invalid JSON"}`, http.StatusBadRequest)
			return
		}
		if req.Model == "" || req.Prompt == "" {
			valSpan.End()
			logger.Warn("Missing model or prompt", "status_code", http.StatusBadRequest)
			http.Error(w, `{"error": "Missing model or prompt"}`, http.StatusBadRequest)
			return
		}
		valSpan.End()

		logger.Info("Executing streaming inference request", "model", req.Model)

		tokenChan, errChan, err := workerClient.GenerateStream(valCtx, reqID, req.Model, req.Prompt)
		if err != nil {
			metrics.RecordGatewayProcessingDuration(time.Since(handlerStart), "/api/v1/generate/stream")
			logger.Error("Worker streaming inference failed to start", "error", err.Error(), "status_code", http.StatusInternalServerError)
			http.Error(w, `{"error": "Worker inference failed"}`, http.StatusInternalServerError)
			return
		}

		w.Header().Set("Content-Type", "text/event-stream")
		w.Header().Set("Cache-Control", "no-cache")
		w.Header().Set("Connection", "keep-alive")

		flusher, ok := w.(http.Flusher)
		if !ok {
			metrics.RecordGatewayProcessingDuration(time.Since(handlerStart), "/api/v1/generate/stream")
			logger.Error("Streaming unsupported by ResponseWriter", "status_code", http.StatusInternalServerError)
			http.Error(w, "Streaming unsupported", http.StatusInternalServerError)
			return
		}

		_, streamSpan := tracer.Start(valCtx, "response streaming generation")
		defer streamSpan.End()

		firstFlushRecorded := false
		streamingStart := time.Now()

		for {
			select {
			case <-r.Context().Done():
				logger.Debug("Client disconnected, aborting stream")
				return
			case err := <-errChan:
				if err != nil {
					logger.Error("Stream broken during generation", "error", err.Error())
					fmt.Fprintf(w, "data: {\"error\": \"stream broken\"}\n\n")
					flusher.Flush()
				}
				return
			case token, ok := <-tokenChan:
				if !ok {
					logger.Info("Streaming inference completed", "model", req.Model)
					return
				}
				tokenBytes, _ := json.Marshal(map[string]string{"text": token})
				fmt.Fprintf(w, "data: %s\n\n", string(tokenBytes))
				flusher.Flush()

				// Record time-to-first-flush at the HTTP handler level
				if !firstFlushRecorded {
					firstFlushRecorded = true
					firstTokenDur := time.Since(streamingStart)
					metrics.RecordStreamingFirstToken(firstTokenDur, req.Model)
				}
			}
		}
	}
}
