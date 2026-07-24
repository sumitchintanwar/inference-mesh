package worker

import (
	"context"
	"fmt"
	"io"
	"log/slog"
	"time"

	"go.opentelemetry.io/contrib/instrumentation/google.golang.org/grpc/otelgrpc"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials/insecure"

	"github.com/username/inferencemesh/gateway/internal/config"
	"github.com/username/inferencemesh/gateway/internal/metrics"
	pb "github.com/username/inferencemesh/gateway/proto/inferencepb"
)

type Client struct {
	conn *grpc.ClientConn
}

func NewClient(cfg *config.Config) (*Client, error) {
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

	conn, err := grpc.Dial(
		cfg.WorkerService,
		grpc.WithTransportCredentials(insecure.NewCredentials()),
		grpc.WithDefaultServiceConfig(serviceConfig),
		grpc.WithStatsHandler(otelgrpc.NewClientHandler()),
	)
	if err != nil {
		return nil, fmt.Errorf("failed to dial target %s: %w", cfg.WorkerService, err)
	}

	return &Client{
		conn: conn,
	}, nil
}

func (c *Client) Close() error {
	if c.conn != nil {
		return c.conn.Close()
	}
	return nil
}

// Generate performs a unary gRPC inference call.
// Metrics recorded:
//   - gateway.requests.total (OTel counter)
//   - gateway.request.duration_ms (end-to-end)
//   - gateway.grpc.network.duration_ms (raw gRPC round-trip)
//   - gateway.inference.execution.duration_ms (worker-reported inference time)
//   - gateway.failures.total / gateway.worker_failures.total on error
func (c *Client) Generate(ctx context.Context, reqID, model, prompt string) (string, error) {
	metrics.Global.RecordRequest()
	metrics.RecordRequest("/api/v1/generate", "POST")
	metrics.InflightInc()
	defer metrics.InflightDec()

	grpcStart := time.Now()

	grpcClient := pb.NewInferenceClient(c.conn)

	timeoutCtx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()

	resp, err := grpcClient.Generate(timeoutCtx, &pb.Request{
		Model:     model,
		Prompt:    prompt,
		MaxTokens: 256,
	})

	grpcDuration := time.Since(grpcStart)
	metrics.RecordGRPCNetworkDuration(grpcDuration, model, "Generate")

	if err != nil {
		metrics.Global.RecordWorkerFailure()
		metrics.Global.RecordFailure()
		metrics.RecordWorkerFailure()
		metrics.RecordFailure()
		slog.Error("gRPC generation failed",
			"request_id", reqID,
			"model", model,
			"error", err.Error(),
			"grpc_duration_ms", grpcDuration.Milliseconds(),
		)
		return "", fmt.Errorf("gRPC generation failed: %w", err)
	}

	// Record worker-reported inference execution time (from the Response.latency field)
	inferenceDur := time.Duration(float64(time.Second) * resp.Latency)
	metrics.RecordInferenceExecution(inferenceDur, model)
	metrics.Global.RecordLatency(grpcDuration)

	slog.Debug("Generate request completed",
		"request_id", reqID,
		"model", model,
		"grpc_duration_ms", grpcDuration.Milliseconds(),
		"inference_execution_ms", inferenceDur.Milliseconds(),
	)

	return resp.Text, nil
}

// GenerateStream opens a server-streaming gRPC inference call.
// Metrics recorded:
//   - gateway.requests.total (OTel counter)
//   - gateway.streaming.first_token.duration_ms (time to first token)
//   - gateway.streaming.total.duration_ms (total stream wall-clock time)
//   - gateway.grpc.network.duration_ms (per-recv round-trip, implicitly via otelgrpc)
//   - gateway.failures.total / gateway.worker_failures.total on error
func (c *Client) GenerateStream(ctx context.Context, reqID, model, prompt string) (<-chan string, <-chan error, error) {
	metrics.Global.RecordRequest()
	metrics.RecordRequest("/api/v1/generate/stream", "POST")
	metrics.InflightInc()

	grpcClient := pb.NewInferenceClient(c.conn)

	streamStart := time.Now()

	stream, err := grpcClient.GenerateStream(ctx, &pb.Request{
		Model:     model,
		Prompt:    prompt,
		MaxTokens: 256,
	})

	if err != nil {
		metrics.InflightDec()
		metrics.Global.RecordWorkerFailure()
		metrics.Global.RecordFailure()
		metrics.RecordWorkerFailure()
		metrics.RecordFailure()
		slog.Error("Failed to open stream",
			"request_id", reqID,
			"model", model,
			"error", err.Error(),
		)
		return nil, nil, fmt.Errorf("failed to open stream: %w", err)
	}

	tokenChan := make(chan string)
	errChan := make(chan error, 1)

	go func() {
		defer close(tokenChan)
		defer close(errChan)
		defer metrics.InflightDec()

		firstTokenRecorded := false

		defer func() {
			totalDuration := time.Since(streamStart)
			metrics.RecordStreamingTotal(totalDuration, model)
			metrics.Global.RecordLatency(totalDuration)
			slog.Debug("GenerateStream completed",
				"request_id", reqID,
				"model", model,
				"total_duration_ms", totalDuration.Milliseconds(),
			)
		}()

		for {
			recvStart := time.Now()
			resp, err := stream.Recv()
			recvDuration := time.Since(recvStart)

			if err == io.EOF {
				return
			}
			if err != nil {
				if ctx.Err() == nil {
					metrics.Global.RecordWorkerFailure()
					metrics.RecordWorkerFailure()
					slog.Error("Stream failed mid-generation",
						"request_id", reqID,
						"model", model,
						"error", err.Error(),
					)
				} else {
					slog.Debug("Client disconnected mid-stream",
						"request_id", reqID,
						"model", model,
					)
				}
				errChan <- err
				return
			}

			// Record gRPC network duration for each recv
			metrics.RecordGRPCNetworkDuration(recvDuration, model, "GenerateStream/Recv")

			// Record first token latency on the very first token
			if !firstTokenRecorded {
				firstTokenRecorded = true
				firstTokenDur := time.Since(streamStart)
				metrics.RecordStreamingFirstToken(firstTokenDur, model)
				slog.Debug("First token received",
					"request_id", reqID,
					"model", model,
					"first_token_ms", firstTokenDur.Milliseconds(),
				)
			}

			select {
			case tokenChan <- resp.Token:
			case <-ctx.Done():
				return
			}
		}
	}()

	return tokenChan, errChan, nil
}
