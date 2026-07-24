package worker_test

import (
	"bufio"
	"context"
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"sort"
	"strings"
	"sync"
	"testing"
	"time"

	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/protobuf/proto"

	pb "github.com/username/inferencemesh/gateway/proto/inferencepb"
)

// ─────────────────────────────────────────────────────────────────────────────
// Go ↔ Python gRPC Communication Benchmarks
//
// These benchmarks measure the full communication path between the Go
// gateway and a Python gRPC worker. A lightweight Python benchmark server
// (bench_server.py) is started as a subprocess for each benchmark suite.
//
// Metrics measured:
//   - Connection establishment time (TCP + gRPC handshake)
//   - Request/Response serialization (protobuf encode/decode)
//   - Network latency (round-trip without serialization)
//   - gRPC latency (full round-trip: serialize → send → Python → recv → deserialize)
//   - P50, P95, P99, max latency
//   - Streaming first-token latency
//   - Streaming total duration
//   - Streaming tokens/sec
//   - Connection reuse (warm vs cold)
//   - Concurrent streams (N parallel RPCs)
//   - Maximum throughput (requests/sec)
//   - Request overhead (gRPC vs raw TCP)
//   - Streaming overhead (gRPC streaming vs unary)
// ─────────────────────────────────────────────────────────────────────────────

// ============================================================================
// Test Infrastructure
// ============================================================================

// benchServer manages the Python gRPC benchmark server lifecycle.
type benchServer struct {
	cmd    *exec.Cmd
	port   int
	cancel context.CancelFunc
}

func startBenchServer(b *testing.B, tokens int) *benchServer {
	b.Helper()

	python := "python3"
	if p := os.Getenv("PYTHON"); p != "" {
		python = p
	}

	workersDir := filepath.Join("..", "..", "..", "workers")
	serverScript := filepath.Join(workersDir, "bench_server.py")

	if _, err := os.Stat(serverScript); os.IsNotExist(err) {
		b.Skipf("bench_server.py not found at %s", serverScript)
	}

	absServerScript, err := filepath.Abs(serverScript)
	if err != nil {
		b.Fatalf("Failed to resolve absolute path: %v", err)
	}

	ctx, cancel := context.WithCancel(context.Background())
	cmd := exec.CommandContext(ctx, python, absServerScript,
		"--port", "0",
		"--tokens", fmt.Sprintf("%d", tokens),
		"--workers", "16",
	)
	cmd.Dir = workersDir
	cmd.Env = append(os.Environ(), "GRPC_VERBOSITY=ERROR")

	stdout, err := cmd.StdoutPipe()
	if err != nil {
		cancel()
		b.Fatalf("Failed to create stdout pipe: %v", err)
	}
	cmd.Stderr = os.Stderr

	if err := cmd.Start(); err != nil {
		cancel()
		b.Fatalf("Failed to start bench server: %v", err)
	}

	// Wait for READY:port signal
	scanner := bufio.NewScanner(stdout)
	deadline := time.Now().Add(15 * time.Second)
	for time.Now().Before(deadline) {
		if scanner.Scan() {
			line := strings.TrimSpace(scanner.Text())
			if strings.HasPrefix(line, "READY:") {
				port := 0
				fmt.Sscanf(line, "READY:%d", &port)
				if port > 0 {
					s := &benchServer{cmd: cmd, port: port, cancel: cancel}
					b.Cleanup(func() { s.stop() })
					return s
				}
			}
		}
		time.Sleep(50 * time.Millisecond)
	}

	cancel()
	b.Fatalf("Server did not become ready within 15s")
	return nil
}

func (s *benchServer) stop() {
	if s.cancel != nil {
		s.cancel()
	}
	if s.cmd != nil && s.cmd.Process != nil {
		s.cmd.Process.Kill()
		s.cmd.Wait()
	}
}

func (s *benchServer) addr() string {
	return fmt.Sprintf("localhost:%d", s.port)
}

// ============================================================================
// Latency Helpers
// ============================================================================

type latencyResult struct {
	times []time.Duration
}

func (r *latencyResult) sorted() []time.Duration {
	s := make([]time.Duration, len(r.times))
	copy(s, r.times)
	sort.Slice(s, func(i, j int) bool { return s[i] < s[j] })
	return s
}

func (r *latencyResult) mean() time.Duration {
	if len(r.times) == 0 {
		return 0
	}
	var total time.Duration
	for _, t := range r.times {
		total += t
	}
	return total / time.Duration(len(r.times))
}

func (r *latencyResult) p50() time.Duration {
	s := r.sorted()
	return s[len(s)*50/100]
}

func (r *latencyResult) p95() time.Duration {
	s := r.sorted()
	return s[len(s)*95/100]
}

func (r *latencyResult) p99() time.Duration {
	s := r.sorted()
	return s[len(s)*99/100]
}

func (r *latencyResult) max() time.Duration {
	s := r.sorted()
	return s[len(s)-1]
}

func (r *latencyResult) min() time.Duration {
	s := r.sorted()
	return s[0]
}

func (r *latencyResult) report(b *testing.B, label string) {
	b.Helper()
	if len(r.times) == 0 {
		return
	}
	b.ReportMetric(float64(r.mean().Microseconds()), label+".mean-us")
	b.ReportMetric(float64(r.p50().Microseconds()), label+".p50-us")
	b.ReportMetric(float64(r.p95().Microseconds()), label+".p95-us")
	b.ReportMetric(float64(r.p99().Microseconds()), label+".p99-us")
	b.ReportMetric(float64(r.max().Microseconds()), label+".max-us")
}

// ============================================================================
// 1. Connection Establishment Benchmark
// ============================================================================

func BenchmarkConnEstablishment(b *testing.B) {
	srv := startBenchServer(b, 1)

	times := make([]time.Duration, 0, b.N)
	for i := 0; i < b.N; i++ {
		start := time.Now()
		conn, err := grpc.NewClient(srv.addr(),
			grpc.WithTransportCredentials(insecure.NewCredentials()),
		)
		if err != nil {
			b.Fatalf("Dial failed: %v", err)
		}
		// Force connection establishment
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		pb.NewInferenceClient(conn).HealthCheck(ctx, &pb.HealthRequest{})
		cancel()
		conn.Close()
		times = append(times, time.Since(start))
	}

	r := &latencyResult{times: times}
	r.report(b, "conn_establish")
	b.ReportMetric(float64(len(times))/b.Elapsed().Seconds(), "conn/s")
}

// BenchmarkConnEstablishment_Cold measures fresh TCP + gRPC handshake.
func BenchmarkConnEstablishment_Cold(b *testing.B) {
	srv := startBenchServer(b, 1)

	times := make([]time.Duration, 0, b.N)
	for i := 0; i < b.N; i++ {
		start := time.Now()
		conn, err := grpc.NewClient(srv.addr(),
			grpc.WithTransportCredentials(insecure.NewCredentials()),
			grpc.WithBlock(),
		)
		if err != nil {
			b.Fatalf("Dial failed: %v", err)
		}
		times = append(times, time.Since(start))
		conn.Close()
		// Small delay to let port release
		time.Sleep(10 * time.Millisecond)
	}

	r := &latencyResult{times: times}
	r.report(b, "cold_conn")
}

// BenchmarkConnEstablishment_Warm measures reusing a pre-established connection.
func BenchmarkConnEstablishment_Warm(b *testing.B) {
	srv := startBenchServer(b, 1)

	conn, err := grpc.NewClient(srv.addr(),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	if err != nil {
		b.Fatalf("Dial failed: %v", err)
	}
	defer conn.Close()

	// Warm up
	ctx := context.Background()
	pb.NewInferenceClient(conn).HealthCheck(ctx, &pb.HealthRequest{})

	times := make([]time.Duration, 0, b.N)
	for i := 0; i < b.N; i++ {
		start := time.Now()
		pb.NewInferenceClient(conn).HealthCheck(ctx, &pb.HealthRequest{})
		times = append(times, time.Since(start))
	}

	r := &latencyResult{times: times}
	r.report(b, "warm_conn")
}

// ============================================================================
// 2. Protobuf Serialization Benchmarks
// ============================================================================

func BenchmarkPB_SerializeRequest(b *testing.B) {
	req := &pb.Request{
		Model:     "smollm2-135m",
		Prompt:    "What is the meaning of life? Explain in detail.",
		MaxTokens: 256,
	}

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		_, _ = proto.Marshal(req)
	}
}

func BenchmarkPB_SerializeRequest_Large(b *testing.B) {
	prompt := strings.Repeat("The quick brown fox jumps over the lazy dog. ", 200)
	req := &pb.Request{
		Model:     "smollm2-135m",
		Prompt:    prompt,
		MaxTokens: 256,
	}

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		_, _ = proto.Marshal(req)
	}
}

func BenchmarkPB_DeserializeRequest(b *testing.B) {
	req := &pb.Request{
		Model:     "smollm2-135m",
		Prompt:    "What is the meaning of life?",
		MaxTokens: 256,
	}
	data, _ := proto.Marshal(req)

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		decoded := &pb.Request{}
		_ = proto.Unmarshal(data, decoded)
	}
}

func BenchmarkPB_SerializeResponse(b *testing.B) {
	resp := &pb.Response{
		Text:    "This is a generated response from the model. It contains multiple sentences.",
		Latency: 0.123456,
	}

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		_, _ = proto.Marshal(resp)
	}
}

func BenchmarkPB_DeserializeResponse(b *testing.B) {
	resp := &pb.Response{
		Text:    "This is a generated response from the model.",
		Latency: 0.123,
	}
	data, _ := proto.Marshal(resp)

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		decoded := &pb.Response{}
		_ = proto.Unmarshal(data, decoded)
	}
}

func BenchmarkPB_SerializeToken(b *testing.B) {
	token := &pb.Token{Token: "Hello"}

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		_, _ = proto.Marshal(token)
	}
}

func BenchmarkPB_DeserializeToken(b *testing.B) {
	token := &pb.Token{Token: "Hello"}
	data, _ := proto.Marshal(token)

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		decoded := &pb.Token{}
		_ = proto.Unmarshal(data, decoded)
	}
}

// ============================================================================
// 3. Unary gRPC Latency Benchmarks
// ============================================================================

func BenchmarkGRPC_UnaryLatency(b *testing.B) {
	srv := startBenchServer(b, 1)

	conn, err := grpc.NewClient(srv.addr(),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	if err != nil {
		b.Fatalf("Dial failed: %v", err)
	}
	defer conn.Close()

	client := pb.NewInferenceClient(conn)
	ctx := context.Background()

	// Warmup
	for i := 0; i < 10; i++ {
		client.HealthCheck(ctx, &pb.HealthRequest{})
	}

	times := make([]time.Duration, 0, b.N)
	for i := 0; i < b.N; i++ {
		start := time.Now()
		_, err := client.Generate(ctx, &pb.Request{
			Model:     "bench",
			Prompt:    "test",
			MaxTokens: 10,
		})
		if err != nil {
			b.Fatalf("Generate failed: %v", err)
		}
		times = append(times, time.Since(start))
	}

	r := &latencyResult{times: times}
	r.report(b, "unary")
	b.ReportMetric(float64(len(times))/b.Elapsed().Seconds(), "rps")
}

// BenchmarkGRPC_UnaryLatency_WithPayload measures latency with realistic payload sizes.
func BenchmarkGRPC_UnaryLatency_WithPayload(b *testing.B) {
	srv := startBenchServer(b, 1)

	conn, err := grpc.NewClient(srv.addr(),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	if err != nil {
		b.Fatalf("Dial failed: %v", err)
	}
	defer conn.Close()

	client := pb.NewInferenceClient(conn)
	ctx := context.Background()

	prompt := strings.Repeat("Explain quantum computing in simple terms. ", 10)

	// Warmup
	for i := 0; i < 10; i++ {
		client.Generate(ctx, &pb.Request{Model: "bench", Prompt: prompt, MaxTokens: 256})
	}

	times := make([]time.Duration, 0, b.N)
	for i := 0; i < b.N; i++ {
		start := time.Now()
		_, err := client.Generate(ctx, &pb.Request{
			Model:     "bench",
			Prompt:    prompt,
			MaxTokens: 256,
		})
		if err != nil {
			b.Fatalf("Generate failed: %v", err)
		}
		times = append(times, time.Since(start))
	}

	r := &latencyResult{times: times}
	r.report(b, "unary_payload")
}

// BenchmarkGRPC_HealthCheck measures the cheapest possible RPC.
func BenchmarkGRPC_HealthCheck(b *testing.B) {
	srv := startBenchServer(b, 1)

	conn, err := grpc.NewClient(srv.addr(),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	if err != nil {
		b.Fatalf("Dial failed: %v", err)
	}
	defer conn.Close()

	client := pb.NewInferenceClient(conn)
	ctx := context.Background()

	// Warmup
	for i := 0; i < 10; i++ {
		client.HealthCheck(ctx, &pb.HealthRequest{})
	}

	times := make([]time.Duration, 0, b.N)
	for i := 0; i < b.N; i++ {
		start := time.Now()
		_, err := client.HealthCheck(ctx, &pb.HealthRequest{})
		if err != nil {
			b.Fatalf("HealthCheck failed: %v", err)
		}
		times = append(times, time.Since(start))
	}

	r := &latencyResult{times: times}
	r.report(b, "healthcheck")
	b.ReportMetric(float64(len(times))/b.Elapsed().Seconds(), "rps")
}

// ============================================================================
// 4. Streaming gRPC Benchmarks
// ============================================================================

func BenchmarkGRPC_StreamFirstToken(b *testing.B) {
	srv := startBenchServer(b, 10)

	conn, err := grpc.NewClient(srv.addr(),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	if err != nil {
		b.Fatalf("Dial failed: %v", err)
	}
	defer conn.Close()

	client := pb.NewInferenceClient(conn)
	ctx := context.Background()

	// Warmup
	for i := 0; i < 5; i++ {
		stream, _ := client.GenerateStream(ctx, &pb.Request{Model: "bench", Prompt: "warmup", MaxTokens: 10})
		for {
			if _, err := stream.Recv(); err != nil {
				break
			}
		}
	}

	times := make([]time.Duration, 0, b.N)
	for i := 0; i < b.N; i++ {
		start := time.Now()
		stream, err := client.GenerateStream(ctx, &pb.Request{
			Model:     "bench",
			Prompt:    "test",
			MaxTokens: 10,
		})
		if err != nil {
			b.Fatalf("Stream failed: %v", err)
		}
		// Read first token
		_, err = stream.Recv()
		firstTokenTime := time.Since(start)
		if err != nil {
			b.Fatalf("Recv failed: %v", err)
		}
		times = append(times, firstTokenTime)
		// Drain remaining
		for {
			if _, err := stream.Recv(); err != nil {
				break
			}
		}
	}

	r := &latencyResult{times: times}
	r.report(b, "stream_first_token")
}

func BenchmarkGRPC_StreamTotalDuration(b *testing.B) {
	for _, numTokens := range []int{5, 10, 50} {
		b.Run(fmt.Sprintf("tokens=%d", numTokens), func(b *testing.B) {
			srv := startBenchServer(b, numTokens)

			conn, err := grpc.NewClient(srv.addr(),
				grpc.WithTransportCredentials(insecure.NewCredentials()),
			)
			if err != nil {
				b.Fatalf("Dial failed: %v", err)
			}
			defer conn.Close()

			client := pb.NewInferenceClient(conn)
			ctx := context.Background()

			times := make([]time.Duration, 0, b.N)
			tokenCounts := make([]int, 0, b.N)

			for i := 0; i < b.N; i++ {
				start := time.Now()
				stream, err := client.GenerateStream(ctx, &pb.Request{
					Model:     "bench",
					Prompt:    "test",
					MaxTokens: int32(numTokens),
				})
				if err != nil {
					b.Fatalf("Stream failed: %v", err)
				}
				count := 0
				for {
					_, err := stream.Recv()
					if err != nil {
						break
					}
					count++
				}
				times = append(times, time.Since(start))
				tokenCounts = append(tokenCounts, count)
			}

			r := &latencyResult{times: times}
			r.report(b, "stream_total")

			totalTokens := 0
			for _, c := range tokenCounts {
				totalTokens += c
			}
			totalTime := time.Duration(0)
			for _, t := range times {
				totalTime += t
			}
			if totalTime > 0 {
				tokensPerSec := float64(totalTokens) / totalTime.Seconds()
				b.ReportMetric(tokensPerSec, "tokens/s")
			}
		})
	}
}

func BenchmarkGRPC_StreamWithDelay(b *testing.B) {
	srv := startBenchServer(b, 10)

	conn, err := grpc.NewClient(srv.addr(),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	if err != nil {
		b.Fatalf("Dial failed: %v", err)
	}
	defer conn.Close()

	client := pb.NewInferenceClient(conn)
	ctx := context.Background()

	times := make([]time.Duration, 0, b.N)
	for i := 0; i < b.N; i++ {
		start := time.Now()
		stream, err := client.GenerateStream(ctx, &pb.Request{
			Model:     "bench",
			Prompt:    "test",
			MaxTokens: 10,
		})
		if err != nil {
			b.Fatalf("Stream failed: %v", err)
		}
		for {
			if _, err := stream.Recv(); err != nil {
				break
			}
		}
		times = append(times, time.Since(start))
	}

	r := &latencyResult{times: times}
	r.report(b, "stream_delay")
}

// ============================================================================
// 5. Connection Reuse Benchmarks
// ============================================================================

func BenchmarkGRPC_ConnectionReuse(b *testing.B) {
	srv := startBenchServer(b, 1)

	times := make([]time.Duration, 0, b.N)
	for i := 0; i < b.N; i++ {
		conn, err := grpc.NewClient(srv.addr(),
			grpc.WithTransportCredentials(insecure.NewCredentials()),
		)
		if err != nil {
			b.Fatalf("Dial failed: %v", err)
		}

		client := pb.NewInferenceClient(conn)
		ctx := context.Background()

		start := time.Now()
		_, err = client.Generate(ctx, &pb.Request{Model: "bench", Prompt: "test", MaxTokens: 10})
		if err != nil {
			b.Fatalf("Generate failed: %v", err)
		}
		times = append(times, time.Since(start))
		conn.Close()
	}

	r := &latencyResult{times: times}
	r.report(b, "no_reuse")
}

func BenchmarkGRPC_ConnectionReuse_Shared(b *testing.B) {
	srv := startBenchServer(b, 1)

	conn, err := grpc.NewClient(srv.addr(),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	if err != nil {
		b.Fatalf("Dial failed: %v", err)
	}
	defer conn.Close()

	client := pb.NewInferenceClient(conn)
	ctx := context.Background()

	times := make([]time.Duration, 0, b.N)
	for i := 0; i < b.N; i++ {
		start := time.Now()
		_, err := client.Generate(ctx, &pb.Request{Model: "bench", Prompt: "test", MaxTokens: 10})
		if err != nil {
			b.Fatalf("Generate failed: %v", err)
		}
		times = append(times, time.Since(start))
	}

	r := &latencyResult{times: times}
	r.report(b, "reused")
	rFirst := &latencyResult{times: times[:1]}
	rFirst.report(b, "first_reused")
}

// ============================================================================
// 6. Concurrent Streams Benchmarks
// ============================================================================

func BenchmarkGRPC_ConcurrentStreams(b *testing.B) {
	for _, concurrency := range []int{1, 2, 4, 8, 16, 32} {
		b.Run(fmt.Sprintf("concurrency=%d", concurrency), func(b *testing.B) {
			srv := startBenchServer(b, 10)

			conn, err := grpc.NewClient(srv.addr(),
				grpc.WithTransportCredentials(insecure.NewCredentials()),
			)
			if err != nil {
				b.Fatalf("Dial failed: %v", err)
			}
			defer conn.Close()

			client := pb.NewInferenceClient(conn)
			ctx := context.Background()

			// Warmup
			var wg sync.WaitGroup
			for c := 0; c < concurrency; c++ {
				wg.Add(1)
				go func() {
					defer wg.Done()
					for i := 0; i < 5; i++ {
						client.Generate(ctx, &pb.Request{Model: "bench", Prompt: "warmup", MaxTokens: 10})
					}
				}()
			}
			wg.Wait()

			times := make([]time.Duration, 0, b.N)
			var mu sync.Mutex

			b.ResetTimer()
			b.RunParallel(func(pbb *testing.PB) {
				localTimes := make([]time.Duration, 0, b.N/concurrency+1)
				for pbb.Next() {
					start := time.Now()
					_, err := client.Generate(ctx, &pb.Request{
						Model:     "bench",
						Prompt:    "test",
						MaxTokens: 10,
					})
					if err != nil {
						continue
					}
					localTimes = append(localTimes, time.Since(start))
				}
				mu.Lock()
				times = append(times, localTimes...)
				mu.Unlock()
			})

			r := &latencyResult{times: times}
			r.report(b, "concurrent")
			b.ReportMetric(float64(len(times))/b.Elapsed().Seconds(), "rps")
		})
	}
}

func BenchmarkGRPC_ConcurrentStreams_ClientSide(b *testing.B) {
	srv := startBenchServer(b, 10)

	conn, err := grpc.NewClient(srv.addr(),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	if err != nil {
		b.Fatalf("Dial failed: %v", err)
	}
	defer conn.Close()

	client := pb.NewInferenceClient(conn)
	ctx := context.Background()

	concurrency := 16
	times := make([]time.Duration, 0, b.N)
	var mu sync.Mutex

	b.ResetTimer()
	b.RunParallel(func(pbb *testing.PB) {
		localTimes := make([]time.Duration, 0, b.N/concurrency+1)
		for pbb.Next() {
			start := time.Now()
			stream, err := client.GenerateStream(ctx, &pb.Request{
				Model:     "bench",
				Prompt:    "test",
				MaxTokens: 10,
			})
			if err != nil {
				continue
			}
			for {
				if _, err := stream.Recv(); err != nil {
					break
				}
			}
			localTimes = append(localTimes, time.Since(start))
		}
		mu.Lock()
		times = append(times, localTimes...)
		mu.Unlock()
	})

	r := &latencyResult{times: times}
	r.report(b, "concurrent_stream")
	b.ReportMetric(float64(len(times))/b.Elapsed().Seconds(), "rps")
}

// ============================================================================
// 7. Maximum Throughput Benchmarks
// ============================================================================

func BenchmarkGRPC_MaxThroughput_Unary(b *testing.B) {
	srv := startBenchServer(b, 1)

	conn, err := grpc.NewClient(srv.addr(),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	if err != nil {
		b.Fatalf("Dial failed: %v", err)
	}
	defer conn.Close()

	client := pb.NewInferenceClient(conn)
	ctx := context.Background()

	b.ResetTimer()
	b.RunParallel(func(pbb *testing.PB) {
		for pbb.Next() {
			client.Generate(ctx, &pb.Request{Model: "bench", Prompt: "t", MaxTokens: 10})
		}
	})
}

func BenchmarkGRPC_MaxThroughput_Streaming(b *testing.B) {
	srv := startBenchServer(b, 5)

	conn, err := grpc.NewClient(srv.addr(),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	if err != nil {
		b.Fatalf("Dial failed: %v", err)
	}
	defer conn.Close()

	client := pb.NewInferenceClient(conn)
	ctx := context.Background()

	b.ResetTimer()
	b.RunParallel(func(pbb *testing.PB) {
		for pbb.Next() {
			stream, err := client.GenerateStream(ctx, &pb.Request{Model: "bench", Prompt: "t", MaxTokens: 5})
			if err != nil {
				continue
			}
			for {
				if _, err := stream.Recv(); err != nil {
					break
				}
			}
		}
	})
}

// BenchmarkGRPC_MaxThroughput_Scaled scales concurrent clients to find saturation.
func BenchmarkGRPC_MaxThroughput_Scaled(b *testing.B) {
	for _, clients := range []int{1, 2, 4, 8, 16} {
		b.Run(fmt.Sprintf("clients=%d", clients), func(b *testing.B) {
			srv := startBenchServer(b, 1)

			conns := make([]*grpc.ClientConn, clients)
			for i := range conns {
				conn, err := grpc.NewClient(srv.addr(),
					grpc.WithTransportCredentials(insecure.NewCredentials()),
				)
				if err != nil {
					b.Fatalf("Dial failed: %v", err)
				}
				conns[i] = conn
			}
			for _, c := range conns {
				defer c.Close()
			}

			times := make([]time.Duration, 0, b.N)
			var mu sync.Mutex

			b.ResetTimer()
			b.RunParallel(func(pbb *testing.PB) {
				idx := 0
				for pbb.Next() {
					conn := conns[idx%clients]
					idx++
					client := pb.NewInferenceClient(conn)
					start := time.Now()
					client.Generate(context.Background(), &pb.Request{Model: "bench", Prompt: "t", MaxTokens: 10})
					mu.Lock()
					times = append(times, time.Since(start))
					mu.Unlock()
				}
			})

			r := &latencyResult{times: times}
			r.report(b, "throughput")
			b.ReportMetric(float64(len(times))/b.Elapsed().Seconds(), "rps")
		})
	}
}

// ============================================================================
// 8. Request Overhead Benchmarks
// ============================================================================

func BenchmarkGRPC_RequestOverhead(b *testing.B) {
	srv := startBenchServer(b, 1)

	// gRPC path
	conn, err := grpc.NewClient(srv.addr(),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	if err != nil {
		b.Fatalf("Dial failed: %v", err)
	}
	defer conn.Close()

	client := pb.NewInferenceClient(conn)
	ctx := context.Background()

	// Raw TCP baseline
	tcpTimes := make([]time.Duration, 0, b.N)
	for i := 0; i < b.N; i++ {
		start := time.Now()
		conn, err := net.DialTimeout("tcp", srv.addr(), 5*time.Second)
		if err != nil {
			continue
		}
		conn.Write([]byte("PING\n"))
		bufio.NewReader(conn).ReadLine()
		conn.Close()
		tcpTimes = append(tcpTimes, time.Since(start))
	}

	// gRPC path
	grpcTimes := make([]time.Duration, 0, b.N)
	for i := 0; i < b.N; i++ {
		start := time.Now()
		client.Generate(ctx, &pb.Request{Model: "bench", Prompt: "t", MaxTokens: 10})
		grpcTimes = append(grpcTimes, time.Since(start))
	}

	tcpR := &latencyResult{times: tcpTimes}
	grpcR := &latencyResult{times: grpcTimes}

	tcpR.report(b, "tcp")
	grpcR.report(b, "grpc")

	if tcpR.mean() > 0 {
		overhead := float64(grpcR.mean().Microseconds()) / float64(tcpR.mean().Microseconds())
		b.ReportMetric(overhead, "grpc/tcp_ratio")
	}
}

// ============================================================================
// 9. Streaming Overhead Benchmarks
// ============================================================================

func BenchmarkGRPC_StreamingOverhead(b *testing.B) {
	srv := startBenchServer(b, 10)

	conn, err := grpc.NewClient(srv.addr(),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	if err != nil {
		b.Fatalf("Dial failed: %v", err)
	}
	defer conn.Close()

	client := pb.NewInferenceClient(conn)
	ctx := context.Background()

	// Unary
	unaryTimes := make([]time.Duration, 0, b.N)
	for i := 0; i < b.N; i++ {
		start := time.Now()
		client.Generate(ctx, &pb.Request{Model: "bench", Prompt: "t", MaxTokens: 10})
		unaryTimes = append(unaryTimes, time.Since(start))
	}

	// Streaming
	streamTimes := make([]time.Duration, 0, b.N)
	for i := 0; i < b.N; i++ {
		start := time.Now()
		stream, err := client.GenerateStream(ctx, &pb.Request{Model: "bench", Prompt: "t", MaxTokens: 10})
		if err != nil {
			continue
		}
		for {
			if _, err := stream.Recv(); err != nil {
				break
			}
		}
		streamTimes = append(streamTimes, time.Since(start))
	}

	unaryR := &latencyResult{times: unaryTimes}
	streamR := &latencyResult{times: streamTimes}

	unaryR.report(b, "unary")
	streamR.report(b, "stream")

	if unaryR.mean() > 0 {
		overhead := float64(streamR.mean().Microseconds()) / float64(unaryR.mean().Microseconds())
		b.ReportMetric(overhead, "stream/unary_ratio")
	}
}

// ============================================================================
// 10. Network Latency Isolation (TCP Ping)
// ============================================================================

func BenchmarkGRPC_NetworkLatency_TCP(b *testing.B) {
	srv := startBenchServer(b, 1)

	times := make([]time.Duration, 0, b.N)
	for i := 0; i < b.N; i++ {
		start := time.Now()
		conn, err := net.DialTimeout("tcp", srv.addr(), 5*time.Second)
		if err != nil {
			continue
		}
		conn.Close()
		times = append(times, time.Since(start))
	}

	r := &latencyResult{times: times}
	r.report(b, "tcp_connect")
}

func BenchmarkGRPC_NetworkLatency_HTTP2(b *testing.B) {
	srv := startBenchServer(b, 1)

	times := make([]time.Duration, 0, b.N)
	for i := 0; i < b.N; i++ {
		start := time.Now()
		conn, err := grpc.NewClient(srv.addr(),
			grpc.WithTransportCredentials(insecure.NewCredentials()),
			grpc.WithBlock(),
		)
		if err != nil {
			continue
		}
		conn.Close()
		times = append(times, time.Since(start))
	}

	r := &latencyResult{times: times}
	r.report(b, "grpc_connect")
}

// ============================================================================
// 11. Memory Allocation Profile
// ============================================================================

func BenchmarkGRPC_AllocationProfile(b *testing.B) {
	srv := startBenchServer(b, 1)

	conn, err := grpc.NewClient(srv.addr(),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	if err != nil {
		b.Fatalf("Dial failed: %v", err)
	}
	defer conn.Close()

	client := pb.NewInferenceClient(conn)
	ctx := context.Background()

	var memBefore, memAfter runtime.MemStats
	runtime.GC()
	runtime.ReadMemStats(&memBefore)

	b.ResetTimer()
	b.ReportAllocs()
	for i := 0; i < b.N; i++ {
		client.Generate(ctx, &pb.Request{Model: "bench", Prompt: "test", MaxTokens: 10})
	}
	b.StopTimer()

	runtime.ReadMemStats(&memAfter)
	totalAllocs := memAfter.Mallocs - memBefore.Mallocs
	totalBytes := memAfter.TotalAlloc - memBefore.TotalAlloc
	b.ReportMetric(float64(totalAllocs)/float64(b.N), "allocs/rpc")
	b.ReportMetric(float64(totalBytes)/float64(b.N), "bytes/rpc")
}

// ============================================================================
// 12. Latency Distribution Benchmark
// ============================================================================

func BenchmarkGRPC_LatencyDistribution(b *testing.B) {
	srv := startBenchServer(b, 1)

	conn, err := grpc.NewClient(srv.addr(),
		grpc.WithTransportCredentials(insecure.NewCredentials()),
	)
	if err != nil {
		b.Fatalf("Dial failed: %v", err)
	}
	defer conn.Close()

	client := pb.NewInferenceClient(conn)
	ctx := context.Background()

	// Warmup
	for i := 0; i < 50; i++ {
		client.Generate(ctx, &pb.Request{Model: "bench", Prompt: "warmup", MaxTokens: 10})
	}

	times := make([]time.Duration, 0, b.N)
	for i := 0; i < b.N; i++ {
		start := time.Now()
		client.Generate(ctx, &pb.Request{Model: "bench", Prompt: "test", MaxTokens: 10})
		times = append(times, time.Since(start))
	}

	r := &latencyResult{times: times}
	r.report(b, "latency")
	b.ReportMetric(float64(len(times))/b.Elapsed().Seconds(), "rps")
}
