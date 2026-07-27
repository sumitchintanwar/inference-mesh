package router_test

import (
	"context"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"

	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"

	"github.com/username/inferencemesh/gateway/internal/config"
	"github.com/username/inferencemesh/gateway/internal/router"
	"github.com/username/inferencemesh/gateway/internal/worker"
	pb "github.com/username/inferencemesh/gateway/proto/inferencepb"
)

// FlakyWorkerServer simulates a worker that crashes/fails on the first attempt,
// forcing the Gateway's gRPC retry policy to kick in.
type FlakyWorkerServer struct {
	pb.UnimplementedInferenceServer
	attempts int32
}

func (s *FlakyWorkerServer) Generate(ctx context.Context, req *pb.Request) (*pb.Response, error) {
	attempt := atomic.AddInt32(&s.attempts, 1)
	if attempt%2 != 0 {
		// Simulate a crash / unavailable error on odd attempts
		return nil, status.Error(codes.Unavailable, "worker crashed")
	}
	// Succeed on even attempts (the retry)
	return &pb.Response{Text: "recovered", Latency: 0}, nil
}

func setupGatewayWithFlakyWorker(b *testing.B) (http.Handler, func()) {
	lis, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		b.Fatalf("Failed to listen: %v", err)
	}
	
	grpcServer := grpc.NewServer()
	pb.RegisterInferenceServer(grpcServer, &FlakyWorkerServer{})
	go grpcServer.Serve(lis)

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

	handler := router.New(cfg, workerClient)

	cleanup := func() {
		grpcServer.Stop()
		workerClient.Close()
	}

	return handler, cleanup
}

// BenchmarkRecoveryLatency measures the time it takes for a request to successfully
// complete when the first attempt hits a crashed worker and requires a gRPC retry.
func BenchmarkRecoveryLatency(b *testing.B) {
	handler, cleanup := setupGatewayWithFlakyWorker(b)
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
			b.Fatalf("Expected 200 OK after retry, got %d", rr.Code)
		}
	}
}
