import time
import logging
import os
import threading
import signal
from concurrent import futures
import grpc

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.grpc import GrpcInstrumentorServer

# Native gRPC Health Checking
from grpc_health.v1 import health
from grpc_health.v1 import health_pb2
from grpc_health.v1 import health_pb2_grpc

import inference_pb2
import inference_pb2_grpc
from config import get_config, setup_logging
from model_worker import ModelWorker
from metrics import (
    worker_requests_total,
    worker_requests_successful_total,
    worker_requests_failed_total,
    worker_streaming_tokens_total,
    worker_inference_duration,
    worker_inference_first_token_duration,
    worker_health_check_duration,
    worker_grpc_request_duration,
    worker_model_load_duration,
    worker_worker_startup_duration,
    worker_shutdown_duration,
    worker_inflight_requests,
    worker_health_status,
    ResourceMonitor,
    start_metrics_server,
    init_worker_info,
)

logger = logging.getLogger(__name__)

# OTel Initialization
resource = Resource.create({"service.name": "inferencemesh-worker"})
provider = TracerProvider(resource=resource)
try:
    otlp_exporter = OTLPSpanExporter()
    provider.add_span_processor(BatchSpanProcessor(otlp_exporter))
except Exception as e:
    logger.warning(f"Failed to initialize OTLP exporter (tracing will be disabled): {e}")

trace.set_tracer_provider(provider)
tracer = trace.get_tracer(__name__)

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

class InferenceServicer(inference_pb2_grpc.InferenceServicer):
    def __init__(self, worker: ModelWorker, model_id: str):
        self.worker = worker
        self.model_id = model_id
        self.load_tracker = LoadTracker()

    def _set_load_metadata(self, context):
        active = self.load_tracker.get()
        context.set_trailing_metadata((('x-active-requests', str(active)),))

    def Generate(self, request, context):
        self.load_tracker.inc()
        worker_inflight_requests.inc()
        grpc_start = time.time()

        model = request.model or self.model_id
        worker_requests_total.labels(model=model, method="Generate").inc()

        try:
            logger.info(f"Received Generate request for model: {model}")
            start_time = time.time()
            
            with tracer.start_as_current_span("inference execution"):
                tokens = list(self.worker.infer(request.prompt, request.max_tokens))
                text = "".join(tokens)
            
            inference_dur = time.time() - start_time
            worker_inference_duration.labels(model=model).observe(inference_dur)

            with tracer.start_as_current_span("response generation"):
                self._set_load_metadata(context)
                worker_requests_successful_total.labels(model=model, method="Generate").inc()
                return inference_pb2.Response(text=text, latency=inference_dur)
        except Exception as e:
            logger.error(f"Inference failed: {e}")
            worker_requests_failed_total.labels(model=model, method="Generate", error_type=type(e).__name__).inc()
            context.set_code(grpc.StatusCode.INTERNAL)
            context.set_details(str(e))
            self._set_load_metadata(context)
            return inference_pb2.Response()
        finally:
            self.load_tracker.dec()
            worker_inflight_requests.dec()
            worker_grpc_request_duration.labels(model=model, method="Generate").observe(time.time() - grpc_start)

    def GenerateStream(self, request, context):
        self.load_tracker.inc()
        worker_inflight_requests.inc()
        grpc_start = time.time()

        model = request.model or self.model_id
        worker_requests_total.labels(model=model, method="GenerateStream").inc()

        try:
            logger.info(f"Received GenerateStream request for model: {model}")
            stream_start = time.time()
            first_token_recorded = False

            with tracer.start_as_current_span("inference execution stream"):
                for token_str in self.worker.infer(request.prompt, request.max_tokens):
                    if not context.is_active():
                        logger.info("Client disconnected, stopping generation.")
                        break

                    # Record first token latency
                    if not first_token_recorded:
                        first_token_recorded = True
                        first_token_dur = time.time() - stream_start
                        worker_inference_first_token_duration.labels(model=model).observe(first_token_dur)

                    worker_streaming_tokens_total.labels(model=model).inc()
                    yield inference_pb2.Token(token=token_str)

            self._set_load_metadata(context)
            worker_requests_successful_total.labels(model=model, method="GenerateStream").inc()
        except Exception as e:
            logger.error(f"Streaming inference failed: {e}")
            worker_requests_failed_total.labels(model=model, method="GenerateStream", error_type=type(e).__name__).inc()
            context.set_code(grpc.StatusCode.INTERNAL)
            context.set_details(str(e))
            self._set_load_metadata(context)
        finally:
            self.load_tracker.dec()
            worker_inflight_requests.dec()
            worker_grpc_request_duration.labels(model=model, method="GenerateStream").observe(time.time() - grpc_start)

    def HealthCheck(self, request, context):
        health_start = time.time()

        status = self.worker.health.get_status()
        is_healthy = status["is_healthy"]
        msg = "Healthy" if is_healthy else status["last_error"]
        active = self.load_tracker.get()

        worker_health_status.set(1 if is_healthy else 0)
        worker_health_check_duration.observe(time.time() - health_start)
        
        return inference_pb2.HealthResponse(
            healthy=is_healthy, 
            status=msg,
            active_requests=active,
            pending_queue=0 
        )

class HealthMonitor:
    def __init__(self, worker, health_servicer):
        self.worker = worker
        self.health_servicer = health_servicer
        self.shutdown_event = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()

    def shutdown(self):
        # 1. Immediately signal the background loop to exit
        self.shutdown_event.set()
        # 2. Instantly mark the gRPC service as NOT_SERVING
        self.health_servicer.set("", health_pb2.HealthCheckResponse.NOT_SERVING)

    def _run(self):
        while not self.shutdown_event.is_set():
            status = self.worker.health.get_status()
            
            # 3. Double-check event to prevent race condition if shutdown occurred
            # during the worker.health.get_status() call
            if self.shutdown_event.is_set():
                break

            if status.get("is_healthy", False):
                self.health_servicer.set("", health_pb2.HealthCheckResponse.SERVING)
            else:
                self.health_servicer.set("", health_pb2.HealthCheckResponse.NOT_SERVING)
                
            # 4. Wait blocks for up to 5 seconds. If it returns True, 
            # shutdown_event was set and we instantly break the loop.
            if self.shutdown_event.wait(timeout=5.0):
                break

def serve():
    process_start = time.time()
    config = get_config()
    setup_logging(config.log_level)
    
    # Start Prometheus metrics server
    metrics_port = int(os.getenv("METRICS_PORT", "9090"))
    start_metrics_server(metrics_port)

    worker = ModelWorker(config)
    worker.initialize()

    # Record model load duration (ModelWorker.initialize() calls engine.load() internally)
    # The duration is recorded inside ModelWorker.initialize() now

    # Record static worker info
    init_worker_info(
        model_id=config.model_id,
        model_type=config.model_type,
        device=config.device,
    )
    
    grpc_server_instrumentor = GrpcInstrumentorServer()
    grpc_server_instrumentor.instrument()
    
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=config.max_concurrent))
    inference_pb2_grpc.add_InferenceServicer_to_server(InferenceServicer(worker, config.model_id), server)
    
    health_servicer = health.HealthServicer(
        experimental_non_blocking=True,
        experimental_thread_pool=futures.ThreadPoolExecutor(max_workers=2)
    )
    health_pb2_grpc.add_HealthServicer_to_server(health_servicer, server)
    
    monitor = HealthMonitor(worker, health_servicer)
    monitor.start()

    # Start resource monitoring
    resource_monitor = ResourceMonitor(interval=5.0)
    resource_monitor.start()

    server.add_insecure_port(f'[::]:{config.port}')
    server.start()

    # Record worker startup duration
    startup_dur = time.time() - process_start
    worker_worker_startup_duration.labels(model=config.model_id).observe(startup_dur)
    logger.info(f"gRPC worker listening on port {config.port} (startup took {startup_dur:.2f}s)")
    
    # ---------------------------------------------------------
    # Graceful Shutdown Signal Handling
    # ---------------------------------------------------------
    def signal_handler(signum, frame):
        logger.info(f"Received signal {signum}. Initiating graceful shutdown...")
        shutdown_start = time.time()
        # Safely shut down the monitor and mark as NOT_SERVING instantly
        monitor.shutdown()

        logger.info("Draining in-flight requests (timeout 60s)...")
        server.stop(grace=60)

        shutdown_dur = time.time() - shutdown_start
        worker_shutdown_duration.labels(model=config.model_id).observe(shutdown_dur)
        resource_monitor.stop()
        logger.info(f"Graceful shutdown complete. Exiting. (shutdown took {shutdown_dur:.2f}s)")

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    # Block main thread until the monitor's shutdown_event is set via signal
    monitor.shutdown_event.wait()
    
    # If we get here without going through signal_handler (e.g. monitor thread error),
    # perform a minimal shutdown
    shutdown_start = time.time()
    monitor.shutdown()
    logger.info("Draining in-flight requests (timeout 60s)...")
    server.stop(grace=60)
    shutdown_dur = time.time() - shutdown_start
    worker_shutdown_duration.labels(model=config.model_id).observe(shutdown_dur)
    resource_monitor.stop()
    logger.info("Graceful shutdown complete. Exiting.")

if __name__ == '__main__':
    serve()
