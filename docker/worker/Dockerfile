FROM python:3.11-slim

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential curl \
    && rm -rf /var/lib/apt/lists/*

# Copy worker specific code
COPY workers/ ./

# Install python dependencies (install PyTorch CPU specifically to save massive GPU bloat)
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir -r requirements.txt grpcio-tools

# Copy proto definitions from the gateway side
COPY gateway/proto /proto

# Generate Python gRPC stubs directly in the working directory
RUN python -m grpc_tools.protoc -I/proto --python_out=. --grpc_python_out=. /proto/inference.proto

# The port is dynamic via environment variable, but 50061 is the standard default
EXPOSE 50061

# Start the python gRPC server
CMD ["python", "grpc_server.py"]
