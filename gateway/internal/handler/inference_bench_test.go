package handler_test

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/username/inferencemesh/gateway/internal/handler"
)

// ─────────────────────────────────────────────────────────────────────────────
// Inference Handler Benchmarks
//
// The inference handlers (/api/v1/generate, /api/v1/generate/stream) are the
// hot path for every inference request. We benchmark the components that can
// be isolated without a live gRPC server:
//
//   - JSON request body decoding (GenerateRequest)
//   - JSON response encoding (GenerateResponse)
//   - SSE response writing (streaming tokens)
//   - Request validation (empty model/prompt checks)
//   - HTTP response header setting
//
// The full end-to-end latency including gRPC is measured in the
// server-level benchmarks (end_to_end_bench_test.go).
// ─────────────────────────────────────────────────────────────────────────────

// ── JSON Serialization Benchmarks ──────────────────────────────────────────

func BenchmarkJSON_DecodeGenerateRequest(b *testing.B) {
	body := `{"model":"smollm2-135m","prompt":"What is the meaning of life?"}`

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		var req handler.GenerateRequest
		_ = json.NewDecoder(bytes.NewReader([]byte(body))).Decode(&req)
	}
}

func BenchmarkJSON_DecodeGenerateRequest_LargePrompt(b *testing.B) {
	prompt := strings.Repeat("The quick brown fox jumps over the lazy dog. ", 100)
	body := `{"model":"smollm2-135m","prompt":"` + prompt + `"}`

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		var req handler.GenerateRequest
		_ = json.NewDecoder(bytes.NewReader([]byte(body))).Decode(&req)
	}
}

func BenchmarkJSON_DecodeGenerateRequest_EmptyBody(b *testing.B) {
	body := `{}`

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		var req handler.GenerateRequest
		_ = json.NewDecoder(bytes.NewReader([]byte(body))).Decode(&req)
	}
}

func BenchmarkJSON_EncodeGenerateResponse(b *testing.B) {
	resp := handler.GenerateResponse{Response: "This is a generated response from the model."}

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		_ = json.NewEncoder(httptest.NewRecorder()).Encode(resp)
	}
}

func BenchmarkJSON_EncodeGenerateResponse_Large(b *testing.B) {
	resp := handler.GenerateResponse{Response: strings.Repeat("Response text. ", 500)}

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		_ = json.NewEncoder(httptest.NewRecorder()).Encode(resp)
	}
}

func BenchmarkJSON_MarshalGenerateResponse(b *testing.B) {
	resp := handler.GenerateResponse{Response: "This is a generated response from the model."}

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		_, _ = json.Marshal(resp)
	}
}

// ── Request Validation Benchmarks ──────────────────────────────────────────

func BenchmarkValidation_EmptyModel(b *testing.B) {
	body := `{"model":"","prompt":"test"}`

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		var req handler.GenerateRequest
		_ = json.NewDecoder(bytes.NewReader([]byte(body))).Decode(&req)
		_ = req.Model == "" || req.Prompt == ""
	}
}

func BenchmarkValidation_EmptyPrompt(b *testing.B) {
	body := `{"model":"smollm","prompt":""}`

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		var req handler.GenerateRequest
		_ = json.NewDecoder(bytes.NewReader([]byte(body))).Decode(&req)
		_ = req.Model == "" || req.Prompt == ""
	}
}

func BenchmarkValidation_ValidRequest(b *testing.B) {
	body := `{"model":"smollm2-135m","prompt":"What is the meaning of life?"}`

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		var req handler.GenerateRequest
		_ = json.NewDecoder(bytes.NewReader([]byte(body))).Decode(&req)
		_ = req.Model == "" || req.Prompt == ""
	}
}

// ── SSE Streaming Benchmarks ───────────────────────────────────────────────

func BenchmarkSSE_WriteToken(b *testing.B) {
	w := httptest.NewRecorder()
	token := "Hello"

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		w.Body.Reset()
		w.Body.WriteString("data: ")
		w.Body.WriteString(token)
		w.Body.WriteString("\n\n")
	}
}

func BenchmarkSSE_WriteToken_Flush(b *testing.B) {
	w := httptest.NewRecorder()
	token := "Hello"

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		w.Body.Reset()
		w.Body.WriteString("data: ")
		w.Body.WriteString(token)
		w.Body.WriteString("\n\n")
		w.Flush()
	}
}

func BenchmarkSSE_MultipleTokens(b *testing.B) {
	w := httptest.NewRecorder()
	tokens := []string{"This", " is", " a", " generated", " response", " from", " the", " model."}

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		w.Body.Reset()
		for _, token := range tokens {
			w.Body.WriteString("data: ")
			w.Body.WriteString(token)
			w.Body.WriteString("\n\n")
		}
	}
}

// ── HTTP Response Writing Benchmarks ───────────────────────────────────────

func BenchmarkResponseWriter_JSON(b *testing.B) {
	w := httptest.NewRecorder()
	resp := handler.GenerateResponse{Response: "test response"}

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		w.Body.Reset()
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(resp)
	}
}

func BenchmarkResponseWriter_SSEHeaders(b *testing.B) {
	w := httptest.NewRecorder()

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		w.Header().Set("Content-Type", "text/event-stream")
		w.Header().Set("Cache-Control", "no-cache")
		w.Header().Set("Connection", "keep-alive")
	}
}

func BenchmarkResponseWriter_Error(b *testing.B) {
	w := httptest.NewRecorder()

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		w.Body.Reset()
		w.Code = 0
		http.Error(w, `{"error": "Invalid JSON"}`, http.StatusBadRequest)
	}
}

// ── Combined Decode+Validate+Encode Benchmark ──────────────────────────────

func BenchmarkRequestRoundTrip(b *testing.B) {
	body := `{"model":"smollm2-135m","prompt":"What is the meaning of life?"}`
	w := httptest.NewRecorder()

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		// Decode
		var req handler.GenerateRequest
		_ = json.NewDecoder(bytes.NewReader([]byte(body))).Decode(&req)

		// Validate
		if req.Model == "" || req.Prompt == "" {
			continue
		}

		// Encode response
		w.Body.Reset()
		resp := handler.GenerateResponse{Response: "This is a mock response from the worker."}
		_ = json.NewEncoder(w).Encode(resp)
	}
}

// ── Request Body Size Benchmarks ───────────────────────────────────────────

func BenchmarkJSON_DecodeRequest_SmallPayload(b *testing.B) {
	body := `{"model":"a","prompt":"b"}`

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		var req handler.GenerateRequest
		_ = json.NewDecoder(bytes.NewReader([]byte(body))).Decode(&req)
	}
}

func BenchmarkJSON_DecodeRequest_MediumPayload(b *testing.B) {
	body := `{"model":"smollm2-135m-instruct","prompt":"Explain the theory of relativity in simple terms that a beginner can understand."}`

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		var req handler.GenerateRequest
		_ = json.NewDecoder(bytes.NewReader([]byte(body))).Decode(&req)
	}
}

func BenchmarkJSON_DecodeRequest_LargePayload(b *testing.B) {
	prompt := strings.Repeat("Lorem ipsum dolor sit amet, consectetur adipiscing elit. ", 200)
	body := `{"model":"smollm2-135m-instruct","prompt":"` + prompt + `"}`

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		var req handler.GenerateRequest
		_ = json.NewDecoder(bytes.NewReader([]byte(body))).Decode(&req)
	}
}
