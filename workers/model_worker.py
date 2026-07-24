import logging
import time
from typing import Dict, Any, Generator
from .config import WorkerConfig
from .health import HealthMonitor
from .inference import InferenceEngine
from .metrics import worker_model_load_duration

logger = logging.getLogger(__name__)

class ModelWorker:
    """
    Manages the lifecycle of the model and exposes capabilities.
    Does NOT handle HTTP/gRPC networking directly.
    """
    def __init__(self, config: WorkerConfig):
        self.config = config
        self.health = HealthMonitor()
        self.engine = InferenceEngine(config.model_id, config.device)

    def initialize(self):
        """
        Load the model and record worker.model.load.duration_seconds.
        This metric measures the wall-clock time from the start of model
        loading (e.g. downloading weights, allocating GPU memory) until
        the model is ready to serve inference requests.
        """
        try:
            logger.info("Initializing ModelWorker...")
            load_start = time.time()

            self.engine.load()

            load_duration = time.time() - load_start
            worker_model_load_duration.labels(model=self.config.model_id).observe(load_duration)

            self.health.set_model_loaded(True)
            self.health.set_health(True)
            logger.info(f"Model loaded successfully in {load_duration:.2f}s")
        except Exception as e:
            logger.error(f"Failed to load model: {e}")
            self.health.set_health(False, str(e))
            raise

    def get_capabilities(self) -> Dict[str, Any]:
        return {
            "model_id": self.config.model_id,
            "model_type": self.config.model_type,
            "streaming_supported": True
        }

    def infer(self, prompt: str, max_tokens: int = 100) -> Generator[str, None, None]:
        if not self.health.is_model_loaded:
            raise RuntimeError("Cannot execute inference: model not loaded")
        
        return self.engine.generate(prompt, max_tokens)
