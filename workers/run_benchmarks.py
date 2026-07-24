#!/usr/bin/env python3
"""
Run All Worker Benchmarks
==========================

Master script that runs all benchmark suites and produces a unified report.

Usage:
    python run_benchmarks.py [--output-dir DIR] [--json]

Output:
    - Console output with formatted tables
    - JSON files for each benchmark suite
    - Combined summary report
"""

import os
import sys
import json
import time
import argparse
import subprocess
from pathlib import Path
from datetime import datetime

WORKERS_DIR = os.path.dirname(os.path.abspath(__file__))


def run_benchmark(script: str, args: list, description: str) -> dict:
    """Run a benchmark script and return parsed results."""
    print(f"\n{'='*70}")
    print(f"  {description}")
    print(f"{'='*70}\n")

    cmd = [sys.executable, script] + args
    result = subprocess.run(
        cmd,
        cwd=WORKERS_DIR,
        capture_output=True,
        text=True,
        timeout=300,
    )

    print(result.stdout)
    if result.stderr:
        print(f"STDERR:\n{result.stderr}", file=sys.stderr)

    return {
        "script": script,
        "returncode": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


def main():
    parser = argparse.ArgumentParser(description="Run All Worker Benchmarks")
    parser.add_argument("--output-dir", type=str, default=os.path.join(WORKERS_DIR, "bench_results"),
                        help="Output directory for results")
    parser.add_argument("--json", action="store_true", help="Print JSON to stdout")
    parser.add_argument("--iterations", type=int, default=100, help="Iterations per benchmark")
    parser.add_argument("--warmup", type=int, default=10, help="Warmup iterations")
    parser.add_argument("--skip-gpu", action="store_true", help="Skip GPU benchmarks")
    parser.add_argument("--skip-grpc", action="store_true", help="Skip gRPC server benchmarks")
    args = parser.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    all_results = {
        "timestamp": timestamp,
        "benchmarks": {},
    }

    print("\n" + "#" * 70)
    print("#  InferenceMesh Worker Benchmark Suite")
    print(f"#  Started: {datetime.now().isoformat()}")
    print(f"#  Output:  {args.output_dir}")
    print("#" * 70)

    start_time = time.time()

    # 1. Micro-benchmarks (no gRPC server needed)
    if not args.skip_grpc:
        result = run_benchmark(
            "bench_micro.py",
            ["--iterations", str(args.iterations), "--warmup", str(args.warmup),
             "--output", os.path.join(args.output_dir, f"micro_{timestamp}.json")],
            "MICRO-BENCHMARKS (Core Components)"
        )
        all_results["benchmarks"]["micro"] = result

    # 2. Full gRPC server benchmarks
    if not args.skip_grpc:
        result = run_benchmark(
            "benchmark.py",
            ["--iterations", str(args.iterations), "--warmup", str(args.warmup),
             "--output", os.path.join(args.output_dir, f"grpc_{timestamp}.json")],
            "gRPC SERVER BENCHMARKS (Full Stack)"
        )
        all_results["benchmarks"]["grpc"] = result

    # 3. GPU benchmarks
    if not args.skip_gpu:
        result = run_benchmark(
            "bench_gpu.py",
            ["--iterations", "1000",
             "--output", os.path.join(args.output_dir, f"gpu_{timestamp}.json")],
            "GPU BENCHMARKS"
        )
        all_results["benchmarks"]["gpu"] = result

    elapsed = time.time() - start_time

    # Save combined results
    all_results["elapsed_seconds"] = round(elapsed, 2)
    combined_path = os.path.join(args.output_dir, f"combined_{timestamp}.json")
    with open(combined_path, 'w') as f:
        json.dump(all_results, f, indent=2)

    print("\n" + "#" * 70)
    print(f"#  Benchmark Suite Complete")
    print(f"#  Total Time: {elapsed:.1f}s")
    print(f"#  Results:    {args.output_dir}/")
    print(f"#  Combined:   {combined_path}")
    print("#" * 70)

    if args.json:
        print(json.dumps(all_results, indent=2))


if __name__ == "__main__":
    main()
