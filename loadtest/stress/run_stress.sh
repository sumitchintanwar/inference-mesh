#!/usr/bin/env bash
# ============================================================================
# Stress Test Suite — Master Runner
# ============================================================================
#
# Runs progressive load tests until failure, captures resource saturation,
# and generates graphs + bottleneck analysis.
#
# Usage:
#     ./run_stress.sh [OPTIONS]
#
# Options:
#     --url URL             Gateway URL (default: http://localhost:8080)
#     --key KEY             API key (default: secret-key-1)
#     --max-vus MAX         Maximum VUs to reach (default: 500)
#     --step-size N         VUs per step (default: 10)
#     --step-duration SEC   Seconds per step (default: 30)
#     --skip-streaming      Skip streaming stress test
#     --results-dir DIR     Results directory (default: results/stress)
#
# ============================================================================

set -euo pipefail

GATEWAY_URL="${GATEWAY_URL:-http://localhost:8080}"
API_KEY="${API_KEY:-secret-key-1}"
MODEL="${MODEL:-smollm2-135m}"
MAX_VUS="${MAX_VUS:-500}"
STEP_SIZE="${STEP_SIZE:-10}"
STEP_DURATION="${STEP_DURATION:-30}"
SKIP_STREAMING=false
RESULTS_DIR="results/stress"
K6_BINARY=""

while [[ $# -gt 0 ]]; do
  case $1 in
    --url)             GATEWAY_URL="$2"; shift 2 ;;
    --key)             API_KEY="$2"; shift 2 ;;
    --model)           MODEL="$2"; shift 2 ;;
    --max-vus)         MAX_VUS="$2"; shift 2 ;;
    --step-size)       STEP_SIZE="$2"; shift 2 ;;
    --step-duration)   STEP_DURATION="$2"; shift 2 ;;
    --skip-streaming)  SKIP_STREAMING=true; shift ;;
    --results-dir)     RESULTS_DIR="$2"; shift 2 ;;
    -h|--help) head -20 "$0" | tail -15; exit 0 ;;
    *) echo "Unknown: $1"; exit 1 ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

find_k6() {
  if command -v k6 &>/dev/null; then K6_BINARY="k6"
  elif [ -x /tmp/k6 ]; then K6_BINARY="/tmp/k6"
  else echo "ERROR: k6 not found"; exit 1; fi
  echo "  k6: $K6_BINARY ($($K6_BINARY version 2>&1 | head -1))"
}

main() {
  echo ""
  echo "╔══════════════════════════════════════════════════════════════════╗"
  echo "║            STRESS TEST SUITE — Load to Failure                 ║"
  echo "╚══════════════════════════════════════════════════════════════════╝"
  echo ""
  echo "  Gateway:      $GATEWAY_URL"
  echo "  Max VUs:      $MAX_VUS"
  echo "  Step size:    $STEP_SIZE VUs"
  echo "  Step duration: ${STEP_DURATION}s"
  echo "  Results:      $RESULTS_DIR/"
  echo ""

  mkdir -p "$RESULTS_DIR"
  find_k6

  # Check gateway
  local gw_status
  gw_status=$(curl -s -o /dev/null -w "%{http_code}" "${GATEWAY_URL}/health" --max-time 5 2>/dev/null || echo "000")
  echo "  Gateway: HTTP $gw_status"
  echo ""

  local all_start
  all_start=$(date +%s)

  # Start resource monitor
  echo "  Starting resource monitor..."
  python3 "$SCRIPT_DIR/stress_monitor.py" \
    --interval 1 \
    --output "${RESULTS_DIR}/resources.csv" \
    &>"${RESULTS_DIR}/monitor.log" &
  MONITOR_PID=$!
  echo "  Monitor PID: $MONITOR_PID"

  # ─── 1. Unary Stress Test ──────────────────────────────────────────

  echo ""
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
  echo "  1/2: Unary Stress Test (Progressive Load to Failure)"
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

  "$K6_BINARY" run \
    --env "BASE_URL=$GATEWAY_URL" \
    --env "API_KEY=$API_KEY" \
    --env "MODEL=$MODEL" \
    --env "MAX_VUS=$MAX_VUS" \
    --env "STEP_SIZE=$STEP_SIZE" \
    --env "STEP_DURATION=$STEP_DURATION" \
    --env "TEST_NAME=stress_unary" \
    --out "json=${RESULTS_DIR}/stress_unary_raw.json" \
    --no-color \
    "$SCRIPT_DIR/stress_unary.js" 2>&1 | tee "${RESULTS_DIR}/stress_unary_console.txt"

  sleep 5

  # ─── 2. Streaming Stress Test ──────────────────────────────────────

  if [ "$SKIP_STREAMING" = false ]; then
    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  2/2: Streaming Stress Test (Concurrent Streams to Failure)"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

    "$K6_BINARY" run \
      --env "BASE_URL=$GATEWAY_URL" \
      --env "API_KEY=$API_KEY" \
      --env "MODEL=$MODEL" \
      --env "MAX_VUS=200" \
      --env "STEP_SIZE=5" \
      --env "STEP_DURATION=30" \
      --env "TEST_NAME=stress_streaming" \
      --out "json=${RESULTS_DIR}/stress_streaming_raw.json" \
      --no-color \
      "$SCRIPT_DIR/stress_streaming.js" 2>&1 | tee "${RESULTS_DIR}/stress_streaming_console.txt"
  fi

  # Stop monitor
  kill $MONITOR_PID 2>/dev/null || true
  wait $MONITOR_PID 2>/dev/null || true

  # ─── 3. Generate Graphs & Analysis ─────────────────────────────────

  echo ""
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
  echo "  Generating Graphs & Bottleneck Analysis"
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

  python3 "$SCRIPT_DIR/stress_graphs.py" \
    --results-dir "$RESULTS_DIR" \
    --output "${RESULTS_DIR}/graphs"

  local all_end
  all_end=$(date +%s)
  local total=$((all_end - all_start))

  echo ""
  echo "╔══════════════════════════════════════════════════════════════════╗"
  echo "║                STRESS TEST COMPLETE                            ║"
  echo "╠══════════════════════════════════════════════════════════════════╣"
  echo "║  Total Time: ${total}s"
  echo "║                                                            ║"
  echo "║  Results:                                                  ║"
  echo "║    Unary JSON:     ${RESULTS_DIR}/stress_unary_raw.json"
  echo "║    Stream JSON:    ${RESULTS_DIR}/stress_streaming_raw.json"
  echo "║    Resources:      ${RESULTS_DIR}/resources.csv"
  echo "║    Graphs:         ${RESULTS_DIR}/graphs/"
  echo "║    Analysis:       ${RESULTS_DIR}/graphs/bottleneck_analysis.json"
  echo "╚══════════════════════════════════════════════════════════════════╝"
  echo ""
}

main "$@"
