package worker_test

import (
	"context"
	"net"
	"testing"
	"time"

	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials/insecure"

	pb "github.com/username/inferencemesh/gateway/proto/inferencepb"
)

// MockWorker implements the InferenceServer for connection testing.
type MockWorker struct {
	pb.UnimplementedInferenceServer
}

func (s *MockWorker) HealthCheck(ctx context.Context, req *pb.HealthRequest) (*pb.HealthResponse, error) {
	return &pb.HealthResponse{Status: "SERVING"}, nil
}

func startMockGoServer(b *testing.B) string {
	lis, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		b.Fatalf("Failed to listen: %v", err)
	}
	
	grpcServer := grpc.NewServer()
	pb.RegisterInferenceServer(grpcServer, &MockWorker{})
	go grpcServer.Serve(lis)

	b.Cleanup(func() {
		grpcServer.Stop()
	})

	return lis.Addr().String()
}

func BenchmarkConnection_Cold(b *testing.B) {
	addr := startMockGoServer(b)

	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		start := time.Now()
		
		conn, err := grpc.Dial(addr, grpc.WithTransportCredentials(insecure.NewCredentials()), grpc.WithBlock())
		if err != nil {
			b.Fatalf("Dial failed: %v", err)
		}
		
		client := pb.NewInferenceClient(conn)
		_, err = client.HealthCheck(context.Background(), &pb.HealthRequest{})
		if err != nil {
			b.Fatalf("Call failed: %v", err)
		}
		
		conn.Close()
		b.ReportMetric(float64(time.Since(start).Microseconds()), "latency-us")
	}
}

func BenchmarkConnection_Warm(b *testing.B) {
	addr := startMockGoServer(b)

	conn, err := grpc.Dial(addr, grpc.WithTransportCredentials(insecure.NewCredentials()), grpc.WithBlock())
	if err != nil {
		b.Fatalf("Dial failed: %v", err)
	}
	defer conn.Close()

	client := pb.NewInferenceClient(conn)
	
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		start := time.Now()
		
		_, err = client.HealthCheck(context.Background(), &pb.HealthRequest{})
		if err != nil {
			b.Fatalf("Call failed: %v", err)
		}
		
		b.ReportMetric(float64(time.Since(start).Microseconds()), "latency-us")
	}
}
