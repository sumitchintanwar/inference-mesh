#!/usr/bin/env python3
"""
Worker Micro-Benchmarks
========================

Low-level benchmarks for individual worker components.
These run without a gRPC server and test the core logic directly.

Usage:
    python bench_micro.py [--iterations N] [--warmup N]

Measures:
    - Model loading time (InferenceEngine.load)
    - Inference execution time (generate loop)
    - Health check evaluation time
    - LoadTracker contention
    - ResourceMonitor overhead
"""

import os
import sys
import time
import json
import statistics
import threading
import argparse
from typing import List, Dict, Any
from dataclasses import dataclass, asdict

import psutil

# Add workers dir to path
WORKERS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, WORKERS_DIR)


# ============================================================================
# Helpers
# ============================================================================

@dataclass
class MicroResult:
    name: str
    times: List[float]
    unit: str = "seconds"

    @property
    def mean(self) -> float:
        return statistics.mean(self.times) if self.times else 0.0

    @property
    def median(self) -> float:
        return statistics.median(self.times) if self.times else 0.0

    @property
    def p95(self) -> float:
        if not self.times:
            return 0.0
        s = sorted(self.times)
        return s[int(len(s) * 0.95)]

    @property
    def p99(self) -> float:
        if not self.times:
            return 0.0
        s = sorted(self.times)
        return s[int(len(s) * 0.99)]

    @property
    def min_val(self) -> float:
        return min(self.times) if self.times else 0.0

    @property
    def max_val(self) -> float:
        return max(self.times) if self.times else 0.0

    @property
    def stdev(self) -> float:
        return statistics.stdev(self.times) if len(self.times) > 1 else 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "unit": self.unit,
            "count": len(self.times),
            "mean": round(self.mean, 6),
            "median_p50": round(self.median, 6),
            "p95": round(self.p95, 6),
            "p99": round(self.p99, 6),
            "min": round(self.min_val, 6),
            "max": round(self.max_val, 6),
            "stdev": round(self.stdev, 6),
        }


def print_result(r: MicroResult, indent: str = "  "):
    print(f"{indent}Mean:    {r.mean:.6f} {r.unit}")
    print(f"{indent}Median:  {r.median:.6f} {r.unit}")
    print(f"{indent}P95:     {r.p95:.6f} {r.unit}")
    print(f"{indent}P99:     {r.p99:.6f} {r.unit}")
    print(f"{indent}Min:     {r.min_val:.6f} {r.unit}")
    print(f"{indent}Max:     {r.max_val:.6f} {r.unit}")
    print(f"{indent}Stdev:   {r.stdev:.6f} {r.unit}")
    print(f"{indent}Samples: {len(r.times)}")


# ============================================================================
# Benchmarks
# ============================================================================

def bench_model_loading(iterations: int, warmup: int) -> MicroResult:
    """Benchmark InferenceEngine.load() directly."""
    from inference import InferenceEngine

    # Warmup
    for _ in range(warmup):
        eng = InferenceEngine("bench-model", "cpu")
        eng.load()
        del eng

    times = []
    for _ in range(iterations):
        eng = InferenceEngine("bench-model", "cpu")
        start = time.perf_counter()
        eng.load()
        elapsed = time.perf_counter() - start
        times.append(elapsed)
        del eng

    return MicroResult(name="model_loading", times=times)


def bench_inference_generate(iterations: int, warmup: int) -> MicroResult:
    """Benchmark InferenceEngine.generate() iteration time."""
    from inference import InferenceEngine

    eng = InferenceEngine("bench-model", "cpu")
    eng.load()

    # Warmup
    for _ in range(warmup):
        list(eng.generate("test prompt", 10))

    times = []
    for _ in range(iterations):
        start = time.perf_counter()
        tokens = list(eng.generate("What is the meaning of life?", 10))
        elapsed = time.perf_counter() - start
        times.append(elapsed)

    return MicroResult(name="inference_generate", times=times)


def bench_inference_token_latency(iterations: int, warmup: int) -> MicroResult:
    """Benchmark per-token generation latency."""
    from inference import InferenceEngine

    eng = InferenceEngine("bench-model", "cpu")
    eng.load()

    # Warmup
    for _ in range(warmup):
        list(eng.generate("warmup", 10))

    token_latencies = []
    for _ in range(iterations):
        gen = eng.generate("Explain quantum computing.", 10)
        prev_time = time.perf_counter()
        first = True
        for token in gen:
            now = time.perf_counter()
            if first:
                first = False
            else:
                token_latencies.append(now - prev_time)
            prev_time = now

    return MicroResult(name="token_latency", times=token_latencies)


def bench_health_check(iterations: int, warmup: int) -> MicroResult:
    """Benchmark HealthMonitor.get_status() evaluation time."""
    # Inline HealthMonitor to avoid relative import issues
    import time as _time

    class HealthMonitor:
        def __init__(self):
            self.start_time = _time.time()
            self.is_model_loaded = False
            self.is_healthy = True
            self.last_error = ""

        def set_model_loaded(self, status):
            self.is_model_loaded = status

        def set_health(self, healthy, error=""):
            self.is_healthy = healthy
            self.last_error = error

        def get_status(self):
            check_start = _time.time()
            status = {
                "uptime_seconds": _time.time() - self.start_time,
                "is_model_loaded": self.is_model_loaded,
                "is_healthy": self.is_healthy,
                "last_error": self.last_error,
            }
            # Simulate the metric recording overhead (prometheus histogram observe)
            _ = _time.time() - check_start
            return status

    hm = HealthMonitor()
    hm.set_model_loaded(True)
    hm.set_health(True)

    # Warmup
    for _ in range(warmup):
        hm.get_status()

    times = []
    for _ in range(iterations):
        start = time.perf_counter()
        hm.get_status()
        elapsed = time.perf_counter() - start
        times.append(elapsed)

    return MicroResult(name="health_check", times=times)


def bench_load_tracker_contention(iterations: int, warmup: int) -> MicroResult:
    """Benchmark LoadTracker under concurrent access."""
    # Inline LoadTracker for isolated measurement
    class LoadTracker:
        def __init__(self):
            self.active_requests = 0
            self.lock = threading.Lock()
        def inc(self):
            with self.lock:
                self.active_requests += 1
        def dec(self):
            with self.lock:
                self.active_requests -= 1
        def get(self):
            with self.lock:
                return self.active_requests

    tracker = LoadTracker()
    times = []
    lock = threading.Lock()

    def worker():
        local_times = []
        for _ in range(iterations // 4):
            start = time.perf_counter()
            tracker.inc()
            _ = tracker.get()
            tracker.dec()
            elapsed = time.perf_counter() - start
            local_times.append(elapsed)
        with lock:
            times.extend(local_times)

    # Warmup
    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    times = []
    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    return MicroResult(name="load_tracker_contention", times=times)


def bench_prometheus_counter(iterations: int, warmup: int) -> MicroResult:
    """Benchmark prometheus counter increment overhead."""
    from prometheus_client import Counter

    counter = Counter("bench_counter", "Benchmark counter", ["label"])

    # Warmup
    for _ in range(warmup):
        counter.labels(label="test").inc()

    times = []
    for _ in range(iterations):
        start = time.perf_counter()
        counter.labels(label="test").inc()
        elapsed = time.perf_counter() - start
        times.append(elapsed)

    return MicroResult(name="prometheus_counter_inc", times=times)


def bench_prometheus_histogram(iterations: int, warmup: int) -> MicroResult:
    """Benchmark prometheus histogram observe overhead."""
    from prometheus_client import Histogram

    hist = Histogram("bench_hist", "Benchmark histogram", ["label"],
                     buckets=(0.001, 0.005, 0.01, 0.05, 0.1, 0.5, 1.0))

    # Warmup
    for _ in range(warmup):
        hist.labels(label="test").observe(0.042)

    times = []
    for _ in range(iterations):
        start = time.perf_counter()
        hist.labels(label="test").observe(0.042)
        elapsed = time.perf_counter() - start
        times.append(elapsed)

    return MicroResult(name="prometheus_histogram_observe", times=times)


def bench_process_memory_read(iterations: int, warmup: int) -> MicroResult:
    """Benchmark psutil Process.memory_info() call overhead."""
    proc = psutil.Process()

    # Warmup
    for _ in range(warmup):
        proc.memory_info()

    times = []
    for _ in range(iterations):
        start = time.perf_counter()
        proc.memory_info()
        elapsed = time.perf_counter() - start
        times.append(elapsed)

    return MicroResult(name="memory_info_read", times=times)


def bench_cpu_percent(iterations: int, warmup: int) -> MicroResult:
    """Benchmark psutil Process.cpu_percent() call overhead."""
    proc = psutil.Process()
    proc.cpu_percent(interval=None)  # Prime

    # Warmup
    for _ in range(warmup):
        proc.cpu_percent(interval=None)

    times = []
    for _ in range(iterations):
        start = time.perf_counter()
        proc.cpu_percent(interval=None)
        elapsed = time.perf_counter() - start
        times.append(elapsed)

    return MicroResult(name="cpu_percent_read", times=times)


# ============================================================================
# Throughput Calculator
# ============================================================================

def compute_throughput(result: MicroResult, tokens_per_call: int = 10) -> Dict[str, float]:
    """Compute throughput metrics from latency results."""
    if not result.times:
        return {}
    return {
        "calls_per_second": round(1.0 / result.mean, 2) if result.mean > 0 else 0,
        "tokens_per_second": round(tokens_per_call / result.mean, 2) if result.mean > 0 else 0,
        "avg_latency_ms": round(result.mean * 1000, 3),
        "p50_latency_ms": round(result.median * 1000, 3),
        "p95_latency_ms": round(result.p95 * 1000, 3),
        "p99_latency_ms": round(result.p99 * 1000, 3),
    }


# ============================================================================
# Main
# ============================================================================

def main():
    parser = argparse.ArgumentParser(description="Worker Micro-Benchmarks")
    parser.add_argument("--iterations", "-n", type=int, default=200, help="Iterations per benchmark")
    parser.add_argument("--warmup", "-w", type=int, default=10, help="Warmup iterations")
    parser.add_argument("--output", "-o", type=str, default=None, help="Output JSON file")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    args = parser.parse_args()

    print("=" * 60)
    print("Worker Micro-Benchmarks")
    print(f"Iterations: {args.iterations}  Warmup: {args.warmup}")
    print("=" * 60)

    results = {}

    benchmarks = [
        ("Model Loading", bench_model_loading),
        ("Inference Generate", bench_inference_generate),
        ("Token Latency", bench_inference_token_latency),
        ("Health Check", bench_health_check),
        ("Load Tracker", bench_load_tracker_contention),
        ("Prometheus Counter", bench_prometheus_counter),
        ("Prometheus Histogram", bench_prometheus_histogram),
        ("Memory Info Read", bench_process_memory_read),
        ("CPU Percent Read", bench_cpu_percent),
    ]

    for name, bench_fn in benchmarks:
        print(f"\n{name}:")
        try:
            result = bench_fn(args.iterations, args.warmup)
            print_result(result)
            results[name] = result.to_dict()

            # Add throughput for inference-related benchmarks
            if "inference" in name.lower() or "token" in name.lower():
                tput = compute_throughput(result)
                if tput:
                    print(f"  Throughput: {tput['calls_per_second']} calls/s, "
                          f"{tput['tokens_per_second']} tokens/s")
                    results[name]["throughput"] = tput
        except Exception as e:
            print(f"  FAILED: {e}")
            import traceback
            traceback.print_exc()

    # Print summary
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)

    summary_rows = []
    for name, data in results.items():
        summary_rows.append({
            "Benchmark": name,
            "Mean (ms)": f"{data['mean']*1000:.3f}",
            "P50 (ms)": f"{data['median_p50']*1000:.3f}",
            "P95 (ms)": f"{data['p95']*1000:.3f}",
            "P99 (ms)": f"{data['p99']*1000:.3f}",
        })

    # Print as table
    headers = list(summary_rows[0].keys()) if summary_rows else []
    widths = [max(len(str(row.get(h, ""))) for row in summary_rows) for h in headers]
    widths = [max(len(h), w) for h, w in zip(headers, widths)]

    header_line = " | ".join(h.ljust(w) for h, w in zip(headers, widths))
    print(header_line)
    print("-" * len(header_line))
    for row in summary_rows:
        print(" | ".join(str(row.get(h, "")).ljust(w) for h, w in zip(headers, widths)))

    print("=" * 60)

    if args.json:
        print("\n" + json.dumps(results, indent=2))

    if args.output:
        with open(args.output, 'w') as f:
            json.dump(results, f, indent=2)
        print(f"\nResults saved to {args.output}")


if __name__ == "__main__":
    main()
