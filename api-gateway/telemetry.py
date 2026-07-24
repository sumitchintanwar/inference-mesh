import os
import sys
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource

def setup_telemetry(service_name: str, jaeger_host: str = None):
    # 1. Detect Host
    if jaeger_host is None:
        jaeger_host = os.getenv("JAEGER_HOST", "localhost")
    
    print(f"📡 [OTel] Setting up trace for '{service_name}' -> {jaeger_host}:4317")

    # 2. Create Resource (This is what names the service in Jaeger UI)
    resource = Resource.create({
        "service.name": service_name,
        "service.instance.id": str(os.getpid()),
    })

    # 3. Initialize Provider with Resource
    provider = TracerProvider(resource=resource)

    # 4. Add OTLP Exporter (Sends to Jaeger)
    otlp_exporter = OTLPSpanExporter(endpoint=f"{jaeger_host}:4317", insecure=True)
    provider.add_span_processor(BatchSpanProcessor(otlp_exporter))

    # 5. Add Console Exporter (DEBUGGING ONLY - DELETE LATER)
    # This prints traces to your terminal so you KNOW they are being generated.
    # provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))

    # 6. Set Global Tracer
    trace.set_tracer_provider(provider)
    
    return trace.get_tracer(service_name)