#!/usr/bin/env python3
"""
GPU Benchmark Script
=====================

Measures GPU-specific metrics for the inference worker.

Measures:
    - GPU utilization over time
    - GPU memory usage over time
    - GPU memory peak
    - GPU compute throughput (if applicable)
    - CPU-GPU transfer overhead

Usage:
    python bench_gpu.py [--iterations N] [--device cuda]

Requirements:
    pip install nvidia-ml-py
    # or
    pip install torch  # for torch.cuda metrics
"""

import os
import sys
import time
import json
import threading
import argparse
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, asdict

WORKERS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, WORKERS_DIR)


# ============================================================================
# GPU Detection
# ============================================================================

class GPUMonitor:
    """GPU monitoring using nvidia-ml-py or torch.cuda."""

    def __init__(self, device: str = "cuda"):
        self.device = device
        self.available = False
        self.backend = None
        self.handle = None
        self.snapshots: List[Dict[str, float]] = []
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self._init_backend()

    def _init_backend(self):
        # Try nvidia-ml-py first
        try:
            import pynvml
            pynvml.nvmlInit()
            self.handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            self.available = True
            self.backend = "pynvml"
            name = pynvml.nvmlDeviceGetName(self.handle)
            if isinstance(name, bytes):
                name = name.decode()
            print(f"GPU detected: {name}")
            return
        except (ImportError, Exception) as e:
            pass

        # Try torch.cuda
        try:
            import torch
            if torch.cuda.is_available():
                self.available = True
                self.backend = "torch"
                print(f"GPU detected: {torch.cuda.get_device_name(0)}")
                return
        except (ImportError, Exception):
            pass

        print("No GPU detected — GPU benchmarks will be skipped.")

    def get_utilization(self) -> Dict[str, float]:
        if not self.available:
            return {
                "gpu_utilization": 0.0,
                "gpu_memory_used_mb": 0.0,
                "gpu_memory_total_mb": 0.0,
                "gpu_memory_percent": 0.0,
                "gpu_temperature": 0.0,
                "gpu_power_watts": 0.0,
            }

        if self.backend == "pynvml":
            import pynvml
            try:
                util = pynvml.nvmlDeviceGetUtilizationRates(self.handle)
                mem = pynvml.nvmlDeviceGetMemoryInfo(self.handle)
                temp = pynvml.nvmlDeviceGetTemperature(self.handle, pynvml.NVML_TEMPERATURE_GPU)
                try:
                    power = pynvml.nvmlDeviceGetPowerUsage(self.handle) / 1000.0
                except Exception:
                    power = 0.0
                return {
                    "gpu_utilization": float(util.gpu),
                    "gpu_memory_used_mb": float(mem.used) / 1024 / 1024,
                    "gpu_memory_total_mb": float(mem.total) / 1024 / 1024,
                    "gpu_memory_percent": float(mem.used) / float(mem.total) * 100,
                    "gpu_temperature": float(temp),
                    "gpu_power_watts": power,
                }
            except Exception:
                return self._empty()

        elif self.backend == "torch":
            import torch
            try:
                used = torch.cuda.memory_allocated(0)
                total = torch.cuda.get_device_properties(0).total_mem
                return {
                    "gpu_utilization": 0.0,  # torch doesn't expose utilization directly
                    "gpu_memory_used_mb": used / 1024 / 1024,
                    "gpu_memory_total_mb": total / 1024 / 1024,
                    "gpu_memory_percent": used / total * 100 if total > 0 else 0,
                    "gpu_temperature": 0.0,
                    "gpu_power_watts": 0.0,
                }
            except Exception:
                return self._empty()

        return self._empty()

    def _empty(self) -> Dict[str, float]:
        return {
            "gpu_utilization": 0.0,
            "gpu_memory_used_mb": 0.0,
            "gpu_memory_total_mb": 0.0,
            "gpu_memory_percent": 0.0,
            "gpu_temperature": 0.0,
            "gpu_power_watts": 0.0,
        }

    def start_monitoring(self, interval: float = 0.05):
        self._stop.clear()
        self.snapshots = []
        self._thread = threading.Thread(target=self._monitor_loop, args=(interval,), daemon=True)
        self._thread.start()

    def stop_monitoring(self) -> Dict[str, Any]:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)

        if not self.snapshots:
            return self._empty() | {"sample_count": 0}

        gpu_utils = [s["gpu_utilization"] for s in self.snapshots]
        gpu_mems = [s["gpu_memory_used_mb"] for s in self.snapshots]
        temps = [s["gpu_temperature"] for s in self.snapshots]
        powers = [s["gpu_power_watts"] for s in self.snapshots]

        return {
            "avg_gpu_utilization": sum(gpu_utils) / len(gpu_utils),
            "peak_gpu_utilization": max(gpu_utils),
            "avg_gpu_memory_mb": sum(gpu_mems) / len(gpu_mems),
            "peak_gpu_memory_mb": max(gpu_mems),
            "gpu_memory_total_mb": self.snapshots[0]["gpu_memory_total_mb"],
            "avg_temperature": sum(temps) / len(temps),
            "peak_temperature": max(temps),
            "avg_power_watts": sum(powers) / len(powers),
            "peak_power_watts": max(powers),
            "sample_count": len(self.snapshots),
        }

    def _monitor_loop(self, interval: float):
        while not self._stop.is_set():
            try:
                self.snapshots.append(self.get_utilization())
            except Exception:
                pass
            self._stop.wait(interval)

    def shutdown(self):
        if self.backend == "pynvml":
            try:
                import pynvml
                pynvml.nvmlShutdown()
            except Exception:
                pass


# ============================================================================
# GPU Benchmarks
# ============================================================================

def bench_gpu_memory_transfer(iterations: int = 1000) -> Dict[str, float]:
    """Benchmark CPU-GPU memory transfer overhead using torch."""
    try:
        import torch
        if not torch.cuda.is_available():
            return {"error": "CUDA not available"}
        # Test if we can actually use the device
        test = torch.randn(10, device="cuda")
        del test
        torch.cuda.synchronize()
    except Exception as e:
        return {"error": f"CUDA not usable: {e}"}

    device = torch.device("cuda")
    sizes = [1024, 10240, 102400]  # bytes
    results = {}

    for size in sizes:
        host_data = torch.randn(size // 4, dtype=torch.float32)
        times = []

        # Warmup
        for _ in range(100):
            _ = host_data.to(device)
            torch.cuda.synchronize(device)

        # Benchmark
        for _ in range(iterations):
            start = time.perf_counter()
            device_data = host_data.to(device)
            torch.cuda.synchronize(device)
            elapsed = time.perf_counter() - start
            times.append(elapsed)

        avg_us = sum(times) / len(times) * 1e6
        results[f"transfer_{size}B"] = {
            "avg_microseconds": round(avg_us, 3),
            "bandwidth_gb_s": round(size / (sum(times) / len(times)) / 1e9, 3) if times else 0,
        }
        print(f"  {size}B transfer: {avg_us:.1f} μs  "
              f"({results[f'transfer_{size}B']['bandwidth_gb_s']:.2f} GB/s)")

    return results


def bench_gpu_kernel_launch(iterations: int = 1000) -> Dict[str, float]:
    """Benchmark GPU kernel launch overhead."""
    try:
        import torch
        if not torch.cuda.is_available():
            return {"error": "CUDA not available"}
        # Test if we can actually use the device
        test = torch.randn(10, device="cuda")
        del test
        torch.cuda.synchronize()
    except Exception as e:
        return {"error": f"CUDA not usable: {e}"}

    device = torch.device("cuda")
    a = torch.randn(1024, device=device)
    b = torch.randn(1024, device=device)

    # Warmup
    for _ in range(100):
        _ = a + b
        torch.cuda.synchronize(device)

    times = []
    for _ in range(iterations):
        start = time.perf_counter()
        _ = a + b
        torch.cuda.synchronize(device)
        elapsed = time.perf_counter() - start
        times.append(elapsed)

    avg_us = sum(times) / len(times) * 1e6
    print(f"  Kernel launch: {avg_us:.1f} μs")
    return {
        "avg_microseconds": round(avg_us, 3),
        "min_microseconds": round(min(times) * 1e6, 3),
        "max_microseconds": round(max(times) * 1e6, 3),
    }


def bench_gpu_matmul(sizes: List[int] = None, iterations: int = 100) -> Dict[str, Any]:
    """Benchmark GPU matrix multiplication throughput."""
    try:
        import torch
        if not torch.cuda.is_available():
            return {"error": "CUDA not available"}
        # Test if we can actually use the device
        test = torch.randn(10, device="cuda")
        del test
        torch.cuda.synchronize()
    except Exception as e:
        return {"error": f"CUDA not usable: {e}"}

    if sizes is None:
        sizes = [256, 512, 1024, 2048]

    device = torch.device("cuda")
    results = {}

    for size in sizes:
        a = torch.randn(size, size, device=device, dtype=torch.float32)
        b = torch.randn(size, size, device=device, dtype=torch.float32)

        # Warmup
        for _ in range(20):
            _ = torch.mm(a, b)
            torch.cuda.synchronize(device)

        times = []
        for _ in range(iterations):
            start = time.perf_counter()
            _ = torch.mm(a, b)
            torch.cuda.synchronize(device)
            elapsed = time.perf_counter() - start
            times.append(elapsed)

        avg_ms = sum(times) / len(times) * 1000
        flops = 2 * size ** 3  # 2*M*N*K for matmul
        tflops = flops / (sum(times) / len(times)) / 1e12

        results[f"matmul_{size}x{size}"] = {
            "avg_ms": round(avg_ms, 3),
            "tflops": round(tflops, 3),
        }
        print(f"  {size}x{size} matmul: {avg_ms:.2f} ms  ({tflops:.2f} TFLOPS)")

    return results


# ============================================================================
# Main
# ============================================================================

def main():
    parser = argparse.ArgumentParser(description="GPU Benchmark Script")
    parser.add_argument("--device", type=str, default="cuda", help="Device (cuda/cpu)")
    parser.add_argument("--iterations", type=int, default=1000, help="Iterations")
    parser.add_argument("--output", type=str, default=None, help="Output JSON file")
    parser.add_argument("--json", action="store_true", help="Print JSON")
    args = parser.parse_args()

    print("=" * 60)
    print("GPU Benchmark Suite")
    print("=" * 60)

    gpu = GPUMonitor(args.device)

    if not gpu.available:
        print("\nNo GPU available. Skipping GPU benchmarks.")
        return

    results = {}

    # 1. GPU utilization during idle
    print("\n[1/4] GPU Idle Utilization...")
    gpu.start_monitoring(interval=0.1)
    time.sleep(2.0)
    idle_stats = gpu.stop_monitoring()
    results["idle"] = idle_stats
    print(f"  Avg Utilization: {idle_stats.get('avg_gpu_utilization', 0):.1f}%")
    print(f"  Avg Memory:      {idle_stats.get('avg_gpu_memory_mb', 0):.1f} MB")

    # 2. Memory transfer
    print("\n[2/4] Memory Transfer...")
    transfer_result = bench_gpu_memory_transfer(args.iterations)
    results["memory_transfer"] = transfer_result
    if "error" in transfer_result:
        print(f"  SKIPPED: {transfer_result['error']}")
    else:
        pass  # Results already printed by the function

    # 3. Kernel launch
    print("\n[3/4] Kernel Launch...")
    kernel_result = bench_gpu_kernel_launch(args.iterations)
    results["kernel_launch"] = kernel_result
    if "error" in kernel_result:
        print(f"  SKIPPED: {kernel_result['error']}")
    else:
        pass  # Results already printed by the function

    # 4. Matmul throughput
    print("\n[4/4] Matmul Throughput...")
    matmul_result = bench_gpu_matmul(iterations=100)
    results["matmul"] = matmul_result
    if "error" in matmul_result:
        print(f"  SKIPPED: {matmul_result['error']}")
    else:
        pass  # Results already printed by the function

    # 5. GPU utilization during compute
    print("\n[5/5] GPU Utilization During Compute...")
    try:
        import torch
        if torch.cuda.is_available():
            # Test if CUDA is actually usable
            test = torch.randn(10, device="cuda")
            del test
            torch.cuda.synchronize()

            gpu.start_monitoring(interval=0.02)
            device = torch.device("cuda")
            a = torch.randn(4096, 4096, device=device)
            b = torch.randn(4096, 4096, device=device)
            for _ in range(50):
                _ = torch.mm(a, b)
                torch.cuda.synchronize(device)
            compute_stats = gpu.stop_monitoring()
            results["compute"] = compute_stats
            print(f"  Avg Utilization: {compute_stats.get('avg_gpu_utilization', 0):.1f}%")
            print(f"  Peak Memory:     {compute_stats.get('peak_gpu_memory_mb', 0):.1f} MB")
        else:
            print("  SKIPPED: CUDA not available")
    except Exception as e:
        print(f"  SKIPPED: {e}")
        results["compute"] = {"error": str(e)}

    # Summary
    print("\n" + "=" * 60)
    print("GPU BENCHMARK SUMMARY")
    print("=" * 60)

    if "idle" in results:
        print(f"\n  Idle State:")
        print(f"    GPU Utilization: {results['idle'].get('avg_gpu_utilization', 0):.1f}%")
        print(f"    GPU Memory:      {results['idle'].get('avg_gpu_memory_mb', 0):.1f} MB")

    if "compute" in results:
        print(f"\n  Compute State:")
        print(f"    GPU Utilization: {results['compute'].get('avg_gpu_utilization', 0):.1f}%")
        print(f"    Peak Memory:     {results['compute'].get('peak_gpu_memory_mb', 0):.1f} MB")

    if "matmul" in results and isinstance(results["matmul"], dict):
        print(f"\n  Matmul Throughput:")
        for k, v in results["matmul"].items():
            if isinstance(v, dict):
                print(f"    {k}: {v.get('tflops', 0):.2f} TFLOPS")

    print("=" * 60)

    gpu.shutdown()

    if args.json:
        print("\n" + json.dumps(results, indent=2))

    if args.output:
        with open(args.output, 'w') as f:
            json.dump(results, f, indent=2)
        print(f"\nResults saved to {args.output}")


if __name__ == "__main__":
    main()
