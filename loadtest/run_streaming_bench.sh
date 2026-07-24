#!/usr/bin/env bash
# ============================================================================
# Streaming Inference Benchmark Suite — Master Runner
# ============================================================================
#
# Runs all streaming benchmarks and produces a combined report.
#
# Usage:
#     ./run_streaming_bench.sh [OPTIONS]
#
# Options:
#     --url URL               Gateway URL (default: http://localhost:8080)
#     --worker-addr ADDR     Worker gRPC address (default: localhost:50061)
#     --key KEY               API key (default: secret-key-1)
#     --model MODEL           Model name (default: smollm2-135m)
#     --vus VUS               VU levels for k6 tests (default: 1,5,10,25,50,100)
#     --max-vus MAX           Max VUs for capacity test (default: 200)
#     --skip-grpc             Skip gRPC microbenchmark
#     --skip-overhead         Skip SSE overhead measurement
#     --skip-capacity         Skip concurrent capacity test
#     --results-dir DIR       Results directory (default: results/)
#
# ============================================================================

set -euo pipefail

# ─── Defaults ────────────────────────────────────────────────────────────────

GATEWAY_URL="${GATEWAY_URL:-http://localhost:8080}"
WORKER_ADDR="${WORKER_ADDR:-localhost:50061}"
API_KEY="${API_KEY:-secret-key-1}"
MODEL="${MODEL:-smollm2-135m}"
VU_LEVELS="${VU_LEVELS:-1,5,10,25,50,100}"
MAX_VUS="${MAX_VUS:-200}"
STAGE_DURATION="${STAGE_DURATION:-30s}"
ITERATIONS=200
TOKENS=10
SKIP_GRPC=false
SKIP_OVERHEAD=false
SKIP_CAPACITY=false
RESULTS_DIR="results"
K6_BINARY=""

# ─── Parse Args ──────────────────────────────────────────────────────────────

while [[ $# -gt 0 ]]; do
  case $1 in
    --url)             GATEWAY_URL="$2"; shift 2 ;;
    --worker-addr)     WORKER_ADDR="$2"; shift 2 ;;
    --key)             API_KEY="$2"; shift 2 ;;
    --model)           MODEL="$2"; shift 2 ;;
    --vus)             VU_LEVELS="$2"; shift 2 ;;
    --max-vus)         MAX_VUS="$2"; shift 2 ;;
    --stage-duration)  STAGE_DURATION="$2"; shift 2 ;;
    --iterations)      ITERATIONS="$2"; shift 2 ;;
    --tokens)          TOKENS="$2"; shift 2 ;;
    --skip-grpc)       SKIP_GRPC=true; shift ;;
    --skip-overhead)   SKIP_OVERHEAD=true; shift ;;
    --skip-capacity)   SKIP_CAPACITY=true; shift ;;
    --results-dir)     RESULTS_DIR="$2"; shift 2 ;;
    -h|--help)
      head -25 "$0" | tail -20
      exit 0
      ;;
    *) echo "Unknown: $1"; exit 1 ;;
  esac
done

# ─── Find k6 ─────────────────────────────────────────────────────────────────

find_k6() {
  if command -v k6 &>/dev/null; then
    K6_BINARY="k6"
  elif [ -x /tmp/k6 ]; then
    K6_BINARY="/tmp/k6"
  else
    echo "ERROR: k6 not found"
    exit 1
  fi
  echo "  k6: $K6_BINARY ($($K6_BINARY version 2>&1 | head -1))"
}

# ─── Health Check ────────────────────────────────────────────────────────────

check_services() {
  echo "  Checking services..."
  local gw_status
  gw_status=$(curl -s -o /dev/null -w "%{http_code}" "${GATEWAY_URL}/health" --max-time 5 2>/dev/null || echo "000")
  echo "    Gateway: HTTP $gw_status"

  # Check worker via grpc_health_probe if available, otherwise skip
  echo "    Worker:  ${WORKER_ADDR} (assumed running)"
}

# ─── Run k6 Benchmark ────────────────────────────────────────────────────────

run_k6() {
  local script=$1
  local extra_env=$2
  local label=$3

  echo ""
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
  echo "  $label"
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

  # Start resource monitor
  local mon_pid=""
  python3 "$(dirname "$0")/stream_monitor.py" \
    --auto --gateway-port 8080 --worker-port 50061 \
    --output "${RESULTS_DIR}/${label// /_}_resources.csv" \
    --interval 2 \
    &>"${RESULTS_DIR}/${label// /_}_monitor.log" &
  mon_pid=$!

  # Run k6
  eval "$K6_BINARY run \
    --env BASE_URL=$GATEWAY_URL \
    --env API_KEY=$API_KEY \
    --env MODEL=$MODEL \
    --env TEST_NAME=\"${label// /_}\" \
    $extra_env \
    --out json=${RESULTS_DIR}/${label// /_}_raw.json \
    --no-color \
    $(dirname "$0")/${script}" 2>&1 | tee "${RESULTS_DIR}/${label// /_}_console.txt"

  # Stop monitor
  kill $mon_pid 2>/dev/null || true
  wait $mon_pid 2>/dev/null || true
}

# ─── Main ────────────────────────────────────────────────────────────────────

main() {
  echo ""
  echo "╔══════════════════════════════════════════════════════════════════╗"
  echo "║         Streaming Inference Benchmark Suite                    ║"
  echo "╚══════════════════════════════════════════════════════════════════╝"
  echo ""
  echo "  Gateway:     $GATEWAY_URL"
  echo "  Worker:      $WORKER_ADDR"
  echo "  Model:       $MODEL"
  echo "  VUs:         $VU_LEVELS"
  echo "  Max VUs:     $MAX_VUS"
  echo "  Iterations:  $ITERATIONS"
  echo "  Tokens:      $TOKENS"
  echo ""

  mkdir -p "$RESULTS_DIR"
  find_k6
  check_services

  local all_start
  all_start=$(date +%s)

  # ─── 1. Detailed Streaming Metrics (k6) ────────────────────────────

  IFS=',' read -ra VU_ARRAY <<< "$VU_LEVELS"
  for vu in "${VU_ARRAY[@]}"; do
    run_k6 "bench_streaming_detailed.js" \
      "--env VUS=$vu --env RAMP_UP=10 --env STABLE=40 --env RAMP_DOWN=10" \
      "streaming_vus${vu}"
    sleep 5
  done

  # ─── 2. gRPC Streaming Overhead (Python microbenchmark) ─────────────

  if [ "$SKIP_GRPC" = false ]; then
    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  gRPC Streaming Overhead Microbenchmark"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

    python3 "$(dirname "$0")/bench_grpc_stream.py" \
      --worker-addr "$WORKER_ADDR" \
      --concurrency "$VU_LEVELS" \
      --iterations "$ITERATIONS" \
      --tokens "$TOKENS" \
      --output "${RESULTS_DIR}/grpc_stream_bench"
  fi

  # ─── 3. SSE vs gRPC Overhead ───────────────────────────────────────

  if [ "$SKIP_OVERHEAD" = false ]; then
    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  SSE vs gRPC Overhead Measurement"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

    python3 "$(dirname "$0")/measure_overhead.py" \
      --gateway-url "$GATEWAY_URL" \
      --worker-addr "$WORKER_ADDR" \
      --api-key "$API_KEY" \
      --concurrency "$VU_LEVELS" \
      --iterations "$ITERATIONS" \
      --tokens "$TOKENS" \
      --output "${RESULTS_DIR}/overhead_comparison"
  fi

  # ─── 4. Concurrent Capacity Test ───────────────────────────────────

  if [ "$SKIP_CAPACITY" = false ]; then
    run_k6 "bench_concurrent_streams.js" \
      "--env MAX_VUS=$MAX_VUS --env STAGE_DURATION=$STAGE_DURATION" \
      "concurrent_capacity"
  fi

  # ─── 5. Generate Combined Report ───────────────────────────────────

  echo ""
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
  echo "  Generating Combined Streaming Report"
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

  python3 -c "
import json, csv, glob, os

results_dir = '$RESULTS_DIR'
combined = {'tests': {}, 'overhead': {}, 'capacity': {}}

# Collect k6 streaming results
for f in sorted(glob.glob(os.path.join(results_dir, 'streaming_vus*_raw.json'))):
    try:
        data = json.load(open(f))
        vus = data.get('config', {}).get('vus', '?')
        combined['tests'][f'streaming_vus{vus}'] = data.get('results', {})
    except: pass

# Collect gRPC microbenchmark
grpc_file = os.path.join(results_dir, 'grpc_stream_bench.json')
if os.path.exists(grpc_file):
    combined['grpc_microbench'] = json.load(open(grpc_file))

# Collect overhead
overhead_file = os.path.join(results_dir, 'overhead_comparison.json')
if os.path.exists(overhead_file):
    combined['overhead'] = json.load(open(overhead_file))

# Collect capacity
cap_files = sorted(glob.glob(os.path.join(results_dir, 'concurrent_capacity*_raw.json')))
if cap_files:
    try:
        data = json.load(open(cap_files[-1]))
        combined['capacity'] = data.get('results', {})
    except: pass

# Save
out = os.path.join(results_dir, 'streaming_combined.json')
with open(out, 'w') as f:
    json.dump(combined, f, indent=2)
print(f'  Combined JSON: {out}')

# Print summary
print()
print('=' * 100)
print('  STREAMING BENCHMARK SUMMARY')
print('=' * 100)
for name, res in sorted(combined.get('tests', {}).items()):
    vus = name.replace('streaming_vus', '')
    ttft = res.get('first_token_latency', {})
    tps = res.get('tokens_per_sec', {})
    dur = res.get('stream_duration', {})
    print(f'  VUs={vus:>4} │ TTFT: avg={ttft.get(\"avg_ms\",0):.1f}ms p95={ttft.get(\"p95_ms\",0):.1f}ms │ '
          f'Tok/s: avg={tps.get(\"avg\",0):.1f} max={tps.get(\"max\",0):.1f} │ '
          f'Dur: avg={dur.get(\"avg_ms\",0):.0f}ms p95={dur.get(\"p95_ms\",0):.0f}ms')
print('=' * 100)
" 2>&1

  local all_end
  all_end=$(date +%s)
  local total_elapsed=$((all_end - all_start))

  echo ""
  echo "╔══════════════════════════════════════════════════════════════════╗"
  echo "║               STREAMING BENCHMARKS COMPLETE                    ║"
  echo "╠══════════════════════════════════════════════════════════════════╣"
  echo "║  Total Time: ${total_elapsed}s"
  echo "║                                                            ║"
  echo "║  Results:                                                  ║"
  echo "║    Combined:    ${RESULTS_DIR}/streaming_combined.json"
  echo "║    k6 raw:      ${RESULTS_DIR}/streaming_vus*_raw.json"
  echo "║    gRPC micro:  ${RESULTS_DIR}/grpc_stream_bench.json"
  echo "║    Overhead:    ${RESULTS_DIR}/overhead_comparison.json"
  echo "║    Capacity:    ${RESULTS_DIR}/concurrent_capacity*.json"
  echo "║    Resources:   ${RESULTS_DIR}/*_resources.csv"
  echo "╚══════════════════════════════════════════════════════════════════╝"
  echo ""
}

main "$@"
