import unittest
from unittest.mock import MagicMock
import threading
import time
from grpc_health.v1 import health_pb2

from grpc_server import HealthMonitor

class TestHealthMonitorShutdown(unittest.TestCase):

    def setUp(self):
        self.mock_worker = MagicMock()
        self.mock_worker.health.get_status.return_value = {"is_healthy": True}
        self.mock_health_servicer = MagicMock()
        self.monitor = HealthMonitor(self.mock_worker, self.mock_health_servicer)

    def test_normal_operation(self):
        """Test that the monitor correctly reports SERVING when healthy."""
        self.monitor.start()
        time.sleep(0.1) # Let the background thread run once
        self.mock_health_servicer.set.assert_called_with("", health_pb2.HealthCheckResponse.SERVING)
        self.monitor.shutdown()

    def test_shutdown_transition(self):
        """Test that shutdown instantly marks NOT_SERVING and stops the loop."""
        self.monitor.start()
        time.sleep(0.1)
        
        self.monitor.shutdown()
        # Ensure it was marked as NOT_SERVING exactly upon shutdown
        self.mock_health_servicer.set.assert_called_with("", health_pb2.HealthCheckResponse.NOT_SERVING)
        
        # Verify the thread actually exits cleanly
        self.monitor.thread.join(timeout=1.0)
        self.assertFalse(self.monitor.thread.is_alive())

    def test_concurrent_health_updates_during_shutdown(self):
        """Test that a race condition (get_status returning healthy during shutdown) doesn't overwrite NOT_SERVING."""
        # We simulate a slow get_status call by overriding it
        slow_event = threading.Event()
        
        def slow_get_status():
            slow_event.set()
            time.sleep(0.5) # Simulate IO/compute delay
            return {"is_healthy": True}
            
        self.mock_worker.health.get_status.side_effect = slow_get_status
        
        self.monitor.start()
        
        # Wait for the thread to enter slow_get_status
        slow_event.wait(timeout=1.0)
        
        # Trigger shutdown while it's sleeping!
        self.monitor.shutdown()
        
        # Wait for thread to exit
        self.monitor.thread.join(timeout=1.0)
        
        # We expect that despite get_status() returning True, 
        # the double-check in _run() prevented it from setting SERVING again.
        # The last call to set() should definitely be NOT_SERVING from the shutdown() method.
        
        # Get all calls to set()
        calls = self.mock_health_servicer.set.call_args_list
        self.assertTrue(len(calls) > 0)
        last_call = calls[-1]
        
        # The last state set MUST be NOT_SERVING
        self.assertEqual(last_call[0][1], health_pb2.HealthCheckResponse.NOT_SERVING)

if __name__ == '__main__':
    unittest.main()
