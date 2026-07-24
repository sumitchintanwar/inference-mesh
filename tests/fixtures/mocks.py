"""
Comprehensive mock implementations for testing.
This module provides standardized mock implementations for all components
used in testing, ensuring consistency and reducing boilerplate in tests.
"""

from unittest.mock import Mock, AsyncMock, patch, MagicMock
from typing import Dict, Any, List, Optional
import grpc
import asyncio
import torch
from datetime import datetime, timedelta
from tests.fixtures.domain_objects import ModelCapability


class MockComponents:
    """Factory class for creating consistent mock components."""
    
    @staticmethod
    def create_mock_inference_provider(capabilities: Dict[str, ModelCapability]) -> Mock:
        """Create a mock inference provider with capabilities."""
        mock = Mock()
        
        # Mock capabilities method
        mock.get_capabilities.return_value = {
            "models": list(capabilities.keys()),
            "features": ["text-generation", "vision-analysis", "audio-transcription"],
            "streaming": True,
            "max_context_length": 2048
        }
        
        # Mock model loading
        mock.load_model.return_value = Mock(spec=[], parameters=Mock(return_value=[]))
        
        # Mock inference execution
        mock.execute_inference = AsyncMock(return_value="Generated response")
        
        # Mock health check
        mock.health_check.return_value = True
        
        # Mock model info
        mock.get_model_info.return_value = {
            "model_id": "smollm2-135m-instruct",
            "mb": 257,
            "uses": 5,
            "quantized": True
        }
        
        # Mock shutdown
        mock.shutdown = Mock()
        
        return mock
    
    @staticmethod
    def create_mock_scheduler() -> Mock:
        """Create a mock scheduler with common behaviors."""
        mock = Mock()
        
        # Common scheduler methods
        mock.register_pool = Mock()
        mock.submit_unary = Mock(return_value="unary_result")
        mock.submit_streaming = AsyncMock(return_value=AsyncIterator([
            {"chunk": "chunk1", "is_final": False},
            {"chunk": "chunk2", "is_final": True}
        ]))
        mock.start = Mock()
        mock.stop = Mock()
        mock.get_stats = Mock(return_value={
            "text_pool": {
                "queue_depth": 5,
                "max_queue_depth": 10,
                "queue_drops": 0,
                "healthy": 2,
                "total": 2,
                "submitted": 10,
                "completed": 8,
                "failed": 1,
                "retried": 1,
                "rejected": 0,
                "circuit_open": 0
            }
        })
        
        return mock
    
    @staticmethod
    def create_mock_worker(service_name: str = "text-worker") -> Mock:
        """Create a mock worker."""
        mock = Mock()
        
        # Worker identification
        mock.get_service_name.return_value = service_name
        
        # Model management
        mock.load_model = Mock(return_value="model_instance")
        mock.unload_model = Mock()
        mock.get_model_ids = Mock(return_value=["smollm2-135m-instruct"])
        
        # Capability reporting
        mock.get_capabilities = Mock(return_value={
            "model_id": "smollm2-135m-instruct",
            "model_name": "HuggingFaceTB/SmolLM2-135M-Instruct",
            "features": ["text-generation"],
            "streaming": True,
            "max_context_length": 2048
        })
        
        # Request processing
        mock.execute_request = Mock(return_value="response")
        mock.execute_streaming_request = AsyncMock(return_value=AsyncIterator([
            {"text": "stream", "is_final": False},
            {"text": "ing", "is_final": True}
        ]))
        
        # Health checking
        mock.health_check = Mock(return_value=True)
        mock.is_shutdown_requested = Mock(return_value=False)
        
        # Lifecycle
        mock.shutdown = Mock()
        mock.request_shutdown = Mock()
        
        return mock
    
    @staticmethod
    def create_mock_cache_backend() -> Mock:
        """Create a mock cache backend."""
        mock = Mock()
        
        # Cache operations
        mock.get = Mock(return_value=None)
        mock.put = Mock(return_value=True)
        mock.evict = Mock(return_value=True)
        mock.evict_under_pressure = Mock(return_value=0)
        mock.evict_all = Mock(return_value=100)
        
        # Statistics
        mock.size = Mock(return_value=0)
        mock.hit_rate = Mock(return_value=0.0)
        mock.ids = Mock(return_value=[])
        
        return mock
    
    @staticmethod
    def create_mock_health_checker() -> Mock:
        """Create a mock health checker."""
        mock = Mock()
        
        # Health check methods
        mock.register = Mock()
        mock.is_healthy = Mock(return_value=True)
        mock.mark_unhealthy = Mock()
        mock.healthy_workers = Mock(return_value=[])
        mock.start = Mock()
        mock.stop = Mock()
        
        return mock
    
    @staticmethod
    def create_mock_metrics_collector() -> Mock:
        """Create a mock metrics collector."n        mock = Mock()
        
        # Metrics operations
        mock.increment = Mock()
        mock.observe = Mock()
        mock.set = Mock()
        mock.labels = Mock(return_value=mock)
        mock.summary = Mock(return_value=mock)
        mock.histogram = Mock(return_value=mock)
        
        return mock
    
    @staticmethod
    def create_mock_observability() -> Mock:
        """Create mock observability components."""
        mock = Mock()
        
        # Logging
        mock.info = Mock()
        mock.debug = Mock()
        mock.warning = Mock()
        mock.error = Mock()
        mock.critical = Mock()
        
        # Metrics
        mock.get_metrics = Mock(return_value={})
        
        # Tracing
        mock.start_trace = Mock(return_value="trace_id")
        mock.end_trace = Mock()
        mock.record_span = Mock()
        
        return mock


class MockAsyncIterator:
    """Helper class for creating async iterators for mocking streaming responses."""
    
    def __init__(self, items: List[Any]):
        self.items = items
    
    def __aiter__(self):
        return self
    
    async def __anext__(self):
        if not self.items:
            raise StopAsyncIteration
        
        return self.items.pop(0)

# Create async iterator for use in mocks
class AsyncIterator:
    """Simple async iterator for mocking."""
    
    def __init__(self, items: List[Any]):
        self.items = items
    
    def __aiter__(self):
        return self
    
    async def __anext__(self):
        if not self.items:
            raise StopAsyncIteration
        
        return self.items.pop(0)

# Alternative using async_generator decorator for more complex scenarios
from typing import AsyncGenerator

async def async_generator(items: List[Any]) -> AsyncGenerator[Any, None]:
    """Create an async generator from a list of items."""
    for item in items:
        yield item