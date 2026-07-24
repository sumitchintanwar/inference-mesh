import sys
import os
import logging
from concurrent import futures
import grpc

from config import get_config, setup_logging
from model_worker import ModelWorker

logger = logging.getLogger(__name__)

def serve():
    config = get_config()
    setup_logging(config.log_level)
    
    logger.info(f"Starting worker server on port {config.port}")
    
    # Initialize the worker logic
    worker = ModelWorker(config)
    worker.initialize()
    
    # Initialize gRPC server
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=config.max_concurrent))
    
    # In a full implementation, you would register the compiled Servicer here:
    # service_pb2_grpc.add_WorkerServiceServicer_to_server(WorkerServicer(worker), server)
    
    server.add_insecure_port(f'[::]:{config.port}')
    server.start()
    logger.info(f"Worker listening on port {config.port}")
    
    try:
        server.wait_for_termination()
    except KeyboardInterrupt:
        logger.info("Shutting down worker server...")
        server.stop(0)

if __name__ == '__main__':
    serve()
