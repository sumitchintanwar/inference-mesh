#!/usr/bin/env python3
"""
Resource utilization benchmark for LLM inference workers.
Compares BEFORE (original) vs AFTER (optimized) on:
  - Peak memory (RSS high-water mark)
  - Memory per request
  - Avg request latency
  - P99 latency
  - CPU utilization
  - Throughput (requests/sec)
  - Model load time
  - Memory efficiency (throughput / avg RSS)

Usage:
  # Benchmark original worker (server.py)
  python scripts/benchmark_resources.py --mode before

  # Benchmark optimized worker (server_optimized.py)
  python scripts/benchmark_resources.py --mode after

  # Compare both
  python scripts/benchmark_resources.py --mode compare

  # Run all including real text generation
  python scripts/benchmark_resources.py --mode full
"""

import argparse
import gc
import json
import math
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


@dataclass
class BenchmarkResult:
    label: str
    peak_rss_mb: float = 0.0
    avg_rss_mb: float = 0.0
    rss_per_request_mb: float = 0.0
    avg_latency_ms: float = 0.0
    p99_latency_ms: float = 0.0
    throughput_req_per_sec: float = 0.0
    model_load_time_s: float = 0.0
    cpu_percent: float = 0.0
    memory_efficiency: float = 0.0
    model_memory_mb: float = 0.0
    cache_hit_rate: float = 0.0
    total_requests: int = 0
    details: dict = field(default_factory=dict)


class MemoryTracker:
    def __init__(self):
        self._snapshots: list[float] = []
        self._running = False
        self._thread: threading.Thread | None = None

    def start(self):
        self._snapshots = []
        self._running = True
        self._thread = threading.Thread(target=self._sample, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=2)

    def _sample(self):
        while self._running:
            try:
                import psutil
                proc = psutil.Process()
                self._snapshots.append(proc.memory_info().rss / (1024*1024))
            except ImportError:
                import resource
                usage = resource.getrusage(resource.RUSAGE_SELF)
                self._snapshots.append(usage.ru_maxrss * 1024 / (1024*1024))
            time.sleep(0.02)

    @property
    def peak(self) -> float:
        return max(self._snapshots) if self._snapshots else 0

    @property
    def avg(self) -> float:
        return sum(self._snapshots) / len(self._snapshots) if self._snapshots else 0


class CpuTracker:
    def __init__(self):
        self._samples: list[float] = []
        self._running = False
        self._thread: threading.Thread | None = None

    def start(self):
        self._samples = []
        self._running = True
        self._thread = threading.Thread(target=self._sample, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=2)

    def _sample(self):
        try:
            import psutil
            proc = psutil.Process()
            while self._running:
                self._samples.append(proc.cpu_percent(interval=0.1))
        except ImportError:
            pass

    @property
    def avg_cpu(self) -> float:
        return sum(self._samples) / len(self._samples) if self._samples else 0


class Timer:
    def __init__(self):
        self._start = 0.0
        self._elapsed = 0.0

    def start(self):
        self._start = time.monotonic()

    def stop(self):
        self._elapsed = time.monotonic() - self._start

    @property
    def seconds(self) -> float:
        return self._elapsed

    @property
    def ms(self) -> float:
        return self._elapsed * 1000


@dataclass
class LatencyCollector:
    samples: list[float] = field(default_factory=list)

    def record(self, elapsed_s: float):
        self.samples.append(elapsed_s * 1000)

    @property
    def avg(self) -> float:
        return sum(self.samples) / len(self.samples) if self.samples else 0

    @property
    def p99(self) -> float:
        if not self.samples:
            return 0
        sorted_s = sorted(self.samples)
        idx = int(len(sorted_s) * 0.99)
        return sorted_s[min(idx, len(sorted_s) - 1)]


# =========================================================================
# Workload generators
# =========================================================================

def cpu_stress(duration_s: float):
    import torch
    end = time.monotonic() + duration_s
    while time.monotonic() < end:
        a = torch.randn(64, 64)
        b = torch.randn(64, 64)
        _ = torch.mm(a, b)
        _ = (a + b).sum()


def memory_stress(mb: int):
    chunk = bytearray(mb * 1024 * 1024)
    for i in range(0, len(chunk), 4096):
        chunk[i] = i & 0xFF
    time.sleep(0.1)
    del chunk
    gc.collect()


# =========================================================================
# Benchmark implementations
# =========================================================================

def benchmark_memory_only(label: str) -> BenchmarkResult:
    tracker = MemoryTracker()
    tracker.start()
    memory_stress(400)
    time.sleep(0.2)
    tracker.stop()
    return BenchmarkResult(label=label, peak_rss_mb=tracker.peak, avg_rss_mb=tracker.avg)


def benchmark_text_before(num_requests: int = 10) -> BenchmarkResult:
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    label = "BEFORE (float32, no opt)"
    tracker = MemoryTracker()
    cpu_tracker = CpuTracker()
    latency = LatencyCollector()
    load_timer = Timer()

    model_id = "HuggingFaceTB/SmolLM2-135M-Instruct"

    load_timer.start()
    tracker.start()

    tokenizer = AutoTokenizer.from_pretrained(model_id)
    model = AutoModelForCausalLM.from_pretrained(model_id).to("cpu")
    model.eval()

    load_timer.stop()

    prompt = "Once upon a time"
    inputs = tokenizer([prompt], return_tensors="pt")

    # Warmup
    for _ in range(2):
        with torch.no_grad():
            _ = model.generate(**inputs, max_new_tokens=10)

    cpu_tracker.start()
    t0 = time.monotonic()

    for _ in range(num_requests):
        req_timer = Timer()
        req_timer.start()
        with torch.no_grad():
            _ = model.generate(**inputs, max_new_tokens=50, temperature=0.7, do_sample=True)
        req_timer.stop()
        latency.record(req_timer.seconds)

    total_time = time.monotonic() - t0
    tracker.stop()
    cpu_tracker.stop()

    throughput = num_requests / total_time if total_time > 0 else 0

    return BenchmarkResult(
        label=label,
        peak_rss_mb=tracker.peak,
        avg_rss_mb=tracker.avg,
        avg_latency_ms=latency.avg,
        p99_latency_ms=latency.p99,
        throughput_req_per_sec=throughput,
        model_load_time_s=load_timer.seconds,
        cpu_percent=cpu_tracker.avg_cpu,
        total_requests=num_requests,
        details={"latency_samples": len(latency.samples)},
    )


def benchmark_text_after(num_requests: int = 10) -> BenchmarkResult:
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    label = "AFTER (int8, optimized)"
    tracker = MemoryTracker()
    cpu_tracker = CpuTracker()
    latency = LatencyCollector()
    load_timer = Timer()

    model_id = "HuggingFaceTB/SmolLM2-135M-Instruct"

    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'workers'))
    from shared.resource_manager import quantize_for_cpu, optimize_cpu, MemoryProfiler, ModelCache

    profiler = MemoryProfiler()
    model_cache = ModelCache(profiler, max_models=1)
    optimize_cpu()

    load_timer.start()
    tracker.start()

    tokenizer = AutoTokenizer.from_pretrained(model_id)
    model = AutoModelForCausalLM.from_pretrained(
        model_id, torch_dtype=torch.float32, low_cpu_mem_usage=True
    )
    model = quantize_for_cpu(model, dtype="int8")
    model.eval()

    load_timer.stop()
    load_snap = tracker.peak

    prompt = "Once upon a time"
    inputs = tokenizer([prompt], return_tensors="pt")

    # Warmup
    for _ in range(2):
        with torch.no_grad():
            _ = model.generate(**inputs, max_new_tokens=10)

    cpu_tracker.start()
    t0 = time.monotonic()

    for _ in range(num_requests):
        req_timer = Timer()
        req_timer.start()
        with torch.no_grad():
            _ = model.generate(**inputs, max_new_tokens=50, temperature=0.7, do_sample=True)
        req_timer.stop()
        latency.record(req_timer.seconds)

    total_time = time.monotonic() - t0
    tracker.stop()
    cpu_tracker.stop()

    throughput = num_requests / total_time if total_time > 0 else 0
    mem_per_req = (tracker.peak - tracker.avg) / num_requests if num_requests > 0 else 0

    return BenchmarkResult(
        label=label,
        peak_rss_mb=tracker.peak,
        avg_rss_mb=tracker.avg,
        rss_per_request_mb=abs(mem_per_req),
        avg_latency_ms=latency.avg,
        p99_latency_ms=latency.p99,
        throughput_req_per_sec=throughput,
        model_load_time_s=load_timer.seconds,
        cpu_percent=cpu_tracker.avg_cpu,
        memory_efficiency=throughput / max(tracker.avg, 1),
        total_requests=num_requests,
        details={"latency_samples": len(latency.samples)},
    )


# =========================================================================
# Report
# =========================================================================

def print_report(results: list[BenchmarkResult], title: str = "BENCHMARK REPORT"):
    print(f"\n{'='*80}")
    print(f"  {title}")
    print(f"{'='*80}")

    if len(results) >= 2:
        before = results[0]
        after = results[1]
        print(f"\n  {'Metric':<35} {'Before':<14} {'After':<14} {'Change':<14}")
        print(f"  {'-'*35} {'-'*14} {'-'*14} {'-'*14}")

        metrics = [
            ("Peak RSS (MB)", before.peak_rss_mb, after.peak_rss_mb, "lower"),
            ("Avg RSS (MB)", before.avg_rss_mb, after.avg_rss_mb, "lower"),
            ("RSS/Request (MB)", before.rss_per_request_mb, after.rss_per_request_mb, "lower"),
            ("Avg Latency (ms)", before.avg_latency_ms, after.avg_latency_ms, "lower"),
            ("P99 Latency (ms)", before.p99_latency_ms, after.p99_latency_ms, "lower"),
            ("Throughput (req/s)", before.throughput_req_per_sec, after.throughput_req_per_sec, "higher"),
            ("Model Load (s)", before.model_load_time_s, after.model_load_time_s, "lower"),
            ("CPU Utilization (%)", before.cpu_percent, after.cpu_percent, "higher"),
            ("Memory Efficiency", before.memory_efficiency, after.memory_efficiency, "higher"),
        ]

        improvements = []
        regressions = []

        for name, b_val, a_val, direction in metrics:
            if b_val == 0 and a_val == 0:
                change_str = "N/A"
                pct = 0.0
            elif b_val == 0:
                change_str = f"+{a_val:.1f}" if a_val else "0"
                pct = 0.0
            else:
                pct = ((a_val - b_val) / b_val) * 100
                sign = "+" if pct > 0 else ""
                arrow = "↑" if (direction == "higher" and pct > 0) or (direction == "lower" and pct < 0) else "↓"
                change_str = f"{sign}{pct:.1f}% {arrow}"

            is_improvement = (direction == "higher" and pct > 0) or (direction == "lower" and pct < 0)
            if is_improvement:
                improvements.append((name, abs(pct)))
            else:
                regressions.append((name, abs(pct)))

            print(f"  {name:<35} {b_val:<14.2f} {a_val:<14.2f} {change_str:<14}")

        print(f"\n  SUMMARY:")
        if improvements:
            print(f"    ✓ Improvements: {', '.join(f'{n} ({v:.1f}%)' for n, v in improvements)}")
        if regressions:
            print(f"    ✗ Regressions: {', '.join(f'{n} ({v:.1f}%)' for n, v in regressions)}")

    for r in results:
        print(f"  [{r.label}] {r.total_requests} requests, "
              f"latency={r.avg_latency_ms:.1f}ms, "
              f"peak={r.peak_rss_mb:.0f}MB, "
              f"cpu={r.cpu_percent:.0f}%, "
              f"tput={r.throughput_req_per_sec:.1f} req/s")

    return results


def save_results(results: list[BenchmarkResult], path: str = "benchmark_results.json"):
    data = []
    for r in results:
        data.append({
            "label": r.label,
            "peak_rss_mb": round(r.peak_rss_mb, 1),
            "avg_rss_mb": round(r.avg_rss_mb, 1),
            "rss_per_request_mb": round(r.rss_per_request_mb, 2),
            "avg_latency_ms": round(r.avg_latency_ms, 2),
            "p99_latency_ms": round(r.p99_latency_ms, 2),
            "throughput_req_per_sec": round(r.throughput_req_per_sec, 2),
            "model_load_time_s": round(r.model_load_time_s, 2),
            "cpu_percent": round(r.cpu_percent, 1),
            "memory_efficiency": round(r.memory_efficiency, 4),
            "total_requests": r.total_requests,
            "details": r.details,
        })
    with open(path, "w") as f:
        json.dump(data, f, indent=2)
    print(f"Results saved to {path}")


# =========================================================================
# Main
# =========================================================================

def main():
    parser = argparse.ArgumentParser(description="Resource utilization benchmark")
    parser.add_argument("--mode", choices=["before", "after", "compare", "full", "memory", "sim"],
                        default="compare", help="Benchmark mode")
    parser.add_argument("--requests", type=int, default=10, help="Number of requests")
    parser.add_argument("--save", type=str, default="", help="Save results to JSON")
    parser.add_argument("--no-actual-model", action="store_true", help="Skip real model")
    args = parser.parse_args()

    # Set up proper Python path for imports
    import sys
    import os
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(project_root, 'shared'))
    sys.path.insert(0, os.path.join(project_root, 'workers'))

    num_req = args.requests
    results = []

    if args.mode == "memory":
        results.append(benchmark_memory_only("Memory baseline"))
        print_report(results, "MEMORY BASELINE")

    elif args.mode == "sim":
        from workers.shared.resource_manager import (
            MemoryProfiler, ModelCache, optimize_cpu, quantize_for_cpu,
        )
        label_a = "AFTER (simulated)"
        tracker_a = MemoryTracker()
        tracker_a.start()
        memory_stress(300)
        time.sleep(0.3)
        tracker_a.stop()
        results.append(BenchmarkResult(
            label=label_a, peak_rss_mb=tracker_a.peak, avg_rss_mb=tracker_a.avg,
            total_requests=1,
        ))
        print_report(results, "SIMULATION BENCHMARK")

    elif args.mode == "before":
        r = benchmark_text_before(num_req)
        results.append(r)
        print_report(results, "BEFORE (ORIGINAL)")
        if args.save:
            save_results(results, args.save)

    elif args.mode == "after":
        r = benchmark_text_after(num_req)
        results.append(r)
        print_report(results, "AFTER (OPTIMIZED)")
        if args.save:
            save_results(results, args.save)

    elif args.mode == "compare":
        print("  Running BEFORE benchmark (original)...")
        before = benchmark_text_before(num_req)
        gc.collect()
        time.sleep(2)

        print("  Running AFTER benchmark (optimized)...")
        after = benchmark_text_after(num_req)
        results = [before, after]
        print_report(results, "BEFORE vs AFTER COMPARISON")
        if args.save:
            save_results(results, args.save)

    elif args.mode == "full":
        print("  Running memory baseline...")
        results.append(benchmark_memory_only("Memory baseline"))
        time.sleep(0.5)
        gc.collect()

        print("  Running BEFORE benchmark...")
        before = benchmark_text_before(num_req)
        results.append(before)
        gc.collect()
        time.sleep(2)

        print("  Running AFTER benchmark...")
        after = benchmark_text_after(num_req)
        results.append(after)

        print_report(results[-2:], "TEXT GENERATION: BEFORE vs AFTER")
        if args.save:
            save_results(results, args.save)

    print("  ✓ Benchmark complete")


if __name__ == "__main__":
    main()
