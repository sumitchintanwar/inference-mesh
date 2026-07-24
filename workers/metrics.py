"""
Worker Metrics Module — Instrumentation for the Python gRPC inference worker.

Every metric collected by the worker is documented below.

PROMETHEUS COUNTERS (monotonically increasing):
    worker.requests.total                    — Total gRPC inference requests received
    worker.requests.successful.total         — Total successful inference requests
    worker.requests.failed.total             — Total failed inference requests
    worker.retries.total                     — Total retry attempts (if worker-side retries are added)
    worker.streaming.tokens.total            — Total tokens yielded across all streams

PROMETHEUS HISTOGRAMS (latency distributions in seconds):
    worker.inference.duration_seconds        — Time spent executing inference (prompt → last token)
    worker.inference.first_token.duration_seconds — Time from request to first token yielded
    worker.health_check.duration_seconds     — Time to evaluate health status
    worker.grpc_request.duration_seconds     — End-to-end gRPC request duration (Receive → Send)
    worker.model_load.duration_seconds       — Time to load the model into memory
    worker.worker_startup.duration_seconds   — Wall-clock time from process start to gRPC server ready
    worker.shutdown.duration_seconds         — Time from SIGTERM to process exit

PROMETHEUS GAUGES (point-in-time values):
    worker.inflight_requests                 — Number of requests currently being processed
    worker.memory.rss_bytes                  — Process RSS (Resident Set Size) in bytes
    worker.memory.heap_bytes                 — Process heap usage in bytes (if available)
    worker.cpu.usage_percent                 — Process CPU utilization percentage
    worker.health.status                     — 1 if healthy, 0 if unhealthy

PROMETHEUS INFO:
    worker.info                              — Static info: model_id, model_type, device, version
"""

import os
import time
import threading
import logging
import psutil
from typing import Optional

from prometheus_client import (
    Counter,
    Histogram,
    Gauge,
    Info,
    start_http_server,
)

logger = logging.getLogger(__name__)

# ============================================================================
# Prometheus Instruments
# ============================================================================

# ── Counters ──────────────────────────────────────────────────────────────

worker_requests_total = Counter(
    "worker_requests_total",
    "Total gRPC inference requests received",
    ["model", "method"],  # method: "Generate" or "GenerateStream"
)

worker_requests_successful_total = Counter(
    "worker_requests_successful_total",
    "Total successful inference requests",
    ["model", "method"],
)

worker_requests_failed_total = Counter(
    "worker_requests_failed_total",
    "Total failed inference requests",
    ["model", "method", "error_type"],
)

worker_retries_total = Counter(
    "worker_retries_total",
    "Total retry attempts",
    ["model"],
)

worker_streaming_tokens_total = Counter(
    "worker_streaming_tokens_total",
    "Total tokens yielded across all streams",
    ["model"],
)

# ── Histograms ────────────────────────────────────────────────────────────

worker_inference_duration = Histogram(
    "worker_inference_duration_seconds",
    "Time spent executing inference (prompt to last token)",
    ["model"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0),
)

worker_inference_first_token_duration = Histogram(
    "worker_inference_first_token_duration_seconds",
    "Time from request to first token yielded",
    ["model"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)

worker_health_check_duration = Histogram(
    "worker_health_check_duration_seconds",
    "Time to evaluate health status",
    buckets=(0.0001, 0.0005, 0.001, 0.005, 0.01, 0.05, 0.1),
)

worker_grpc_request_duration = Histogram(
    "worker_grpc_request_duration_seconds",
    "End-to-end gRPC request duration",
    ["model", "method"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0),
)

worker_model_load_duration = Histogram(
    "worker_model_load_duration_seconds",
    "Time to load the model into memory",
    ["model"],
    buckets=(0.1, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0, 120.0),
)

worker_worker_startup_duration = Histogram(
    "worker_worker_startup_duration_seconds",
    "Wall-clock time from process start to gRPC server ready",
    ["model"],
    buckets=(0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0),
)

worker_shutdown_duration = Histogram(
    "worker_shutdown_duration_seconds",
    "Time from SIGTERM to process exit",
    ["model"],
    buckets=(0.1, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0),
)

# ── Gauges ────────────────────────────────────────────────────────────────

worker_inflight_requests = Gauge(
    "worker_inflight_requests",
    "Number of requests currently being processed",
)

worker_memory_rss_bytes = Gauge(
    "worker_memory_rss_bytes",
    "Process RSS (Resident Set Size) in bytes",
)

worker_memory_heap_bytes = Gauge(
    "worker_memory_heap_bytes",
    "Process heap usage in bytes",
)

worker_cpu_usage_percent = Gauge(
    "worker_cpu_usage_percent",
    "Process CPU utilization percentage",
)

worker_health_status = Gauge(
    "worker_health_status",
    "1 if healthy, 0 if unhealthy",
)

# ── Info ──────────────────────────────────────────────────────────────────

worker_info = Info(
    "worker",
    "Static worker metadata",
)


# ============================================================================
# Resource Monitoring Background Thread
# ============================================================================

class ResourceMonitor:
    """Background thread that periodically samples CPU and memory usage."""

    def __init__(self, interval: float = 5.0):
        self.interval = interval
        self._process = psutil.Process(os.getpid())
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True, name="resource-monitor")
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=self.interval + 1)

    def _run(self):
        # Prime the CPU percent calculator (first call always returns 0.0)
        self._process.cpu_percent(interval=None)

        while not self._stop.is_set():
            try:
                mem = self._process.memory_info()
                worker_memory_rss_bytes.set(mem.rss)
                worker_memory_heap_bytes.set(getattr(mem, 'vms', 0))  # VMS as proxy for heap

                cpu = self._process.cpu_percent(interval=None)
                worker_cpu_usage_percent.set(cpu)
            except Exception as e:
                logger.debug("Resource monitor sample failed: %s", e)

            self._stop.wait(self.interval)


def start_metrics_server(port: int = 9090):
    """Start the Prometheus HTTP metrics server (non-blocking)."""
    try:
        start_http_server(port)
        logger.info("Prometheus metrics server started on port %d", port)
    except Exception as e:
        logger.warning("Failed to start metrics server on port %d: %s", port, e)


def init_worker_info(model_id: str, model_type: str, device: str, version: str = "1.0.0"):
    """Set static worker info (called once at startup)."""
    worker_info.info({
        "model_id": model_id,
        "model_type": model_type,
        "device": device,
        "version": version,
    })
