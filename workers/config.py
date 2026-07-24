import os
import logging
from dataclasses import dataclass
from typing import Optional

@dataclass
class WorkerConfig:
    port: int = int(os.getenv("WORKER_PORT", "50061"))
    model_id: str = os.getenv("MODEL_ID", "default-model")
    model_type: str = os.getenv("MODEL_TYPE", "text")  # text, vision, audio
    device: str = os.getenv("DEVICE", "cpu")
    max_concurrent: int = int(os.getenv("MAX_CONCURRENT", "1"))
    log_level: str = os.getenv("LOG_LEVEL", "INFO")

def get_config() -> WorkerConfig:
    return WorkerConfig()

def setup_logging(level_name: str):
    level = getattr(logging, level_name.upper(), logging.INFO)
    logging.basicConfig(
        level=level,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )
