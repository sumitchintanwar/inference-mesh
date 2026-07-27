#!/bin/bash
set -e

# ==========================================================
# INFERENCEMESH BENCHMARK CAMPAIGN (UNIX/LINUX)
# ==========================================================
# Executes the full local benchmarking campaign for InferenceMesh.
# Generates reproducibility environment data and runs all Go microbenchmarks.

RESULTS_DIR="benchmarks/results"
mkdir -p "$RESULTS_DIR"

ENV_FILE="$RESULTS_DIR/environment.txt"
GO_BENCH_FILE="$RESULTS_DIR/go_benchmarks.txt"

echo -e "\033[1;36m==========================================================\033[0m"
echo -e "\033[1;36m INFERENCEMESH BENCHMARK CAMPAIGN\033[0m"
echo -e "\033[1;36m==========================================================\033[0m"

# ---------------------------------------------------------
# SECTION 9 & 10: BENCHMARK ENVIRONMENT
# ---------------------------------------------------------
echo -e "\033[1;33m[1/3] Capturing Hardware & Software Environment...\033[0m"

echo "Benchmark Date: $(date "+%Y-%m-%d %H:%M:%S")" > "$ENV_FILE"

echo "--- Operating System ---" >> "$ENV_FILE"
uname -a >> "$ENV_FILE"
if [ -f /etc/os-release ]; then
    cat /etc/os-release >> "$ENV_FILE"
fi

echo "--- CPU ---" >> "$ENV_FILE"
if command -v lscpu &> /dev/null; then
    lscpu | grep -E "^(Model name|CPU\(s\)|Thread\(s\) per core|Core\(s\) per socket)" >> "$ENV_FILE"
elif command -v sysctl &> /dev/null; then
    sysctl -n machdep.cpu.brand_string >> "$ENV_FILE"
fi

echo "--- RAM ---" >> "$ENV_FILE"
if command -v free &> /dev/null; then
    free -h >> "$ENV_FILE"
elif command -v sysctl &> /dev/null; then
    sysctl hw.memsize >> "$ENV_FILE"
fi

echo "--- Software Versions ---" >> "$ENV_FILE"
go version >> "$ENV_FILE" 2>&1 || true
docker --version >> "$ENV_FILE" 2>&1 || true
docker compose version >> "$ENV_FILE" 2>&1 || true

echo "--- Git Revision ---" >> "$ENV_FILE"
git rev-parse HEAD >> "$ENV_FILE" 2>&1 || true

echo -e "\033[1;32mEnvironment captured to $ENV_FILE.\033[0m"

# ---------------------------------------------------------
# SECTION 2: GO BENCHMARKS
# ---------------------------------------------------------
echo -e "\033[1;33m[2/3] Executing Go Microbenchmarks...\033[0m"
echo -e "\033[1;30mThis will test Gateway Routing, Middleware Contention, Admission Latency, and gRPC Serialization.\033[0m"

cd gateway
go test -bench . -benchmem ./... > "../$GO_BENCH_FILE"
cd ..

echo -e "\033[1;32mGo Benchmarks captured to $GO_BENCH_FILE.\033[0m"

# ---------------------------------------------------------
# SECTION 3: K6 LOAD TESTS (Instructions)
# ---------------------------------------------------------
echo -e "\033[1;33m[3/3] Load Test Instructions\033[0m"
echo -e "\033[1;30mTo execute the End-to-End Load Tests (Section 3 & 4), please start the Docker containers and run k6:\033[0m"
echo "  docker compose -f docker-compose.prod.yml up -d"
echo "  k6 run loadtest/k6_health.js"
echo "  k6 run loadtest/k6_unary.js"
echo "  k6 run loadtest/k6_streaming.js"

echo -e "\033[1;36m==========================================================\033[0m"
echo -e "\033[1;36m CAMPAIGN COMPLETE!\033[0m"
echo -e "\033[1;36m Results saved to $RESULTS_DIR\033[0m"
echo -e "\033[1;36m==========================================================\033[0m"
