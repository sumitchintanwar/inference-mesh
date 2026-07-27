package router_test

import (
	"context"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"google.golang.org/grpc"

	"github.com/username/inferencemesh/gateway/internal/config"
	"github.com/username/inferencemesh/gateway/internal/router"
	"github.com/username/inferencemesh/gateway/internal/worker"
	pb "github.com/username/inferencemesh/gateway/proto/inferencepb"
)

// MockWorkerServer implements InferenceServer and returns immediately.
type MockWorkerServer struct {
	pb.UnimplementedInferenceServer
}

func (s *MockWorkerServer) Generate(ctx context.Context, req *pb.Request) (*pb.Response, error) {
	return &pb.Response{Text: "mock", Latency: 0}, nil
}

func (s *MockWorkerServer) GenerateStream(req *pb.Request, stream pb.Inference_GenerateStreamServer) error {
	stream.Send(&pb.Token{Token: "mock"})
	return nil
}

func (s *MockWorkerServer) HealthCheck(ctx context.Context, req *pb.HealthRequest) (*pb.HealthResponse, error) {
	return &pb.HealthResponse{Status: "SERVING"}, nil
}

// setupGatewayWithMockWorker sets up an in-memory gRPC server and a Gateway router connected to it.
func setupGatewayWithMockWorker(b *testing.B) (http.Handler, func()) {
	lis, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		b.Fatalf("Failed to listen: %v", err)
	}
	
	grpcServer := grpc.NewServer()
	pb.RegisterInferenceServer(grpcServer, &MockWorkerServer{})
	go grpcServer.Serve(lis)

	// Configure worker client to point to our mock server
	cfg := &config.Config{
		WorkerService: lis.Addr().String(),
		APIKeys:       map[string]bool{"bench-key": true},
		RateLimit:     1000000.0,
		RateBurst:     1000000,
	}

	workerClient, err := worker.NewClient(cfg)
	if err != nil {
		b.Fatalf("Failed to create worker client: %v", err)
	}

	// Create Gateway Router
	handler := router.New(cfg, workerClient)

	cleanup := func() {
		grpcServer.Stop()
		workerClient.Close()
	}

	return handler, cleanup
}

// BenchmarkAdmissionLatency_Unary measures the isolated Gateway overhead
// for routing a request all the way to a worker and back (bypassing model execution).
func BenchmarkAdmissionLatency_Unary(b *testing.B) {
	handler, cleanup := setupGatewayWithMockWorker(b)
	defer cleanup()

	reqBody := `{"model": "test", "prompt": "test"}`

	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", strings.NewReader(reqBody))
		req.Header.Set("Authorization", "Bearer bench-key")
		rr := httptest.NewRecorder()

		handler.ServeHTTP(rr, req)

		if rr.Code != http.StatusOK {
			b.Fatalf("Expected 200 OK, got %d", rr.Code)
		}
	}
}

// BenchmarkAdmissionLatency_Parallel measures the same isolated path under contention.
func BenchmarkAdmissionLatency_Parallel(b *testing.B) {
	handler, cleanup := setupGatewayWithMockWorker(b)
	defer cleanup()

	reqBody := `{"model": "test", "prompt": "test"}`

	b.ReportAllocs()
	b.ResetTimer()
	b.RunParallel(func(pb *testing.PB) {
		for pb.Next() {
			req := httptest.NewRequest(http.MethodPost, "/api/v1/generate", strings.NewReader(reqBody))
			req.Header.Set("Authorization", "Bearer bench-key")
			rr := httptest.NewRecorder()

			handler.ServeHTTP(rr, req)
		}
	})
}
