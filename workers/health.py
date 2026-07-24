import time
from typing import Dict, Any
from .metrics import worker_health_check_duration

class HealthMonitor:
    """
    Tracks worker health status.

    get_status() records worker.health_check.duration_seconds — the time
    to evaluate the health check (which includes reading uptime and the
    model-loaded flag).
    """
    def __init__(self):
        self.start_time = time.time()
        self.is_model_loaded = False
        self.is_healthy = True
        self.last_error = ""

    def set_model_loaded(self, status: bool):
        self.is_model_loaded = status

    def set_health(self, healthy: bool, error: str = ""):
        self.is_healthy = healthy
        self.last_error = error

    def get_status(self) -> Dict[str, Any]:
        """
        Returns current health status and records worker.health_check.duration_seconds.
        """
        check_start = time.time()

        status = {
            "uptime_seconds": time.time() - self.start_time,
            "is_model_loaded": self.is_model_loaded,
            "is_healthy": self.is_healthy,
            "last_error": self.last_error,
        }

        worker_health_check_duration.observe(time.time() - check_start)
        return status
