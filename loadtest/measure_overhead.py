#!/usr/bin/env python3
"""
SSE vs gRPC Streaming Overhead Measurement
=============================================

Measures the overhead of HTTP SSE forwarding on top of gRPC streaming by
comparing:

1. Direct gRPC stream (worker → client, no gateway)
2. Full HTTP SSE stream (worker → gateway → client)

The difference quantifies the gateway forwarding overhead.

Usage:
    python measure_overhead.py --gateway-url http://localhost:8080 \
        --worker-addr localhost:50061 \
        --iterations 200 \
        --concurrency 1,5,10,25,50

Prerequisites:
    - Gateway running with auth keys configured
    - Worker running
    - grpcio + requests installed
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
from typing import Optional

# Proto stubs path
WORKERS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "workers")
sys.path.insert(0, WORKERS_DIR)

try:
    import grpc
    import inference_pb2
    import inference_pb2_grpc
except ImportError:
    print("ERROR: grpcio not installed. Run: pip install grpcio grpcio-tools")
    sys.exit(1)

try:
    import requests
except ImportError:
    print("ERROR: requests not installed. Run: pip install requests")
    sys.exit(1)


# ============================================================================
# Data Classes
# ============================================================================

@dataclass
class StreamSample:
    path: str  # "grpc" or "sse"
    establishment_ms: float = 0.0
    first_token_ms: float = 0.0
    total_duration_ms: float = 0.0
    token_count: int = 0
    tokens_per_sec: float = 0.0
    per_token_ms: list = field(default_factory=list)
    error: Optional[str] = None


@dataclass
class OverheadResult:
    concurrency: int
    path: str
    samples: int
    establishment_avg_ms: float = 0.0
    establishment_p50_ms: float = 0.0
    establishment_p95_ms: float = 0.0
    first_token_avg_ms: float = 0.0
    first_token_p50_ms: float = 0.0
    first_token_p95_ms: float = 0.0
    total_duration_avg_ms: float = 0.0
    total_duration_p95_ms: float = 0.0
    tokens_per_sec_avg: float = 0.0
    tokens_per_sec_p50: float = 0.0
    inter_token_avg_ms: float = 0.0
    inter_token_p95_ms: float = 0.0


# ============================================================================
# gRPC Direct Path
# ============================================================================

def grpc_stream_single(worker_addr: str, idx: int, prompt: str, max_tokens: int) -> StreamSample:
    """Single gRPC stream measurement."""
    s = StreamSample(path="grpc")
    try:
        channel = grpc.insecure_channel(worker_addr)
        stub = inference_pb2_grpc.InferenceStub(channel)

        est_start = time.perf_counter()
        stream = stub.GenerateStream(
            inference_pb2.Request(model="bench", prompt=prompt, max_tokens=max_tokens)
        )
        est_end = time.perf_counter()
        s.establishment_ms = (est_end - est_start) * 1000

        token_times = []
        recv_start = est_end
        count = 0

        for token_resp in stream:
            recv_end = time.perf_counter()
            token_times.append((recv_end - recv_start) * 1000)
            recv_start = recv_end
            count += 1
            if count == 1:
                s.first_token_ms = token_times[0]

        total_end = time.perf_counter()
        s.total_duration_ms = (total_end - est_start) * 1000
        s.token_count = count
        s.per_token_ms = token_times[1:] if len(token_times) > 1 else []
        if s.total_duration_ms > 0:
            s.tokens_per_sec = count / (s.total_duration_ms / 1000)

        channel.close()
    except Exception as e:
        s.error = str(e)
    return s


# ============================================================================
# HTTP SSE Path
# ============================================================================

def sse_stream_single(
    gateway_url: str, api_key: str, idx: int, prompt: str, max_tokens: int
) -> StreamSample:
    """Single HTTP SSE stream measurement."""
    s = StreamSample(path="sse")
    try:
        url = f"{gateway_url}/api/v1/generate/stream"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        }
        payload = {"model": "bench", "prompt": prompt}

        req_start = time.perf_counter()
        resp = requests.post(url, json=payload, headers=headers, stream=True, timeout=120)
        first_byte_time = None
        token_times = []
        count = 0

        for line in resp.iter_lines(decode_unicode=True):
            if line is None:
                continue
            if line.startswith("data: "):
                token_data = line[6:].strip()
                if token_data and token_data != "[DONE]" and not token_data.startswith("{"):
                    now = time.perf_counter()
                    token_times.append((now - req_start) * 1000)
                    count += 1
                    if count == 1:
                        s.first_token_ms = token_times[0]
                        s.establishment_ms = token_times[0]

        total_end = time.perf_counter()
        s.total_duration_ms = (total_end - req_start) * 1000
        s.token_count = count
        s.per_token_ms = token_times[1:] if len(token_times) > 1 else []
        if s.total_duration_ms > 0:
            s.tokens_per_sec = count / (s.total_duration_ms / 1000)

    except Exception as e:
        s.error = str(e)
    return s


# ============================================================================
# Aggregate
# ============================================================================

def percentile(data, pct):
    if not data:
        return 0.0
    s = sorted(data)
    idx = int(len(s) * pct / 100)
    return s[min(idx, len(s) - 1)]


def aggregate(samples: list, concurrency: int, path: str) -> OverheadResult:
    """Aggregate samples into result."""
    successful = [s for s in samples if s.error is None]
    r = OverheadResult(
        concurrency=concurrency,
        path=path,
        samples=len(successful),
    )

    if not successful:
        return r

    est = [s.establishment_ms for s in successful]
    ft = [s.first_token_ms for s in successful if s.first_token_ms > 0]
    dur = [s.total_duration_ms for s in successful]
    tps = [s.tokens_per_sec for s in successful if s.tokens_per_sec > 0]
    it = []
    for s in successful:
        it.extend(s.per_token_ms)

    r.establishment_avg_ms = statistics.mean(est)
    r.establishment_p50_ms = percentile(est, 50)
    r.establishment_p95_ms = percentile(est, 95)

    if ft:
        r.first_token_avg_ms = statistics.mean(ft)
        r.first_token_p50_ms = percentile(ft, 50)
        r.first_token_p95_ms = percentile(ft, 95)

    r.total_duration_avg_ms = statistics.mean(dur)
    r.total_duration_p95_ms = percentile(dur, 95)

    if tps:
        r.tokens_per_sec_avg = statistics.mean(tps)
        r.tokens_per_sec_p50 = percentile(tps, 50)

    if it:
        r.inter_token_avg_ms = statistics.mean(it)
        r.inter_token_p95_ms = percentile(it, 95)

    return r


# ============================================================================
# Main
# ============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="Measure SSE vs gRPC streaming overhead"
    )
    parser.add_argument("--gateway-url", type=str, default="http://localhost:8080")
    parser.add_argument("--api-key", type=str, default="secret-key-1")
    parser.add_argument("--worker-addr", type=str, default="localhost:50061")
    parser.add_argument("--concurrency", type=str, default="1,5,10,25,50")
    parser.add_argument("--iterations", type=int, default=200)
    parser.add_argument("--tokens", type=int, default=10)
    parser.add_argument("--output", "-o", type=str, default="results/overhead_comparison")
    parser.add_argument("--warmup", type=int, default=5)

    args = parser.parse_args()
    concurrencies = [int(x.strip()) for x in args.concurrency.split(",")]
    os.makedirs(os.path.dirname(args.output), exist_ok=True)

    prompts = [
        "What is the meaning of life?",
        "Explain quantum computing in simple terms.",
        "Write a short story about a robot.",
        "What are the benefits of exercise?",
        "How does photosynthesis work?",
    ]

    print("")
    print("=" * 80)
    print("  SSE vs gRPC Streaming Overhead Measurement")
    print("  Gateway: " + args.gateway_url)
    print("  Worker:  " + args.worker_addr)
    print("  Concurrency: " + str(concurrencies))
    print("  Iterations: " + str(args.iterations))
    print("=" * 80)

    # Warmup
    if args.warmup > 0:
        print(f"\n  Warming up ({args.warmup} iterations)...")
        for i in range(args.warmup):
            grpc_stream_single(args.worker_addr, i, "warmup", args.tokens)
        print("  Warmup complete.")

    all_grpc = []
    all_sse = []

    for conc in concurrencies:
        print(f"\n  --- Concurrency: {conc} ---")

        # gRPC direct
        print(f"    gRPC direct ({args.iterations} iterations)...")
        grpc_samples = []
        with ThreadPoolExecutor(max_workers=conc) as ex:
            futures = []
            for i in range(args.iterations):
                prompt = prompts[i % len(prompts)]
                futures.append(ex.submit(grpc_stream_single, args.worker_addr, i, prompt, args.tokens))
            for f in as_completed(futures):
                grpc_samples.append(f.result())
        grpc_result = aggregate(grpc_samples, conc, "grpc")
        all_grpc.append(grpc_result)
        print(f"      TTFT: {grpc_result.first_token_avg_ms:.1f}ms avg | "
              f"Tok/s: {grpc_result.tokens_per_sec_avg:.1f}")

        # SSE via gateway
        print(f"    SSE via gateway ({args.iterations} iterations)...")
        sse_samples = []
        with ThreadPoolExecutor(max_workers=conc) as ex:
            futures = []
            for i in range(args.iterations):
                prompt = prompts[i % len(prompts)]
                futures.append(ex.submit(
                    sse_stream_single, args.gateway_url, args.api_key, i, prompt, args.tokens
                ))
            for f in as_completed(futures):
                sse_samples.append(f.result())
        sse_result = aggregate(sse_samples, conc, "sse")
        all_sse.append(sse_result)
        print(f"      TTFT: {sse_result.first_token_avg_ms:.1f}ms avg | "
              f"Tok/s: {sse_result.tokens_per_sec_avg:.1f}")

        # Overhead
        overhead_estab = sse_result.establishment_avg_ms - grpc_result.establishment_avg_ms
        overhead_ttft = sse_result.first_token_avg_ms - grpc_result.first_token_avg_ms
        overhead_dur = sse_result.total_duration_avg_ms - grpc_result.total_duration_avg_ms
        print(f"      Overhead → Estab: +{overhead_estab:.1f}ms | "
              f"TTFT: +{overhead_ttft:.1f}ms | Duration: +{overhead_dur:.1f}ms")

    # Print comparison table
    print("\n" + "=" * 120)
    print("  OVERHEAD COMPARISON: gRPC Direct vs HTTP SSE (via Gateway)")
    print("=" * 120)
    print(
        "  VUs │ Path    │ Estab(ms) │ TTFT(ms) │ TTFT(p95) │ Dur(ms) │ "
        "Dur(p95) │ Tok/s │ InterTok │ "
    )
    print("  " + "─" * 105)

    for i, conc in enumerate(concurrencies):
        g = all_grpc[i]
        s = all_sse[i]
        print(
            f"  {conc:>4} │ gRPC    │ {g.establishment_avg_ms:>8.1f} │ "
            f"{g.first_token_avg_ms:>7.1f} │ {g.first_token_p95_ms:>8.1f} │ "
            f"{g.total_duration_avg_ms:>6.1f} │ {g.total_duration_p95_ms:>7.1f} │ "
            f"{g.tokens_per_sec_avg:>5.1f} │ {g.inter_token_avg_ms:>7.2f} │"
        )
        overhead_estab = s.establishment_avg_ms - g.establishment_avg_ms
        overhead_ttft = s.first_token_avg_ms - g.first_token_avg_ms
        print(
            f"       │ SSE     │ {s.establishment_avg_ms:>8.1f} │ "
            f"{s.first_token_avg_ms:>7.1f} │ {s.first_token_p95_ms:>8.1f} │ "
            f"{s.total_duration_avg_ms:>6.1f} │ {s.total_duration_p95_ms:>7.1f} │ "
            f"{s.tokens_per_sec_avg:>5.1f} │ {s.inter_token_avg_ms:>7.2f} │"
        )
        print(
            f"       │ +Overhead│ {overhead_estab:>+7.1f} │ "
            f"{overhead_ttft:>+6.1f} │ {'':>8} │ "
            f"{s.total_duration_avg_ms - g.total_duration_avg_ms:>+5.1f} │ {'':>7} │ "
            f"{s.tokens_per_sec_avg - g.tokens_per_sec_avg:>+5.1f} │ "
            f"{s.inter_token_avg_ms - g.inter_token_avg_ms:>+6.2f} │"
        )
        print("  " + "─" * 105)

    # Save results
    output_data = {
        "config": {
            "gateway_url": args.gateway_url,
            "worker_addr": args.worker_addr,
            "iterations": args.iterations,
            "tokens": args.tokens,
        },
        "grpc_results": [],
        "sse_results": [],
        "overhead": [],
    }

    for i, conc in enumerate(concurrencies):
        g = all_grpc[i]
        s = all_sse[i]
        output_data["grpc_results"].append({
            "concurrency": conc,
            "establishment_avg_ms": round(g.establishment_avg_ms, 3),
            "first_token_avg_ms": round(g.first_token_avg_ms, 3),
            "first_token_p95_ms": round(g.first_token_p95_ms, 3),
            "total_duration_avg_ms": round(g.total_duration_avg_ms, 3),
            "tokens_per_sec_avg": round(g.tokens_per_sec_avg, 2),
            "inter_token_avg_ms": round(g.inter_token_avg_ms, 3),
        })
        output_data["sse_results"].append({
            "concurrency": conc,
            "establishment_avg_ms": round(s.establishment_avg_ms, 3),
            "first_token_avg_ms": round(s.first_token_avg_ms, 3),
            "first_token_p95_ms": round(s.first_token_p95_ms, 3),
            "total_duration_avg_ms": round(s.total_duration_avg_ms, 3),
            "tokens_per_sec_avg": round(s.tokens_per_sec_avg, 2),
            "inter_token_avg_ms": round(s.inter_token_avg_ms, 3),
        })
        output_data["overhead"].append({
            "concurrency": conc,
            "establishment_overhead_ms": round(s.establishment_avg_ms - g.establishment_avg_ms, 3),
            "ttft_overhead_ms": round(s.first_token_avg_ms - g.first_token_avg_ms, 3),
            "duration_overhead_ms": round(s.total_duration_avg_ms - g.total_duration_avg_ms, 3),
            "tokens_per_sec_delta": round(s.tokens_per_sec_avg - g.tokens_per_sec_avg, 2),
            "inter_token_delta_ms": round(s.inter_token_avg_ms - g.inter_token_avg_ms, 3),
        })

    json_path = args.output + ".json"
    csv_path = args.output + ".csv"

    with open(json_path, "w") as f:
        json.dump(output_data, f, indent=2)

    with open(csv_path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "concurrency", "path", "establishment_avg_ms", "first_token_avg_ms",
            "first_token_p95_ms", "total_duration_avg_ms", "total_duration_p95_ms",
            "tokens_per_sec_avg", "inter_token_avg_ms",
        ])
        for i, conc in enumerate(concurrencies):
            g = all_grpc[i]
            s = all_sse[i]
            writer.writerow([
                conc, "grpc", f"{g.establishment_avg_ms:.3f}", f"{g.first_token_avg_ms:.3f}",
                f"{g.first_token_p95_ms:.3f}", f"{g.total_duration_avg_ms:.3f}",
                f"{g.total_duration_p95_ms:.3f}", f"{g.tokens_per_sec_avg:.2f}",
                f"{g.inter_token_avg_ms:.3f}",
            ])
            writer.writerow([
                conc, "sse", f"{s.establishment_avg_ms:.3f}", f"{s.first_token_avg_ms:.3f}",
                f"{s.first_token_p95_ms:.3f}", f"{s.total_duration_avg_ms:.3f}",
                f"{s.total_duration_p95_ms:.3f}", f"{s.tokens_per_sec_avg:.2f}",
                f"{s.inter_token_avg_ms:.3f}",
            ])

    print(f"\n  Results saved: {json_path}")
    print(f"  Results saved: {csv_path}")


if __name__ == "__main__":
    main()
