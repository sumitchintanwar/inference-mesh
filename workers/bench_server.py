#!/usr/bin/env python3
"""
Lightweight Python gRPC Benchmark Server
==========================================

Minimal gRPC server for benchmarking Go↔Python communication.
No OTel, no Prometheus, no health monitoring — pure gRPC overhead.

Usage:
    python bench_server.py --port 50099 --tokens 10

This server is started by the Go benchmark tests as a subprocess.
"""

import os
import sys
import time
import signal
import socket
import argparse
import logging
import subprocess
import threading
from concurrent import futures

import grpc

# Add workers dir to path for proto stubs
WORKERS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, WORKERS_DIR)

# Generate stubs if needed
def ensure_proto_stubs():
    pb2_file = os.path.join(WORKERS_DIR, "inference_pb2.py")
    pb2_grpc_file = os.path.join(WORKERS_DIR, "inference_pb2_grpc.py")
    if os.path.exists(pb2_file) and os.path.exists(pb2_grpc_file):
        return

    proto_file = os.path.join(os.path.dirname(WORKERS_DIR), "gateway", "proto", "inference.proto")
    if not os.path.exists(proto_file):
        raise FileNotFoundError(f"Proto file not found: {proto_file}")

    subprocess.run([
        sys.executable, "-m", "grpc_tools.protoc",
        f"--proto_path={os.path.dirname(proto_file)}",
        f"--python_out={WORKERS_DIR}",
        f"--grpc_python_out={WORKERS_DIR}",
        proto_file,
    ], check=True, capture_output=True)

ensure_proto_stubs()

import inference_pb2
import inference_pb2_grpc


# ============================================================================
# Benchmark Servicer — Minimal Overhead
# ============================================================================

class BenchmarkServicer(inference_pb2_grpc.InferenceServicer):
    """
    Minimal gRPC servicer for benchmarking.

    - Generate: returns a fixed response (no actual inference)
    - GenerateStream: yields N tokens (configurable)
    - HealthCheck: returns healthy
    """

    def __init__(self, num_tokens: int = 10, token_delay: float = 0.0):
        self.num_tokens = num_tokens
        self.token_delay = token_delay  # seconds between tokens (0 = no delay)
        self.active_requests = 0
        self.lock = threading.Lock()

    def Generate(self, request, context):
        with self.lock:
            self.active_requests += 1
        try:
            start = time.time()
            # Simulate minimal work (no actual inference)
            text = f"Response to: {request.prompt[:50]}"
            latency = time.time() - start
            context.set_trailing_metadata((('x-active-requests', str(self.active_requests)),))
            return inference_pb2.Response(text=text, latency=latency)
        finally:
            with self.lock:
                self.active_requests -= 1

    def GenerateStream(self, request, context):
        with self.lock:
            self.active_requests += 1
        try:
            for i in range(self.num_tokens):
                if not context.is_active():
                    break
                token_text = f"token_{i}"
                if self.token_delay > 0:
                    time.sleep(self.token_delay)
                yield inference_pb2.Token(token=token_text)
            context.set_trailing_metadata((('x-active-requests', str(self.active_requests)),))
        finally:
            with self.lock:
                self.active_requests -= 1

    def HealthCheck(self, request, context):
        return inference_pb2.HealthResponse(
            healthy=True,
            status="Healthy",
            active_requests=self.active_requests,
            pending_queue=0,
        )


# ============================================================================
# Server Lifecycle
# ============================================================================

def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('', 0))
        return s.getsockname()[1]


def serve(port: int, num_tokens: int, max_workers: int, token_delay: float):
    server = grpc.server(
        futures.ThreadPoolExecutor(max_workers=max_workers),
        options=[
            ("grpc.min_reconnect_backoff_ms", 100),
            ("grpc.max_reconnect_backoff_ms", 1000),
            ("grpc.initial_reconnect_backoff_ms", 100),
        ],
    )

    servicer = BenchmarkServicer(num_tokens=num_tokens, token_delay=token_delay)
    inference_pb2_grpc.add_InferenceServicer_to_server(servicer, server)

    actual_port = port if port > 0 else find_free_port()
    server.add_insecure_port(f'[::]:{actual_port}')
    server.start()

    # Signal readiness by printing the port to stdout
    print(f"READY:{actual_port}", flush=True)

    # Handle shutdown
    def shutdown(signum, frame):
        server.stop(grace=5)
        sys.exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    server.wait_for_termination()


def main():
    parser = argparse.ArgumentParser(description="Lightweight gRPC Benchmark Server")
    parser.add_argument("--port", type=int, default=0, help="Port (0=auto)")
    parser.add_argument("--tokens", type=int, default=10, help="Tokens per stream")
    parser.add_argument("--workers", type=int, default=8, help="Max gRPC workers")
    parser.add_argument("--token-delay", type=float, default=0.0, help="Delay between tokens (seconds)")
    args = parser.parse_args()

    # Suppress gRPC logs
    os.environ["GRPC_VERBOSITY"] = "ERROR"
    logging.getLogger("grpc").setLevel(logging.ERROR)

    serve(args.port, args.tokens, args.workers, args.token_delay)


if __name__ == "__main__":
    main()
