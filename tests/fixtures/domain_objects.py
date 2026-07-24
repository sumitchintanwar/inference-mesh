"""
Domain objects used across tests.
This module defines common data structures used in testing to ensure
consistency across different test suites and components.
"""

from dataclasses import dataclass
from typing import Dict, Any, List, Optional
from datetime import datetime


@dataclass
class ModelCapability:
    """Model capability data structure for testing."""
    model_id: str
    model_name: str
    features: List[str]
    streaming: bool
    max_context_length: int
    requires_token: bool = False
    quantization: str = "float32"

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for easy comparison."""
        return {
            "model_id": self.model_id,
            "model_name": self.model_name,
            "features": self.features,
            "streaming": self.streaming,
            "max_context_length": self.max_context_length,
            "requires_token": self.requires_token,
            "quantization": self.quantization
        }


@dataclass
class TextGenerationRequest:
    """Text generation request for testing."""
    model_id: str
    messages: List[Dict[str, str]]
    params: Dict[str, Any]
    temperature: float = 0.7
    max_tokens: int = 256
    do_sample: bool = True
    stream: bool = True
    timestamp: datetime = datetime.now()

    def to_request_dict(self) -> Dict[str, Any]:
        """Convert to request dictionary."""
        return {
            "model_id": self.model_id,
            "messages": self.messages,
            "params": self.params,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "do_sample": self.do_sample,
            "stream": self.stream
        }


@dataclass
class TextGenerationResponse:
    """Text generation response for testing."""
    text: str
    model_id: str
    duration: float
    timestamp: datetime = datetime.now()
    is_final: bool = True
    stream_id: Optional[str] = None
    finish_reason: Optional[str] = None

    def to_response_dict(self) -> Dict[str, Any]:
        """Convert to response dictionary."""
        return {
            "text": self.text,
            "model_id": self.model_id,
            "duration": self.duration,
            "timestamp": self.timestamp.isoformat(),
            "is_final": self.is_final,
            "stream_id": self.stream_id,
            "finish_reason": self.finish_reason
        }


@dataclass
class WorkerHealthStatus:
    """Worker health status for testing."""
    worker_id: str
    is_healthy: bool
    consecutive_failures: int = 0
    consecutive_successes: int = 0
    last_check: datetime = datetime.now()
    load: int = 0

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "worker_id": self.worker_id,
            "is_healthy": self.is_healthy,
            "consecutive_failures": self.consecutive_failures,
            "consecutive_successes": self.consecutive_successes,
            "last_check": self.last_check.isoformat(),
            "load": self.load
        }


@dataclass
class QueueStatistics:
    """Queue statistics for testing."""
    queue_depth: int
    max_queue_depth: int
    queue_drops: int
    healthy: int
    total: int
    submitted: int
    completed: int
    failed: int
    retried: int
    rejected: int
    circuit_open: int

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "queue_depth": self.queue_depth,
            "max_queue_depth": self.max_queue_depth,
            "queue_drops": self.queue_drops,
            "healthy": self.healthy,
            "total": self.total,
            "submitted": self.submitted,
            "completed": self.completed,
            "failed": self.failed,
            "retried": self.retried,
            "rejected": self.rejected,
            "circuit_open": self.circuit_open
        }


@dataclass
class CacheEntry:
    """Cache entry for testing."""
    model_id: str
    model: Any
    tokenizer: Any = None
    processor: Any = None
    size_bytes: int = 0
    loaded_at: datetime = datetime.now()
    last_used: datetime = datetime.now()
    use_count: int = 0
    quantized: bool = False
    dtype: str = "float32"
    load_duration: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "model_id": self.model_id,
            "size_bytes": self.size_bytes,
            "loaded_at": self.loaded_at.isoformat(),
            "last_used": self.last_used.isoformat(),
            "use_count": self.use_count,
            "quantized": self.quantized,
            "dtype": self.dtype,
            "load_duration": self.load_duration
        }


@dataclass
class RequestTicket:
    """Request ticket for testing."""
    ticket_id: str
    modality: str
    fn: Any
    timeout: float
    created_at: datetime = datetime.now()
    deadline: datetime = None
    _event: Any = None
    _result: Any = None
    _error: Any = None

    def __post_init__(self):
        """Set deadline if not provided."""
        if self.deadline is None:
            self.deadline = self.created_at + timedelta(seconds=self.timeout)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "ticket_id": self.ticket_id,
            "modality": self.modality,
            "timeout": self.timeout,
            "created_at": self.created_at.isoformat(),
            "deadline": self.deadline.isoformat(),
            "has_event": self._event is not None,
            "has_result": self._result is not None,
            "has_error": self._error is not None
        }


@dataclass
class SystemMetrics:
    """System metrics for testing."""
    cpu_usage: float
    memory_usage: Dict[str, Any]
    disk_usage: Dict[str, Any]
    network_io: Dict[str, Any]
    timestamp: datetime = datetime.now()

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return {
            "cpu_usage": self.cpu_usage,
            "memory_usage": self.memory_usage,
            "disk_usage": self.disk_usage,
            "network_io": self.network_io,
            "timestamp": self.timestamp.isoformat()
        }


# Common test data
class TestData:
    """Common test data for all tests."""
    
    # Model configurations
    TEXT_MODELS = {
        "smollm2-135m-instruct": ModelCapability(
            model_id="smollm2-135m-instruct",
            model_name="HuggingFaceTB/SmolLM2-135M-Instruct",
            features=["text-generation"],
            streaming=True,
            max_context_length=2048,
            requires_token=False,
            quantization="int8"
        ),
        "gemma-270m": ModelCapability(
            model_id="gemma-270m",
            model_name="google/gemma-3-270m-it",
            features=["text-generation"],
            streaming=True,
            max_context_length=8192,
            requires_token=True,
            quantization="fp16"
        )
    }
    
    # Vision models
    VISION_MODELS = {
        "smolvlm-256m": ModelCapability(
            model_id="smolvlm-256m",
            model_name="HuggingFaceTB/SmolVLM-256M-Instruct",
            features=["vision"],
            streaming=False,
            max_context_length=4096,
            requires_token=False
        )
    }
    
    # Audio models
    AUDIO_MODELS = {
        "whisper-tiny": ModelCapability(
            model_id="whisper-tiny",
            model_name="openai/whisper-tiny",
            features=["audio-transcription"],
            streaming=False,
            max_context_length=0,
            requires_token=False
        )
    }
    
    # Standard requests
    STANDARD_TEXT_REQUEST = TextGenerationRequest(
        model_id="smollm2-135m-instruct",
        messages=[
            {"role": "user", "content": "Hello, world!"}
        ],
        params={"max_tokens": 100, "temperature": 0.7}
    )
    
    # Test scenarios
    SCENARIOS = {
        "normal": {
            "user_count": 10,
            "request_rate": 5,
            "duration": 60
        },
        "peak": {
            "user_count": 100,
            "request_rate": 50,
            "duration": 30
        },
        "stress": {
            "user_count": 500,
            "request_rate": 100,
            "duration": 60
        }
    }