#!/usr/bin/env python3
"""
gRPC Streaming Overhead Microbenchmark
========================================

Measures the raw gRPC streaming overhead without HTTP/SSE:
- Stream establishment time
- Per-message protobuf serialization/deserialization
- Per-Recv() round-trip latency
- Maximum sustainable streams (gRPC-level)
- gRPC streaming CPU overhead
- gRPC streaming memory overhead

This runs directly against the worker gRPC service (bypasses the gateway).

Usage:
    python bench_grpc_stream.py --worker-addr localhost:50061 \
        --concurrency 1,5,10,25,50,100 \
        --tokens 10 \
        --iterations 100

Prerequisites:
    - Worker gRPC server running
    - grpcio + grpcio-tools installed (pip install grpcio grpcio-tools)
"""

import argparse
import csv
import json
import os
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

# Ensure proto stubs exist
WORKERS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workers")
sys.path.insert(0, WORKERS_DIR)

try:
    import grpc
    import inference_pb2
    import inference_pb2_grpc
except ImportError:
    print("ERROR: grpcio not installed. Run: pip install grpcio grpcio-tools")
    print("       Also ensure proto stubs exist in workers/ directory.")
    sys.exit(1)

try:
    import resource
    HAS_RESOURCE = True
except ImportError:
    HAS_RESOURCE = False


# ============================================================================
# Data Classes
# ============================================================================

@dataclass
class StreamResult:
    stream_id: int
    establishment_ms: float = 0.0
    first_token_ms: float = 0.0
    inter_token_ms: float = 0.0
    total_ms: float = 0.0
    token_count: int = 0
    tokens_per_sec: float = 0.0
    per_recv_ms: list = field(default_factory=list)
    per_token_serialize_us: list = field(default_factory=list)
    error: Optional[str] = None


@dataclass
class BenchmarkResult:
    concurrency: int
    iterations: int
    tokens_requested: int
    total_streams: int
    successful_streams: int
    failed_streams: int

    # Latency metrics
    establishment_avg_ms: float = 0.0
    establishment_p50_ms: float = 0.0
    establishment_p95_ms: float = 0.0
    establishment_p99_ms: float = 0.0

    first_token_avg_ms: float = 0.0
    first_token_p50_ms: float = 0.0
    first_token_p95_ms: float = 0.0
    first_token_p99_ms: float = 0.0

    inter_token_avg_ms: float = 0.0
    inter_token_p50_ms: float = 0.0
    inter_token_p95_ms: float = 0.0

    total_duration_avg_ms: float = 0.0
    total_duration_p95_ms: float = 0.0

    tokens_per_sec_avg: float = 0.0
    tokens_per_sec_p50: float = 0.0
    tokens_per_sec_max: float = 0.0

    # Overhead metrics
    grpc_overhead_avg_ms: float = 0.0
    serialize_per_token_us: float = 0.0

    # Resource metrics
    cpu_user_ms: float = 0.0
    cpu_system_ms: float = 0.0
    peak_rss_kb: int = 0

    throughput_streams_per_sec: float = 0.0


# ============================================================================
# Benchmark Worker
# ============================================================================

def run_single_stream(
    worker_addr: str,
    stream_id: int,
    prompt: str,
    max_tokens: int,
    tokens_per_request: int,
) -> StreamResult:
    """Run a single streaming RPC and measure all metrics."""
    result = StreamResult(stream_id=stream_id)

    try:
        channel = grpc.insecure_channel(worker_addr, options=[
            ("grpc.keepalive_time_ms", 10000),
            ("grpc.keepalive_timeout_ms", 5000),
        ])
        stub = inference_pb2_grpc.InferenceStub(channel)

        # Measure stream establishment
        est_start = time.perf_counter()
        response_stream = stub.GenerateStream(
            inference_pb2.Request(
                model="bench",
                prompt=prompt,
                max_tokens=max_tokens,
            )
        )
        est_end = time.perf_counter()
        result.establishment_ms = (est_end - est_start) * 1000

        # Consume the stream and measure per-token metrics
        token_times = []
        recv_times = []
        tokens_received = 0
        first_token_done = False

        stream_start = time.perf_counter()

        for token_response in response_stream:
            recv_end = time.perf_counter()
            recv_times.append((recv_end - stream_start) * 1000)

            if not first_token_done:
                first_token_done = True
                result.first_token_ms = (recv_end - est_end) * 1000

            tokens_received += 1

            # Measure protobuf deserialization overhead
            ser_start = time.perf_counter()
            _ = token_response.SerializeToString()
            ser_end = time.perf_counter()
            result.per_token_serialize_us.append((ser_end - ser_start) * 1_000_000)

        stream_end = time.perf_counter()
        result.total_ms = (stream_end - est_start) * 1000
        result.token_count = tokens_received

        # Compute inter-token latency
        if len(recv_times) > 1:
            diffs = [recv_times[i] - recv_times[i - 1] for i in range(1, len(recv_times))]
            result.inter_token_ms = statistics.mean(diffs)
            result.per_recv_ms = diffs

        if result.total_ms > 0:
            result.tokens_per_sec = tokens_received / (result.total_ms / 1000)

        channel.close()

    except Exception as e:
        result.error = str(e)

    return result


def run_benchmark_concurrent(
    worker_addr: str,
    concurrency: int,
    iterations: int,
    tokens_per_request: int,
    max_tokens: int,
) -> BenchmarkResult:
    """Run concurrent streaming benchmark at a given concurrency level."""
    prompts = [
        "What is the meaning of life?",
        "Explain quantum computing in simple terms.",
        "Write a short story about a robot.",
        "What are the benefits of exercise?",
        "How does photosynthesis work?",
    ]

    result = BenchmarkResult(
        concurrency=concurrency,
        iterations=iterations,
        tokens_requested=max_tokens,
        total_streams=0,
        successful_streams=0,
        failed_streams=0,
    )

    all_results = []
    cpu_start = None
    rss_start = 0

    if HAS_RESOURCE:
        cpu_start = resource.getrusage(resource.RUSAGE_SELF)
        rss_start = cpu_start.ru_maxrss

    wall_start = time.perf_counter()

    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        futures = {}
        for i in range(iterations):
            prompt = prompts[i % len(prompts)]
            future = executor.submit(
                run_single_stream,
                worker_addr,
                i,
                prompt,
                max_tokens,
                tokens_per_request,
            )
            futures[future] = i

        for future in as_completed(futures):
            try:
                r = future.result(timeout=60)
                all_results.append(r)
            except Exception as e:
                result.failed_streams += 1

    wall_end = time.perf_counter()
    wall_elapsed = wall_end - wall_start

    # Resource metrics
    if HAS_RESOURCE:
        cpu_end = resource.getrusage(resource.RUSAGE_SELF)
        result.cpu_user_ms = cpu_end.ru_utime - cpu_start.ru_utime
        result.cpu_system_ms = cpu_end.ru_stime - cpu_start.ru_stime
        result.peak_rss_kb = cpu_end.ru_maxrss

    # Aggregate results
    result.total_streams = len(all_results)
    successful = [r for r in all_results if r.error is None]
    result.successful_streams = len(successful)
    result.failed_streams = result.total_streams - result.successful_streams

    if not successful:
        return result

    def percentile(data, pct):
        if not data:
            return 0.0
        sorted_data = sorted(data)
        idx = int(len(sorted_data) * pct / 100)
        return sorted_data[min(idx, len(sorted_data) - 1)]

    # Establishment latency
    est_times = [r.establishment_ms for r in successful]
    result.establishment_avg_ms = statistics.mean(est_times)
    result.establishment_p50_ms = percentile(est_times, 50)
    result.establishment_p95_ms = percentile(est_times, 95)
    result.establishment_p99_ms = percentile(est_times, 99)

    # First token latency
    ft_times = [r.first_token_ms for r in successful if r.first_token_ms > 0]
    if ft_times:
        result.first_token_avg_ms = statistics.mean(ft_times)
        result.first_token_p50_ms = percentile(ft_times, 50)
        result.first_token_p95_ms = percentile(ft_times, 95)
        result.first_token_p99_ms = percentile(ft_times, 99)

    # Inter-token latency
    it_times = [r.inter_token_ms for r in successful if r.inter_token_ms > 0]
    if it_times:
        result.inter_token_avg_ms = statistics.mean(it_times)
        result.inter_token_p50_ms = percentile(it_times, 50)
        result.inter_token_p95_ms = percentile(it_times, 95)

    # Total duration
    dur_times = [r.total_ms for r in successful]
    result.total_duration_avg_ms = statistics.mean(dur_times)
    result.total_duration_p95_ms = percentile(dur_times, 95)

    # Tokens/sec
    tps_values = [r.tokens_per_sec for r in successful if r.tokens_per_sec > 0]
    if tps_values:
        result.tokens_per_sec_avg = statistics.mean(tps_values)
        result.tokens_per_sec_p50 = percentile(tps_values, 50)
        result.tokens_per_sec_max = max(tps_values)

    # gRPC overhead (establishment + per-recv)
    all_recv = []
    for r in successful:
        all_recv.extend(r.per_recv_ms)
    if all_recv:
        result.grpc_overhead_avg_ms = result.establishment_avg_ms + statistics.mean(all_recv)

    # Serialization overhead
    all_ser = []
    for r in successful:
        all_ser.extend(r.per_token_serialize_us)
    if all_ser:
        result.serialize_per_token_us = statistics.mean(all_ser)

    # Throughput
    if wall_elapsed > 0:
        result.throughput_streams_per_sec = result.successful_streams / wall_elapsed

    return result


# ============================================================================
# Output
# ============================================================================

def print_result(r: BenchmarkResult):
    """Print a formatted result row."""
    print(
        f"  {r.concurrency:>5} │ "
        f"{r.successful_streams:>5}/{r.total_streams:<5} │ "
        f"{r.establishment_avg_ms:>8.1f} │ "
        f"{r.first_token_avg_ms:>8.1f} │ "
        f"{r.first_token_p95_ms:>8.1f} │ "
        f"{r.inter_token_avg_ms:>8.2f} │ "
        f"{r.tokens_per_sec_avg:>8.1f} │ "
        f"{r.total_duration_avg_ms:>9.1f} │ "
        f"{r.throughput_streams_per_sec:>8.1f}"
    )


def print_header():
    """Print table header."""
    print(
        "  VUs │  OK/Total │   Estab(ms) │  TTFT(avg) │  TTFT(p95) │ "
        "InterTok(ms) │  Toks/s │  Duration │ Strms/s"
    )
    print("  " + "─" * 95)


def save_results(results: list, output_path: str):
    """Save results as JSON and CSV."""
    json_path = output_path + ".json"
    csv_path = output_path + ".csv"

    # JSON
    json_data = []
    for r in results:
        json_data.append({
            "concurrency": r.concurrency,
            "iterations": r.iterations,
            "tokens_requested": r.tokens_requested,
            "total_streams": r.total_streams,
            "successful_streams": r.successful_streams,
            "failed_streams": r.failed_streams,
            "establishment_avg_ms": round(r.establishment_avg_ms, 3),
            "establishment_p50_ms": round(r.establishment_p50_ms, 3),
            "establishment_p95_ms": round(r.establishment_p95_ms, 3),
            "establishment_p99_ms": round(r.establishment_p99_ms, 3),
            "first_token_avg_ms": round(r.first_token_avg_ms, 3),
            "first_token_p50_ms": round(r.first_token_p50_ms, 3),
            "first_token_p95_ms": round(r.first_token_p95_ms, 3),
            "first_token_p99_ms": round(r.first_token_p99_ms, 3),
            "inter_token_avg_ms": round(r.inter_token_avg_ms, 3),
            "inter_token_p50_ms": round(r.inter_token_p50_ms, 3),
            "inter_token_p95_ms": round(r.inter_token_p95_ms, 3),
            "total_duration_avg_ms": round(r.total_duration_avg_ms, 3),
            "total_duration_p95_ms": round(r.total_duration_p95_ms, 3),
            "tokens_per_sec_avg": round(r.tokens_per_sec_avg, 2),
            "tokens_per_sec_p50": round(r.tokens_per_sec_p50, 2),
            "tokens_per_sec_max": round(r.tokens_per_sec_max, 2),
            "grpc_overhead_avg_ms": round(r.grpc_overhead_avg_ms, 3),
            "serialize_per_token_us": round(r.serialize_per_token_us, 3),
            "cpu_user_ms": round(r.cpu_user_ms, 3),
            "cpu_system_ms": round(r.cpu_system_ms, 3),
            "peak_rss_kb": r.peak_rss_kb,
            "throughput_streams_per_sec": round(r.throughput_streams_per_sec, 2),
        })

    with open(json_path, "w") as f:
        json.dump(json_data, f, indent=2)

    # CSV
    fieldnames = [
        "concurrency", "total_streams", "successful_streams", "failed_streams",
        "establishment_avg_ms", "establishment_p50_ms", "establishment_p95_ms",
        "first_token_avg_ms", "first_token_p50_ms", "first_token_p95_ms", "first_token_p99_ms",
        "inter_token_avg_ms", "inter_token_p50_ms", "inter_token_p95_ms",
        "total_duration_avg_ms", "total_duration_p95_ms",
        "tokens_per_sec_avg", "tokens_per_sec_max",
        "grpc_overhead_avg_ms", "serialize_per_token_us",
        "cpu_user_ms", "cpu_system_ms", "peak_rss_kb",
        "throughput_streams_per_sec",
    ]

    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in json_data:
            writer.writerow({k: r.get(k, "") for k in fieldnames})

    print(f"\n  Results saved: {json_path}")
    print(f"  Results saved: {csv_path}")


# ============================================================================
# Main
# ============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="gRPC Streaming Overhead Microbenchmark"
    )
    parser.add_argument(
        "--worker-addr", type=str, default="localhost:50061",
        help="Worker gRPC address (default: localhost:50061)",
    )
    parser.add_argument(
        "--concurrency", type=str, default="1,5,10,25,50,100",
        help="Comma-separated concurrency levels",
    )
    parser.add_argument(
        "--iterations", type=int, default=100,
        help="Total iterations per concurrency level (default: 100)",
    )
    parser.add_argument(
        "--tokens", type=int, default=10,
        help="Max tokens per stream (default: 10)",
    )
    parser.add_argument(
        "--output", "-o", type=str, default="results/grpc_stream_bench",
        help="Output path (without extension)",
    )
    parser.add_argument(
        "--warmup", type=int, default=5,
        help="Warmup iterations (default: 5)",
    )

    args = parser.parse_args()
    concurrencies = [int(x.strip()) for x in args.concurrency.split(",")]

    os.makedirs(os.path.dirname(args.output), exist_ok=True)

    print("")
    print("=" * 80)
    print("  gRPC Streaming Overhead Microbenchmark")
    print("  Worker: " + args.worker_addr)
    print("  Concurrency levels: " + str(concurrencies))
    print("  Iterations per level: " + str(args.iterations))
    print("  Tokens per stream: " + str(args.tokens))
    print("=" * 80)

    # Warmup
    if args.warmup > 0:
        print(f"\n  Warming up ({args.warmup} iterations)...")
        for i in range(args.warmup):
            run_single_stream(args.worker_addr, i, "warmup", args.tokens, args.tokens)
        print("  Warmup complete.")

    all_results = []

    for conc in concurrencies:
        print(f"\n  Running concurrency={conc}...")
        r = run_benchmark_concurrent(
            args.worker_addr,
            conc,
            args.iterations,
            args.tokens,
            args.tokens,
        )
        all_results.append(r)

    # Print results
    print("")
    print("=" * 100)
    print("  RESULTS")
    print("=" * 100)
    print_header()
    for r in all_results:
        print_result(r)
    print("  " + "─" * 95)

    # Save
    save_results(all_results, args.output)


if __name__ == "__main__":
    main()
