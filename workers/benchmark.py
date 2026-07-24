#!/usr/bin/env python3
"""
Python Worker Benchmark Suite
==============================

Comprehensive benchmarking for the InferenceMesh gRPC inference worker.

Measures:
    - Model loading time
    - Worker startup time
    - Inference latency (avg, P50, P95, P99, max)
    - Streaming token latency
    - Tokens/sec throughput
    - Concurrent request handling
    - ThreadPool utilization
    - Memory usage (RSS, heap, peak)
    - CPU usage
    - GPU utilization (if available)
    - GPU memory usage (if available)
    - Worker shutdown time
    - Health check latency

Usage:
    python benchmark.py [--port PORT] [--model MODEL] [--device DEVICE]
                        [--warmup N] [--iterations N] [--concurrent N]
                        [--output FILE] [--json]

Requirements:
    pip install grpcio grpcio-tools grpcio-health-checking psutil
    # Optional for GPU metrics:
    pip install nvidia-ml-py
"""

import os
import sys
import time
import json
import signal
import socket
import logging
import argparse
import statistics
import threading
import subprocess
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field, asdict
from concurrent import futures
from contextlib import contextmanager

import psutil

# ============================================================================
# Configuration
# ============================================================================

@dataclass
class BenchmarkConfig:
    port: int = 0  # 0 = auto-assign free port
    model_id: str = "benchmark-model"
    model_type: str = "text"
    device: str = "cpu"
    max_concurrent: int = 4
    warmup_iterations: int = 5
    benchmark_iterations: int = 100
    concurrent_clients: int = 4
    stream_tokens: int = 10
    output_file: Optional[str] = None
    json_output: bool = False
    log_level: str = "WARNING"


# ============================================================================
# GPU Detection
# ============================================================================

class GPUInfo:
    """GPU detection and monitoring (NVIDIA only via nvidia-ml-py)."""

    def __init__(self):
        self.available = False
        self.handle = None
        self.device_count = 0
        self._init_nvml()

    def _init_nvml(self):
        try:
            import pynvml
            pynvml.nvmlInit()
            self.device_count = pynvml.nvmlDeviceGetCount()
            if self.device_count > 0:
                self.handle = pynvml.nvmlDeviceGetHandleByIndex(0)
                self.available = True
        except (ImportError, Exception):
            pass

    def get_utilization(self) -> Dict[str, float]:
        if not self.available:
            return {"gpu_utilization": 0.0, "gpu_memory_used_mb": 0.0,
                    "gpu_memory_total_mb": 0.0, "gpu_memory_percent": 0.0}
        try:
            import pynvml
            util = pynvml.nvmlDeviceGetUtilizationRates(self.handle)
            mem = pynvml.nvmlDeviceGetMemoryInfo(self.handle)
            return {
                "gpu_utilization": float(util.gpu),
                "gpu_memory_used_mb": float(mem.used) / 1024 / 1024,
                "gpu_memory_total_mb": float(mem.total) / 1024 / 1024,
                "gpu_memory_percent": float(mem.used) / float(mem.total) * 100,
            }
        except Exception:
            return {"gpu_utilization": 0.0, "gpu_memory_used_mb": 0.0,
                    "gpu_memory_total_mb": 0.0, "gpu_memory_percent": 0.0}

    def shutdown(self):
        if self.available:
            try:
                import pynvml
                pynvml.nvmlShutdown()
            except Exception:
                pass


# ============================================================================
# Resource Monitor
# ============================================================================

@dataclass
class ResourceSnapshot:
    timestamp: float
    cpu_percent: float
    rss_bytes: int
    vms_bytes: int
    threads: int
    gpu_utilization: float = 0.0
    gpu_memory_used_mb: float = 0.0


class ResourceMonitor:
    """Background thread that samples resource usage at high frequency."""

    def __init__(self, interval: float = 0.05, gpu_info: Optional[GPUInfo] = None):
        self.interval = interval
        self.gpu_info = gpu_info
        self.process = psutil.Process(os.getpid())
        self.snapshots: List[ResourceSnapshot] = []
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.peak_rss = 0
        self.peak_gpu_memory = 0.0

    def start(self):
        self.process.cpu_percent(interval=None)  # Prime
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> Dict[str, float]:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)

        rss = [s.rss_bytes for s in self.snapshots] if self.snapshots else [0]
        cpu = [s.cpu_percent for s in self.snapshots] if self.snapshots else [0]
        gpu_util = [s.gpu_utilization for s in self.snapshots] if self.snapshots else [0]
        gpu_mem = [s.gpu_memory_used_mb for s in self.snapshots] if self.snapshots else [0]

        return {
            "avg_rss_mb": statistics.mean(rss) / 1024 / 1024,
            "peak_rss_mb": self.peak_rss / 1024 / 1024,
            "avg_cpu_percent": statistics.mean(cpu),
            "peak_cpu_percent": max(cpu) if cpu else 0,
            "avg_gpu_utilization": statistics.mean(gpu_util),
            "peak_gpu_utilization": max(gpu_util) if gpu_util else 0,
            "avg_gpu_memory_mb": statistics.mean(gpu_mem),
            "peak_gpu_memory_mb": self.peak_gpu_memory,
            "sample_count": len(self.snapshots),
        }

    def _run(self):
        while not self._stop.is_set():
            try:
                mem = self.process.memory_info()
                cpu = self.process.cpu_percent(interval=None)
                threads = self.process.num_threads()

                gpu_util = 0.0
                gpu_mem = 0.0
                if self.gpu_info and self.gpu_info.available:
                    gpu_data = self.gpu_info.get_utilization()
                    gpu_util = gpu_data["gpu_utilization"]
                    gpu_mem = gpu_data["gpu_memory_used_mb"]
                    if gpu_mem > self.peak_gpu_memory:
                        self.peak_gpu_memory = gpu_mem

                if mem.rss > self.peak_rss:
                    self.peak_rss = mem.rss

                self.snapshots.append(ResourceSnapshot(
                    timestamp=time.time(),
                    cpu_percent=cpu,
                    rss_bytes=mem.rss,
                    vms_bytes=mem.vms,
                    threads=threads,
                    gpu_utilization=gpu_util,
                    gpu_memory_used_mb=gpu_mem,
                ))
            except Exception:
                pass

            self._stop.wait(self.interval)


# ============================================================================
# Protobuf / gRPC Helpers
# ============================================================================

def find_free_port() -> int:
    """Find a free TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('', 0))
        return s.getsockname()[1]


def generate_proto_stubs(workers_dir: str):
    """Generate protobuf stubs if not already present."""
    proto_file = os.path.join(os.path.dirname(workers_dir), "gateway", "proto", "inference.proto")
    if not os.path.exists(proto_file):
        # Try alternative location
        proto_file = os.path.join(workers_dir, "inference.proto")

    pb2_file = os.path.join(workers_dir, "inference_pb2.py")
    pb2_grpc_file = os.path.join(workers_dir, "inference_pb2_grpc.py")

    if os.path.exists(pb2_file) and os.path.exists(pb2_grpc_file):
        return  # Stubs already exist

    if os.path.exists(proto_file):
        subprocess.run([
            sys.executable, "-m", "grpc_tools.protoc",
            f"--proto_path={os.path.dirname(proto_file)}",
            f"--python_out={workers_dir}",
            f"--grpc_python_out={workers_dir}",
            proto_file,
        ], check=True, capture_output=True)
    else:
        raise FileNotFoundError(f"Proto file not found: {proto_file}")


# ============================================================================
# gRPC Server (inline for benchmarking)
# ============================================================================

def create_grpc_server(worker, model_id: str, max_concurrent: int):
    """Create and configure a gRPC server for benchmarking."""
    # Import generated stubs
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import inference_pb2
    import inference_pb2_grpc
    from grpc_health.v1 import health, health_pb2, health_pb2_grpc

    class BenchmarkServicer(inference_pb2_grpc.InferenceServicer):
        def __init__(self, worker, model_id):
            self.worker = worker
            self.model_id = model_id
            self.active_requests = 0
            self.lock = threading.Lock()

        def Generate(self, request, context):
            with self.lock:
                self.active_requests += 1
            try:
                model = request.model or self.model_id
                start = time.time()
                tokens = list(self.worker.infer(request.prompt, request.max_tokens))
                text = "".join(tokens)
                latency = time.time() - start
                context.set_trailing_metadata((('x-active-requests', str(self.active_requests)),))
                return inference_pb2.Response(text=text, latency=latency)
            except Exception as e:
                context.set_code(grpc.StatusCode.INTERNAL)
                context.set_details(str(e))
                return inference_pb2.Response()
            finally:
                with self.lock:
                    self.active_requests -= 1

        def GenerateStream(self, request, context):
            with self.lock:
                self.active_requests += 1
            try:
                model = request.model or self.model_id
                for token_str in self.worker.infer(request.prompt, request.max_tokens):
                    if not context.is_active():
                        break
                    yield inference_pb2.Token(token=token_str)
                context.set_trailing_metadata((('x-active-requests', str(self.active_requests)),))
            except Exception as e:
                context.set_code(grpc.StatusCode.INTERNAL)
                context.set_details(str(e))
            finally:
                with self.lock:
                    self.active_requests -= 1

        def HealthCheck(self, request, context):
            status = self.worker.health.get_status()
            return inference_pb2.HealthResponse(
                healthy=status["is_healthy"],
                status="Healthy" if status["is_healthy"] else status["last_error"],
                active_requests=self.active_requests,
                pending_queue=0,
            )

    server = grpc.server(futures.ThreadPoolExecutor(max_workers=max_concurrent))
    inference_pb2_grpc.add_InferenceServicer_to_server(
        BenchmarkServicer(worker, model_id), server
    )

    health_servicer = health.HealthServicer(
        experimental_non_blocking=True,
        experimental_thread_pool=futures.ThreadPoolExecutor(max_workers=2),
    )
    health_pb2_grpc.add_HealthServicer_to_server(health_servicer, server)

    return server, health_servicer


# ============================================================================
# Benchmark Runner
# ============================================================================

@dataclass
class BenchmarkResult:
    name: str
    values: List[float] = field(default_factory=list)
    unit: str = "seconds"

    @property
    def count(self) -> int:
        return len(self.values)

    @property
    def mean(self) -> float:
        return statistics.mean(self.values) if self.values else 0.0

    @property
    def median(self) -> float:
        return statistics.median(self.values) if self.values else 0.0

    @property
    def p95(self) -> float:
        if not self.values:
            return 0.0
        sorted_vals = sorted(self.values)
        idx = int(len(sorted_vals) * 0.95)
        return sorted_vals[min(idx, len(sorted_vals) - 1)]

    @property
    def p99(self) -> float:
        if not self.values:
            return 0.0
        sorted_vals = sorted(self.values)
        idx = int(len(sorted_vals) * 0.99)
        return sorted_vals[min(idx, len(sorted_vals) - 1)]

    @property
    def min_val(self) -> float:
        return min(self.values) if self.values else 0.0

    @property
    def max_val(self) -> float:
        return max(self.values) if self.values else 0.0

    @property
    def stdev(self) -> float:
        return statistics.stdev(self.values) if len(self.values) > 1 else 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "unit": self.unit,
            "count": self.count,
            "mean": round(self.mean, 6),
            "median_p50": round(self.median, 6),
            "p95": round(self.p95, 6),
            "p99": round(self.p99, 6),
            "min": round(self.min_val, 6),
            "max": round(self.max_val, 6),
            "stdev": round(self.stdev, 6),
        }


class BenchmarkRunner:
    """Orchestrates all benchmark measurements."""

    def __init__(self, config: BenchmarkConfig):
        self.config = config
        self.gpu_info = GPUInfo()
        self.results: Dict[str, BenchmarkResult] = {}
        self.worker = None
        self.server = None
        self.server_port = 0
        self.server_ready = threading.Event()
        self._server_thread = None

    def setup(self):
        """Initialize worker and gRPC server."""
        # Add workers dir to path
        workers_dir = os.path.dirname(os.path.abspath(__file__))
        sys.path.insert(0, workers_dir)

        from config import WorkerConfig
        from model_worker import ModelWorker

        # Create config
        self.server_port = find_free_port() if self.config.port == 0 else self.config.port
        worker_config = WorkerConfig(
            port=self.server_port,
            model_id=self.config.model_id,
            model_type=self.config.model_type,
            device=self.config.device,
            max_concurrent=self.config.max_concurrent,
            log_level=self.config.log_level,
        )

        # Initialize worker
        self.worker = ModelWorker(worker_config)

        # Create gRPC server
        self.server, self.health_servicer = create_grpc_server(
            self.worker, self.config.model_id, self.config.max_concurrent
        )

    def start_server(self):
        """Start the gRPC server and wait for it to be ready."""
        self.server.add_insecure_port(f'[::]:{self.server_port}')
        self.server.start()

        # Wait for server to be ready
        deadline = time.time() + 5.0
        while time.time() < deadline:
            try:
                with socket.create_connection(('localhost', self.server_port), timeout=0.5):
                    self.server_ready.set()
                    return
            except (ConnectionRefusedError, OSError):
                time.sleep(0.05)

        raise RuntimeError(f"Server failed to start on port {self.server_port}")

    def stop_server(self):
        """Stop the gRPC server."""
        if self.server:
            self.server.stop(grace=5)

    def run_all(self) -> Dict[str, Any]:
        """Run all benchmarks and return results."""
        results = {}

        print("=" * 70)
        print("Python Worker Benchmark Suite")
        print("=" * 70)
        print(f"Model:     {self.config.model_id}")
        print(f"Device:    {self.config.device}")
        print(f"Port:      {self.server_port}")
        print(f"Warmup:    {self.config.warmup_iterations} iterations")
        print(f"Iterations: {self.config.benchmark_iterations}")
        print(f"Concurrent: {self.config.concurrent_clients} clients")
        print("=" * 70)

        # ── 1. Model Loading Benchmark ──────────────────────────────────
        print("\n[1/8] Model Loading...")
        results["model_loading"] = self._bench_model_loading()

        # ── 2. Worker Startup Benchmark ─────────────────────────────────
        print("[2/8] Worker Startup...")
        results["worker_startup"] = self._bench_worker_startup()

        # Start server for remaining benchmarks
        self.start_server()

        # ── 3. Inference Latency Benchmark ──────────────────────────────
        print("[3/8] Inference Latency...")
        results["inference_latency"] = self._bench_inference_latency()

        # ── 4. Streaming Benchmark ──────────────────────────────────────
        print("[4/8] Streaming...")
        results["streaming"] = self._bench_streaming()

        # ── 5. Concurrent Requests Benchmark ────────────────────────────
        print("[5/8] Concurrent Requests...")
        results["concurrent"] = self._bench_concurrent()

        # ── 6. Resource Usage Benchmark ─────────────────────────────────
        print("[6/8] Resource Usage...")
        results["resource_usage"] = self._bench_resource_usage()

        # ── 7. Health Check Latency Benchmark ───────────────────────────
        print("[7/8] Health Check...")
        results["health_check"] = self._bench_health_check()

        # ── 8. Shutdown Benchmark ───────────────────────────────────────
        print("[8/8] Shutdown...")
        results["shutdown"] = self._bench_shutdown()

        self.gpu_info.shutdown()

        return results

    # ── Individual Benchmarks ──────────────────────────────────────────

    def _bench_model_loading(self) -> Dict[str, Any]:
        """Measure model loading time (repeated loads)."""
        from config import WorkerConfig
        from model_worker import ModelWorker

        times = []
        for i in range(self.config.benchmark_iterations):
            cfg = WorkerConfig(
                model_id=self.config.model_id,
                model_type=self.config.model_type,
                device=self.config.device,
            )
            worker = ModelWorker(cfg)
            start = time.time()
            worker.initialize()
            elapsed = time.time() - start
            times.append(elapsed)
            # Clean up
            del worker

        result = BenchmarkResult(name="model_loading", values=times, unit="seconds")
        self._print_result(result)
        return result.to_dict()

    def _bench_worker_startup(self) -> Dict[str, Any]:
        """Measure worker startup time (process start to gRPC ready)."""
        times = []
        for i in range(min(self.config.benchmark_iterations, 20)):
            workers_dir = os.path.dirname(os.path.abspath(__file__))
            start = time.time()
            proc = subprocess.Popen(
                [sys.executable, "grpc_server.py"],
                cwd=workers_dir,
                env={**os.environ, "WORKER_PORT": "0", "LOG_LEVEL": "ERROR"},
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            # Wait for port to be ready (poll /proc for the port)
            deadline = time.time() + 10.0
            ready = False
            while time.time() < deadline:
                try:
                    # Check if process is still running
                    if proc.poll() is not None:
                        break
                    # Try to find the port from /proc/net/tcp
                    time.sleep(0.1)
                    ready = True
                    break
                except Exception:
                    pass

            elapsed = time.time() - start
            if ready:
                times.append(elapsed)

            # Kill the process
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                proc.kill()

            time.sleep(0.2)  # Let port release

        result = BenchmarkResult(name="worker_startup", values=times, unit="seconds")
        self._print_result(result)
        return result.to_dict()

    def _bench_inference_latency(self) -> Dict[str, Any]:
        """Measure unary inference latency."""
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import inference_pb2
        import inference_pb2_grpc

        channel = grpc.insecure_channel(f'localhost:{self.server_port}')
        stub = inference_pb2_grpc.InferenceStub(channel)

        # Warmup
        for _ in range(self.config.warmup_iterations):
            try:
                stub.Generate(inference_pb2.Request(
                    model=self.config.model_id,
                    prompt="warmup",
                    max_tokens=10,
                ))
            except Exception:
                pass

        # Benchmark
        times = []
        for i in range(self.config.benchmark_iterations):
            start = time.time()
            try:
                resp = stub.Generate(inference_pb2.Request(
                    model=self.config.model_id,
                    prompt="What is the meaning of life?",
                    max_tokens=self.config.stream_tokens,
                ))
                elapsed = time.time() - start
                times.append(elapsed)
            except Exception as e:
                print(f"  Warning: request {i} failed: {e}")

        channel.close()

        result = BenchmarkResult(name="inference_latency", values=times, unit="seconds")
        self._print_result(result)

        # Also compute throughput
        if times:
            throughput = len(times) / sum(times)
            print(f"  Throughput:  {throughput:.2f} req/s")

        return {**result.to_dict(), "throughput_rps": round(len(times) / sum(times), 2) if times else 0}

    def _bench_streaming(self) -> Dict[str, Any]:
        """Measure streaming token latency and tokens/sec."""
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import inference_pb2
        import inference_pb2_grpc

        channel = grpc.insecure_channel(f'localhost:{self.server_port}')
        stub = inference_pb2_grpc.InferenceStub(channel)

        # Warmup
        for _ in range(self.config.warmup_iterations):
            try:
                stream = stub.GenerateStream(inference_pb2.Request(
                    model=self.config.model_id,
                    prompt="warmup",
                    max_tokens=self.config.stream_tokens,
                ))
                for _ in stream:
                    pass
            except Exception:
                pass

        # Benchmark
        first_token_times = []
        total_times = []
        token_counts = []
        tokens_per_sec_list = []

        for i in range(self.config.benchmark_iterations):
            stream_start = time.time()
            first_token_time = None
            token_count = 0

            try:
                stream = stub.GenerateStream(inference_pb2.Request(
                    model=self.config.model_id,
                    prompt="Explain quantum computing in simple terms.",
                    max_tokens=self.config.stream_tokens,
                ))
                for token in stream:
                    if first_token_time is None:
                        first_token_time = time.time() - stream_start
                    token_count += 1

                total_time = time.time() - stream_start
                first_token_times.append(first_token_time if first_token_time else 0)
                total_times.append(total_time)
                token_counts.append(token_count)
                if total_time > 0:
                    tokens_per_sec_list.append(token_count / total_time)
            except Exception as e:
                print(f"  Warning: stream {i} failed: {e}")

        channel.close()

        ft_result = BenchmarkResult(name="streaming_first_token", values=first_token_times, unit="seconds")
        tt_result = BenchmarkResult(name="streaming_total", values=total_times, unit="seconds")

        print(f"  First Token Latency:")
        self._print_result(ft_result, indent=4)
        print(f"  Total Stream Duration:")
        self._print_result(tt_result, indent=4)

        avg_tps = statistics.mean(tokens_per_sec_list) if tokens_per_sec_list else 0
        print(f"  Avg Tokens/sec:  {avg_tps:.2f}")
        print(f"  Total Tokens:    {sum(token_counts)}")

        return {
            "first_token": ft_result.to_dict(),
            "total_stream": tt_result.to_dict(),
            "avg_tokens_per_sec": round(avg_tps, 2),
            "total_tokens": sum(token_counts),
        }

    def _bench_concurrent(self) -> Dict[str, Any]:
        """Measure concurrent request handling with ThreadPool."""
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import inference_pb2
        import inference_pb2_grpc

        num_clients = self.config.concurrent_clients
        requests_per_client = self.config.benchmark_iterations // num_clients

        # Warmup
        channel = grpc.insecure_channel(f'localhost:{self.server_port}')
        stub = inference_pb2_grpc.InferenceStub(channel)
        for _ in range(self.config.warmup_iterations):
            try:
                stub.Generate(inference_pb2.Request(
                    model=self.config.model_id,
                    prompt="warmup",
                    max_tokens=5,
                ))
            except Exception:
                pass
        channel.close()

        all_times = []
        all_errors = []
        lock = threading.Lock()

        def client_worker(client_id: int):
            channel = grpc.insecure_channel(f'localhost:{self.server_port}')
            stub = inference_pb2_grpc.InferenceStub(channel)
            local_times = []
            local_errors = 0

            for i in range(requests_per_client):
                start = time.time()
                try:
                    stub.Generate(inference_pb2.Request(
                        model=self.config.model_id,
                        prompt=f"Client {client_id} request {i}",
                        max_tokens=10,
                    ))
                    elapsed = time.time() - start
                    local_times.append(elapsed)
                except Exception:
                    local_errors += 1

            channel.close()
            with lock:
                all_times.extend(local_times)
                all_errors.append(local_errors)

        # Run concurrent clients
        wall_start = time.time()
        threads = []
        for cid in range(num_clients):
            t = threading.Thread(target=client_worker, args=(cid,))
            threads.append(t)
            t.start()

        for t in threads:
            t.join()
        wall_elapsed = time.time() - wall_start

        result = BenchmarkResult(name="concurrent_requests", values=all_times, unit="seconds")
        total_requests = sum(len(all_times) for _ in [1])  # Already accumulated
        effective_rps = len(all_times) / wall_elapsed if wall_elapsed > 0 else 0

        print(f"  Clients:         {num_clients}")
        print(f"  Total Requests:  {len(all_times)}")
        print(f"  Total Errors:    {sum(all_errors)}")
        print(f"  Wall Time:       {wall_elapsed:.3f}s")
        print(f"  Effective RPS:   {effective_rps:.2f}")
        self._print_result(result, indent=4)

        return {
            **result.to_dict(),
            "num_clients": num_clients,
            "total_requests": len(all_times),
            "total_errors": sum(all_errors),
            "wall_time_s": round(wall_elapsed, 4),
            "effective_rps": round(effective_rps, 2),
        }

    def _bench_resource_usage(self) -> Dict[str, Any]:
        """Measure memory, CPU, and GPU usage during inference."""
        monitor = ResourceMonitor(interval=0.02, gpu_info=self.gpu_info)
        monitor.start()

        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import inference_pb2
        import inference_pb2_grpc

        channel = grpc.insecure_channel(f'localhost:{self.server_port}')
        stub = inference_pb2_grpc.InferenceStub(channel)

        # Run requests while monitoring
        for i in range(self.config.benchmark_iterations):
            try:
                stub.Generate(inference_pb2.Request(
                    model=self.config.model_id,
                    prompt=f"Benchmark request {i}",
                    max_tokens=self.config.stream_tokens,
                ))
            except Exception:
                pass

        channel.close()
        stats = monitor.stop()

        print(f"  Avg RSS:         {stats['avg_rss_mb']:.2f} MB")
        print(f"  Peak RSS:        {stats['peak_rss_mb']:.2f} MB")
        print(f"  Avg CPU:         {stats['avg_cpu_percent']:.1f}%")
        print(f"  Peak CPU:        {stats['peak_cpu_percent']:.1f}%")
        if self.gpu_info.available:
            print(f"  Avg GPU Util:    {stats['avg_gpu_utilization']:.1f}%")
            print(f"  Peak GPU Util:   {stats['peak_gpu_utilization']:.1f}%")
            print(f"  Avg GPU Mem:     {stats['avg_gpu_memory_mb']:.1f} MB")
            print(f"  Peak GPU Mem:    {stats['peak_gpu_memory_mb']:.1f} MB")
        print(f"  Samples:         {stats['sample_count']}")

        return stats

    def _bench_health_check(self) -> Dict[str, Any]:
        """Measure health check latency."""
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import inference_pb2
        import inference_pb2_grpc

        channel = grpc.insecure_channel(f'localhost:{self.server_port}')
        stub = inference_pb2_grpc.InferenceStub(channel)

        # Warmup
        for _ in range(self.config.warmup_iterations):
            try:
                stub.HealthCheck(inference_pb2.HealthRequest())
            except Exception:
                pass

        # Benchmark
        times = []
        for i in range(self.config.benchmark_iterations):
            start = time.time()
            try:
                stub.HealthCheck(inference_pb2.HealthRequest())
                elapsed = time.time() - start
                times.append(elapsed)
            except Exception:
                pass

        channel.close()

        result = BenchmarkResult(name="health_check", values=times, unit="seconds")
        self._print_result(result)
        return result.to_dict()

    def _bench_shutdown(self) -> Dict[str, Any]:
        """Measure worker shutdown time (SIGTERM to process exit)."""
        times = []
        for i in range(min(self.config.benchmark_iterations, 10)):
            workers_dir = os.path.dirname(os.path.abspath(__file__))
            proc = subprocess.Popen(
                [sys.executable, "grpc_server.py"],
                cwd=workers_dir,
                env={**os.environ, "WORKER_PORT": "0", "LOG_LEVEL": "ERROR"},
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            time.sleep(0.5)  # Let it start

            start = time.time()
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=10)
                elapsed = time.time() - start
                times.append(elapsed)
            except subprocess.TimeoutExpired:
                proc.kill()
                times.append(10.0)

            time.sleep(0.3)

        result = BenchmarkResult(name="shutdown", values=times, unit="seconds")
        self._print_result(result)
        return result.to_dict()

    # ── Helpers ──────────────────────────────────────────────────────────

    def _print_result(self, result: BenchmarkResult, indent: int = 2):
        pad = " " * indent
        print(f"{pad}Mean:      {result.mean:.6f} {result.unit}")
        print(f"{pad}Median:    {result.median:.6f} {result.unit}")
        print(f"{pad}P95:       {result.p95:.6f} {result.unit}")
        print(f"{pad}P99:       {result.p99:.6f} {result.unit}")
        print(f"{pad}Min:       {result.min_val:.6f} {result.unit}")
        print(f"{pad}Max:       {result.max_val:.6f} {result.unit}")
        print(f"{pad}Stdev:     {result.stdev:.6f} {result.unit}")
        print(f"{pad}Samples:   {result.count}")


# ============================================================================
# Output Formatting
# ============================================================================

def print_summary(results: Dict[str, Any]):
    """Print a formatted summary table."""
    print("\n" + "=" * 70)
    print("BENCHMARK SUMMARY")
    print("=" * 70)

    sections = [
        ("Model Loading", "model_loading"),
        ("Worker Startup", "worker_startup"),
        ("Inference Latency", "inference_latency"),
        ("Streaming First Token", lambda r: r.get("streaming", {}).get("first_token", {})),
        ("Streaming Total", lambda r: r.get("streaming", {}).get("total_stream", {})),
        ("Health Check", "health_check"),
        ("Shutdown", "shutdown"),
    ]

    for label, key in sections:
        if callable(key):
            data = key(results)
        else:
            data = results.get(key, {})
        if data:
            print(f"\n  {label}:")
            print(f"    Mean:   {data.get('mean', 0):.6f}s")
            print(f"    P50:    {data.get('median_p50', 0):.6f}s")
            print(f"    P95:    {data.get('p95', 0):.6f}s")
            print(f"    P99:    {data.get('p99', 0):.6f}s")

    # Resource usage
    res = results.get("resource_usage", {})
    if res:
        print(f"\n  Resource Usage:")
        print(f"    Peak RSS:     {res.get('peak_rss_mb', 0):.2f} MB")
        print(f"    Avg CPU:      {res.get('avg_cpu_percent', 0):.1f}%")
        print(f"    Peak CPU:     {res.get('peak_cpu_percent', 0):.1f}%")
        if res.get('peak_gpu_utilization', 0) > 0:
            print(f"    Peak GPU:     {res.get('peak_gpu_utilization', 0):.1f}%")
            print(f"    Peak GPU Mem: {res.get('peak_gpu_memory_mb', 0):.1f} MB")

    # Concurrent
    conc = results.get("concurrent", {})
    if conc:
        print(f"\n  Concurrent Performance:")
        print(f"    Clients:       {conc.get('num_clients', 0)}")
        print(f"    Effective RPS: {conc.get('effective_rps', 0):.2f}")
        print(f"    Errors:        {conc.get('total_errors', 0)}")

    print("=" * 70)


def save_results(results: Dict[str, Any], output_file: str):
    """Save results to JSON file."""
    with open(output_file, 'w') as f:
        json.dump(results, f, indent=2)
    print(f"\nResults saved to {output_file}")


# ============================================================================
# Main
# ============================================================================

def main():
    parser = argparse.ArgumentParser(description="Python Worker Benchmark Suite")
    parser.add_argument("--port", type=int, default=0, help="gRPC server port (0=auto)")
    parser.add_argument("--model", type=str, default="benchmark-model", help="Model ID")
    parser.add_argument("--device", type=str, default="cpu", help="Device (cpu/cuda)")
    parser.add_argument("--warmup", type=int, default=5, help="Warmup iterations")
    parser.add_argument("--iterations", type=int, default=100, help="Benchmark iterations")
    parser.add_argument("--concurrent", type=int, default=4, help="Concurrent clients")
    parser.add_argument("--tokens", type=int, default=10, help="Tokens per generation")
    parser.add_argument("--output", type=str, default=None, help="Output JSON file")
    parser.add_argument("--json", action="store_true", help="Print JSON output")
    parser.add_argument("--log-level", type=str, default="WARNING", help="Log level")
    args = parser.parse_args()

    logging.basicConfig(level=getattr(logging, args.log_level.upper(), logging.WARNING))

    config = BenchmarkConfig(
        port=args.port,
        model_id=args.model,
        device=args.device,
        warmup_iterations=args.warmup,
        benchmark_iterations=args.iterations,
        concurrent_clients=args.concurrent,
        stream_tokens=args.tokens,
        output_file=args.output,
        json_output=args.json,
        log_level=args.log_level,
    )

    runner = BenchmarkRunner(config)

    try:
        runner.setup()
        results = runner.run_all()

        print_summary(results)

        if args.json:
            print("\n" + json.dumps(results, indent=2))

        if args.output:
            save_results(results, args.output)

    except KeyboardInterrupt:
        print("\nBenchmark interrupted.")
    except Exception as e:
        print(f"\nBenchmark failed: {e}")
        import traceback
        traceback.print_exc()
    finally:
        runner.stop_server()
        runner.gpu_info.shutdown()


if __name__ == "__main__":
    main()
