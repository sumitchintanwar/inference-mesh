# Scalable E2E LLM Inference Platform

## Overview

This document provides comprehensive guidance for working with the Scalable E2E LLM Inference Platform, a modern, modular inference infrastructure designed for high-performance, scalable deployment of language models.

## Architecture Overview

The platform follows a clean, modular architecture with clear separation of concerns:

```
/interfaces/              # Abstract contracts for all components
├── inference.py          # InferenceProvider
├── scheduler.py          # SchedulerInterface
├── worker.py              # Worker
├── queue.py               # QueueBackend
└── health.py              # HealthCheckerInterface

/core/                   # Core business logic
├── inference/            # Text/vision/audio inference services
├── scheduling/           # Worker pool management
├── queue/                # Request queuing and backpressure
├── caching/              # Model caching strategies
└── lifecycle/            # Service lifecycle management

services/                 # Modality-specific implementations
├── text/                 # Text inference service
├── vision/               # Vision inference service
└── audio/                # Audio inference service

infrastructure/          # Infrastructure concerns
├── monitoring/            # Metrics and observability
├── networking/            # gRPC and network communication
└── storage/              # Configuration and persistence
```

## Key Design Principles

### 1. Interface-Based Architecture
All components interact through well-defined interfaces, enabling loose coupling, testability, and independent evolution.

### 2. Single Responsibility
Each module has one clear purpose, making the system easier to understand, maintain, and extend.

### 3. Dependency Injection
Dependencies are injected rather than hardcoded, facilitating testing and flexibility.

### 4. Clean Separation of Concerns
Business logic, infrastructure concerns, and system configuration are cleanly separated.

## Quick Start

### Prerequisites
- Python 3.9+
- Docker
- gRPC and related dependencies

### Running the Platform

#### 1. Start the Orchestrator
```bash
# Navigate to the orchestrator directory

cd orchestrator

# Set required environment variables
export GRPC_PORT=50051
export METRICS_PORT=8002
export WORKER_CONFIG=/path/to/workers.yaml
export JAEGER_HOST=jaeger

# Run the orchestrator
python main.py
```

#### 2. Start Worker Services
```bash
# Example: Start a text worker

export GRPC_PORT=50061
export METRICS_PORT=8003
export MODEL_CONFIG=/path/to/models/text.yaml
export QUANTIZATION=int8
export MAX_CONCURRENT=4

python -m services.text.server

# Start vision worker

export GRPC_PORT=50063
export METRICS_PORT=8005
export MODEL_CONFIG=/path/to/models/vision.yaml

python -m services.vision.server

# Start audio worker

export GRPC_PORT=50064
export METRICS_PORT=8006
export MODEL_CONFIG=/path/to/models/audio.yaml

python -m services.audio.server
```

#### 3. Start API Gateway
```bash
# Navigate to the API gateway directory
cd api-gateway

# Set environment variables
export ORCHESTRATOR_HOST=orchestrator
export ORCHESTRATOR_PORT=50051
export SUPABASE_URL=<your-supabase-url>
export SUPABASE_KEY=<your-supabase-key>
export JAEGER_HOST=jaeger

# Run the gateway
python main.py
```

### 4. Docker Deployment
```bash
# Use docker-compose for production deployment
docker-compose -f docker-compose.prod.yml up -d
```

## Component Overview

### Services Module

#### Services/Core
- **Text Service**: Provides text generation using LLMs
- **Vision Service**: Handles vision tasks using VLMs
- **Audio Service**: Manages audio transcription tasks
- **Service Base**: Common functionality shared across all services

#### Services/Text
```python
class TextService(Worker):
    def __init__(self, config, inference_provider, cache_backend):
        super().__init__(config)
        self._inference_provider = inference_provider
        self._cache_backend = cache_backend
        
    def get_service_name(self):
        return "text-worker"
        
    def load_model(self, model_id):
        # Load and cache text model
        
    def execute_inference(self, request):
        # Execute text generation inference
```

### Core/Infrastructure

#### Infrastructure/Monitoring
- **Metrics Collection**: Performance and health metrics
- **Logging**: Structured logging for observability
- **Alerting**: Health monitoring and alerting

#### Infrastructure/Networking
- **gRPC Client**: Efficient inter-service communication
- **Connection Pooling**: Resource management
- **Circuit Breaking**: Fault tolerance and resilience

### Core/Resources Management

#### Utils/ResourceManagement
- **Memory Management**: Memory tracking and pressure handling
- **CPU Optimization**: Thread and resource optimization
- **Model Loading**: Efficient model loading strategies

## Configuration

### Worker Configuration
Each worker service uses a YAML configuration file:

```yaml
models:
  smollm2-135m-instruct:
    huggingface_id: "HuggingFaceTB/SmolLM2-135M-Instruct"
    requires_token: false
    features: ["text-generation"]
    max_context_length: 2048
  
  gemma-270m:
    huggingface_id: "google/gemma-3-270m-it"
    requires_token: true  # Requires HF access token
    features: ["text-generation"]
    max_context_length: 8192
```

### Scheduler Configuration
```yaml
pools:
  text:
    max_queue_depth: 20
    max_attempts: 3
    circuit_breaker:
      failure_threshold: 5
      open_timeout: 10
    workers:
      - id: text-worker-1
        host: text-worker-1
        port: 50061
      - id: text-worker-2
        host: text-worker-2
        port: 50062
  
  vision:
    max_queue_depth: 10
    max_attempts: 2
    workers:
      - id: vision-worker-1
        host: vision-worker-1
        port: 50063
        
  audio:
    max_queue_depth: 10
    max_attempts: 2
    workers:
      - id: audio-worker-1
        host: audio-worker-1
        port: 50064
```

## API Reference

### Text Service API

#### Generate Text
```python
# Request structure
request = {
    "model_id": "smollm2-135m-instruct",
    "messages": [
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "Explain quantum computing in simple terms."}
    ],
    "params": {
        "max_tokens": 500,
        "temperature": 0.7,
        "do_sample": True
    }
}

# Response structure
response = await text_service.generate(request)
print(response.text)
```

### Worker Management

#### Get Capabilities
```python
# Get worker capabilities
capabilities = worker.get_capabilities()
print(f"Supported models: {capabilities.models}")
print(f"Features: {capabilities.features}")
```

#### Load/Unload Models
```python
# Load a specific model
worker.load_model("smollm2-135m-instruct")

# Unload a model
worker.unload_model("smollm2-135m-instruct")
```

## Performance Optimization

### Caching Strategies
The platform implements multiple caching strategies to improve performance:

1. **Model Caching**: LRU cache for loaded models
2. **Memory Management**: Pressure-based eviction
3. **Resource Pooling**: Reusable connections and threads
4. **Quantization Support**: Int8 and FP16 quantization for inference

### Resource Management
```python
# Memory usage monitoring
memory_usage = get_memory_usage()
print(f"Peak RSS: {memory_usage.peak_rss_mb} MB")
print(f"Model memory: {memory_usage.model_memory_mb} MB")

# CPU optimization
optimized_cpu_threads, numa_nodes = setup_cpu_optimization()
```

### Concurrency Control
```python
# Adaptive thread pool
pool = AdaptiveThreadPool(
    min_workers=1,
    max_workers=4,
    target_utilization=0.8
)

# Priority queue support
from shared.resource_manager import Priority

request = InferenceRequest(
    priority=Priority.HIGH,
    model_id="smollm2-135m-instruct"
)
```

## Monitoring and Observability

### Metrics
The platform provides comprehensive metrics for monitoring:

#### Worker Metrics
- **Request Throughput**: Requests per second
- **Latency**: P50, P95, P99 latency percentiles
- **Memory Usage**: RSS and VMS metrics
- **Error Rates**: Success/failure counts

#### Scheduler Metrics
- **Queue Depth**: Current queue sizes
- **Worker Health**: Healthy/unhealthy worker counts
- **Circuit Breaker State**: Open/closed circuit state
- **Retry Counts**: Retry attempts per request

### Health Checking
```python
# Check worker health
is_healthy = worker.health_check()
if not is_healthy:
    print("Worker is unhealthy - requires investigation")

# Get scheduler statistics
stats = scheduler.get_stats()
print(f"Text queue depth: {stats['text']['queue_depth']}")
print(f"Vision healthy workers: {stats['vision']['healthy']}")
```

## Deployment and Scaling

### Horizontal Scaling
1. Add worker replicas using Docker
2. Update scheduler configuration
3. Workers automatically join the pool

### Memory Scaling
1. Configure worker memory limits via environment variables
2. Enable pressure-based cache eviction
3. Monitor memory usage and auto-scale as needed

### CPU Scaling
1. Configure worker CPU limits using Docker deploy limits
2. Adjust thread pool sizes via environment variables
3. Use NUMA-aware CPU binding for optimal performance

## Troubleshooting

### Common Issues and Solutions

#### Issue: Worker not starting
```bash
# Check logs
python -m services.text.server --log-level DEBUG

# Verify configuration
export MODEL_CONFIG=/path/to/models.yaml
export GRPC_PORT=50061
```

#### Issue: High Memory Usage
```bash
# Check memory usage
docker stats <container-id>

# Enable memory pressure logging
export WORKER_MEMORY_LIMIT=2684354560  # 2.5GB
```

#### Issue: Queue Full
```bash
# Check scheduler queue depths
docker logs orchestrator | grep "QUEUE_FULL"

# Increase queue depths in workers.yaml
max_queue_depth: 50
```

### Debugging Scripts
```bash
# Use provided debugging scripts in scripts/debug directory

# Health check script
python scripts/debug/health_check.py

# Performance benchmark
python scripts/benchmark_resources.py --mode compare
```

## Contributing

### Development Guidelines
1. Follow the existing coding standards
2. Write comprehensive tests for new functionality
3. Maintain clear, descriptive commit messages
4. Keep changes focused on single concerns

### Testing
```bash
# Run unit tests
pytest tests/unit/

# Run integration tests
pytest tests/integration/

# Run performance benchmarks
python scripts/benchmark_resources.py
```

## Support

For issues and questions:
1. Check the project documentation
2. Review GitHub issues for known problems
3. Submit new issues with comprehensive details
4. Review contributing guidelines

## License

This project is licensed under the MIT License.

---

## Architecture Decision Log

- Initial architectural design and refactoring
- Established clean interfaces for all core components
- Created modular package structure with clear separation of concerns
- Removed legacy monolithic architecture

### Key Improvements
1. **Maintainability**: Clear module boundaries and single responsibilities
2. **Testability**: Interface-based design and dependency injection
3. **Scalability**: Modular design allows independent scaling
4. **Reliability**: Proper error handling and recovery mechanisms
5. **Performance**: Optimized resource utilization and caching strategies
