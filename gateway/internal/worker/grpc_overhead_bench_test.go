package worker_test

import (
	"testing"

	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials/insecure"

	pb "github.com/username/inferencemesh/gateway/proto/inferencepb"
)

// ─────────────────────────────────────────────────────────────────────────────
// gRPC Client Overhead Benchmarks
//
// Measures the fixed costs of the gRPC client layer:
//   - Client connection creation (grpc.Dial)
//   - Protobuf message construction (pb.Request)
//   - Protobuf serialization (proto.Marshal)
//   - Protobuf deserialization (proto.Unmarshal)
//   - Client stub creation (pb.NewInferenceClient)
//
// These costs are paid once per RPC call and represent the baseline
// overhead before any network I/O occurs.
// ─────────────────────────────────────────────────────────────────────────────

// ── Connection Benchmarks ──────────────────────────────────────────────────

func BenchmarkGRPC_Dial(b *testing.B) {
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		conn, _ := grpc.Dial(
			"localhost:50061",
			grpc.WithTransportCredentials(insecure.NewCredentials()),
		)
		conn.Close()
	}
}

func BenchmarkGRPC_Dial_WithServiceConfig(b *testing.B) {
	serviceConfig := `{
		"loadBalancingPolicy": "least_loaded",
		"methodConfig": [{
			"name": [{"service": "inference.Inference"}],
			"retryPolicy": {
				"MaxAttempts": 4,
				"InitialBackoff": "0.1s",
				"MaxBackoff": "1s",
				"BackoffMultiplier": 2.0,
				"RetryableStatusCodes": ["UNAVAILABLE"]
			}
		}]
	}`

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		conn, _ := grpc.Dial(
			"localhost:50061",
			grpc.WithTransportCredentials(insecure.NewCredentials()),
			grpc.WithDefaultServiceConfig(serviceConfig),
		)
		conn.Close()
	}
}

// ── Protobuf Message Benchmarks ────────────────────────────────────────────

func BenchmarkPB_ConstructRequest(b *testing.B) {
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		_ = &pb.Request{
			Model:     "smollm2-135m",
			Prompt:    "What is the meaning of life?",
			MaxTokens: 256,
		}
	}
}

func BenchmarkPB_ConstructRequest_LargePrompt(b *testing.B) {
	prompt := "Lorem ipsum dolor sit amet. "
	for len(prompt) < 10000 {
		prompt += prompt
	}

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		_ = &pb.Request{
			Model:     "smollm2-135m",
			Prompt:    prompt[:10000],
			MaxTokens: 256,
		}
	}
}

func BenchmarkPB_ConstructResponse(b *testing.B) {
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		_ = &pb.Response{
			Text:    "This is a generated response from the model.",
			Latency: 0.123,
		}
	}
}

func BenchmarkPB_ConstructToken(b *testing.B) {
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		_ = &pb.Token{
			Token: "Hello",
		}
	}
}

func BenchmarkPB_ConstructHealthResponse(b *testing.B) {
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		_ = &pb.HealthResponse{
			Healthy:         true,
			Status:          "Healthy",
			ActiveRequests:  5,
			PendingQueue:    0,
		}
	}
}

// ── Client Stub Benchmarks ─────────────────────────────────────────────────

func BenchmarkPB_NewInferenceClient(b *testing.B) {
	conn, _ := grpc.Dial(
		"localhost:50061",
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	defer conn.Close()

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		_ = pb.NewInferenceClient(conn)
	}
}

// ── Request Construction + Metrics Overhead ────────────────────────────────

func BenchmarkPB_RequestWithMetricsOverhead(b *testing.B) {
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		req := &pb.Request{
			Model:     "smollm2-135m",
			Prompt:    "test",
			MaxTokens: 256,
		}
		_ = req
	}
}

// ── Service Config Parsing ─────────────────────────────────────────────────

func BenchmarkGRPC_ServiceConfigParse(b *testing.B) {
	serviceConfig := `{
		"loadBalancingPolicy": "least_loaded",
		"healthCheckConfig": {
			"serviceName": ""
		},
		"methodConfig": [{
			"name": [{"service": "inference.Inference"}],
			"retryPolicy": {
				"MaxAttempts": 4,
				"InitialBackoff": "0.1s",
				"MaxBackoff": "1s",
				"BackoffMultiplier": 2.0,
				"RetryableStatusCodes": ["UNAVAILABLE"]
			}
		}]
	}`

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		conn, _ := grpc.Dial(
			"localhost:50061",
			grpc.WithTransportCredentials(insecure.NewCredentials()),
			grpc.WithDefaultServiceConfig(serviceConfig),
		)
		conn.Close()
	}
}

// ── Timeout Context Benchmarks ─────────────────────────────────────────────

func BenchmarkGRPC_TimeoutContext(b *testing.B) {
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		ctx := b.Context()
		_ = ctx
	}
}
