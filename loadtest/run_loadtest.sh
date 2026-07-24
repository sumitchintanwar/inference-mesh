#!/usr/bin/env bash
# ============================================================================
# InferenceMesh Load Test Runner
# ============================================================================
#
# Runs k6 load tests at all specified concurrency levels, with resource
# monitoring, and produces a combined dashboard.
#
# Usage:
#     ./run_loadtest.sh [OPTIONS]
#
# Options:
#     --url URL           Gateway URL (default: http://localhost:8080)
#     --key KEY           API key (default: secret-key-1)
#     --model MODEL       Model name (default: smollm2-135m)
#     --vus VUS           Comma-separated VU counts (default: 1,10,50,100,250,500,1000)
#     --ramp-up SEC       Ramp-up time per level (default: 30)
#     --stable SEC        Stable test time per level (default: 60)
#     --ramp-down SEC     Ramp-down time (default: 10)
#     --tests TESTS       Tests to run: unary,streaming,health,all (default: all)
#     --skip-monitor      Skip resource monitoring
#     --results-dir DIR   Results directory (default: results/)
#
# Prerequisites:
#     - k6 binary in PATH or /tmp/k6
#     - Gateway running at the specified URL
#     - Worker processes running (for resource monitoring)
#
# ============================================================================

set -euo pipefail

# ─── Defaults ────────────────────────────────────────────────────────────────

GATEWAY_URL="${GATEWAY_URL:-http://localhost:8080}"
API_KEY="${API_KEY:-secret-key-1}"
MODEL="${MODEL:-smollm2-135m}"
VU_LEVELS="${VU_LEVELS:-1,10,50,100,250,500,1000}"
RAMP_UP="${RAMP_UP:-30}"
STABLE="${STABLE:-60}"
RAMP_DOWN="${RAMP_DOWN:-10}"
TESTS="${TESTS:-all}"
SKIP_MONITOR=false
RESULTS_DIR="results"
K6_BINARY=""

# ─── Parse Arguments ─────────────────────────────────────────────────────────

while [[ $# -gt 0 ]]; do
  case $1 in
    --url)         GATEWAY_URL="$2"; shift 2 ;;
    --key)         API_KEY="$2"; shift 2 ;;
    --model)       MODEL="$2"; shift 2 ;;
    --vus)         VU_LEVELS="$2"; shift 2 ;;
    --ramp-up)     RAMP_UP="$2"; shift 2 ;;
    --stable)      STABLE="$2"; shift 2 ;;
    --ramp-down)   RAMP_DOWN="$2"; shift 2 ;;
    --tests)       TESTS="$2"; shift 2 ;;
    --skip-monitor) SKIP_MONITOR=true; shift ;;
    --results-dir) RESULTS_DIR="$2"; shift 2 ;;
    -h|--help)
      head -25 "$0" | tail -18
      exit 0
      ;;
    *)
      echo "Unknown option: $1"
      exit 1
      ;;
  esac
done

# ─── Find k6 ─────────────────────────────────────────────────────────────────

find_k6() {
  if command -v k6 &>/dev/null; then
    K6_BINARY="k6"
  elif [ -x /tmp/k6 ]; then
    K6_BINARY="/tmp/k6"
  elif [ -x ./k6 ]; then
    K6_BINARY="./k6"
  else
    echo "ERROR: k6 not found. Install from https://k6.io/docs/get-started/installation/"
    echo "  Or download: curl -sL https://github.com/grafana/k6/releases/download/v0.56.0/k6-v0.56.0-linux-amd64.tar.gz | tar xz && mv k6-v0.56.0-linux-amd64/k6 /tmp/k6"
    exit 1
  fi
  echo "Using k6: $K6_BINARY ($($K6_BINARY version 2>&1 | head -1))"
}

# ─── Health Check ────────────────────────────────────────────────────────────

check_gateway() {
  echo "Checking gateway at ${GATEWAY_URL}..."
  local status
  status=$(curl -s -o /dev/null -w "%{http_code}" "${GATEWAY_URL}/health" --max-time 5 2>/dev/null || echo "000")
  if [ "$status" = "200" ]; then
    echo "  Gateway is healthy (HTTP $status)"
  else
    echo "  WARNING: Gateway returned HTTP $status at ${GATEWAY_URL}/health"
    echo "  Continuing anyway (tests may fail)..."
  fi
}

# ─── Run Single k6 Test ──────────────────────────────────────────────────────

run_k6_test() {
  local test_type=$1
  local vu_count=$2
  local script=""

  case $test_type in
    unary)     script="k6_unary.js" ;;
    streaming) script="k6_streaming.js" ;;
    health)    script="k6_health.js" ;;
    *)         echo "Unknown test type: $test_type"; return 1 ;;
  esac

  local script_path
  script_path="$(dirname "$0")/${script}"
  if [ ! -f "$script_path" ]; then
    echo "  Script not found: $script_path"
    return 1
  fi

  echo ""
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
  echo "  Running: ${test_type} | VUs: ${vu_count}"
  echo "  Duration: ${RAMP_UP}s ramp-up + ${STABLE}s stable + ${RAMP_DOWN}s ramp-down"
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

  local test_name="${test_type}_vus${vu_count}"
  local output_json="${RESULTS_DIR}/${test_name}_$(date +%Y%m%d_%H%M%S).json"

  # Start resource monitor in background
  local monitor_pid=""
  if [ "$SKIP_MONITOR" = false ]; then
    echo "  Starting resource monitor..."
    python3 "$(dirname "$0")/monitor.py" \
      --auto \
      --gateway-port 8080 \
      --worker-port 50061 \
      --output "${RESULTS_DIR}/resource_${test_name}.csv" \
      --interval 2 \
      &>"${RESULTS_DIR}/monitor_${test_name}.log" &
    monitor_pid=$!
    echo "  Monitor PID: $monitor_pid"
  fi

  # Run k6
  local start_time
  start_time=$(date +%s)

  "$K6_BINARY" run \
    --env "BASE_URL=${GATEWAY_URL}" \
    --env "API_KEY=${API_KEY}" \
    --env "MODEL=${MODEL}" \
    --env "VUS=${vu_count}" \
    --env "RAMP_UP_SECONDS=${RAMP_UP}" \
    --env "STABLE_SECONDS=${STABLE}" \
    --env "RAMP_DOWN_SECONDS=${RAMP_DOWN}" \
    --env "TEST_NAME=${test_name}" \
    --out "json=${output_json}" \
    --no-color \
    "$script_path" 2>&1 | tee "${RESULTS_DIR}/${test_name}_console.txt"

  local exit_code=${PIPESTATUS[0]}

  local end_time
  end_time=$(date +%s)
  local elapsed=$((end_time - start_time))

  # Stop resource monitor
  if [ -n "$monitor_pid" ]; then
    echo "  Stopping resource monitor (PID: $monitor_pid)..."
    kill "$monitor_pid" 2>/dev/null || true
    wait "$monitor_pid" 2>/dev/null || true
  fi

  echo ""
  echo "  Test completed in ${elapsed}s (exit code: ${exit_code})"
  echo "  Raw results: ${output_json}"

  return $exit_code
}

# ─── Main ────────────────────────────────────────────────────────────────────

main() {
  echo ""
  echo "╔══════════════════════════════════════════════════════════════════╗"
  echo "║           InferenceMesh Load Test Suite                        ║"
  echo "╚══════════════════════════════════════════════════════════════════╝"
  echo ""
  echo "  Gateway:   ${GATEWAY_URL}"
  echo "  API Key:   ${API_KEY}"
  echo "  Model:     ${MODEL}"
  echo "  VUs:       ${VU_LEVELS}"
  echo "  Ramp-up:   ${RAMP_UP}s"
  echo "  Stable:    ${STABLE}s"
  echo "  Ramp-down: ${RAMP_DOWN}s"
  echo "  Tests:     ${TESTS}"
  echo "  Monitor:   $([ "$SKIP_MONITOR" = true ] && echo "disabled" || echo "enabled")"
  echo "  Results:   ${RESULTS_DIR}/"
  echo ""

  # Setup
  find_k6
  mkdir -p "$RESULTS_DIR"
  check_gateway

  # Parse VU levels
  IFS=',' read -ra VU_ARRAY <<< "$VU_LEVELS"

  # Determine tests to run
  local test_types=()
  case $TESTS in
    all)       test_types=(unary streaming health) ;;
    unary)     test_types=(unary) ;;
    streaming) test_types=(streaming) ;;
    health)    test_types=(health) ;;
    *)         test_types=($TESTS) ;;
  esac

  # Track results
  local total_tests=0
  local passed_tests=0
  local failed_tests=0
  local all_start
  all_start=$(date +%s)

  # Run each test type at each VU level
  for test_type in "${test_types[@]}"; do
    echo ""
    echo "██████████████████████████████████████████████████████████████████"
    echo "  TEST SUITE: ${test_type^^}"
    echo "██████████████████████████████████████████████████████████████████"

    for vu in "${VU_ARRAY[@]}"; do
      total_tests=$((total_tests + 1))

      if run_k6_test "$test_type" "$vu"; then
        passed_tests=$((passed_tests + 1))
      else
        failed_tests=$((failed_tests + 1))
        echo "  WARNING: Test failed for ${test_type} VUs=${vu}"
      fi

      # Cooldown between tests
      echo "  Cooling down 5s..."
      sleep 5
    done
  done

  local all_end
  all_end=$(date +%s)
  local total_elapsed=$((all_end - all_start))

  # Generate combined dashboard
  echo ""
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
  echo "  Generating dashboard and combined CSV..."
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

  python3 "$(dirname "$0")/analyze.py" \
    --results-dir "$RESULTS_DIR" \
    --output "${RESULTS_DIR}/dashboard.html" \
    --csv "${RESULTS_DIR}/combined_results.csv"

  # Final summary
  echo ""
  echo "╔══════════════════════════════════════════════════════════════════╗"
  echo "║                    LOAD TEST COMPLETE                          ║"
  echo "╠══════════════════════════════════════════════════════════════════╣"
  echo "║  Total Time:   ${total_elapsed}s"
  echo "║  Total Tests:  ${total_tests}"
  echo "║  Passed:       ${passed_tests}"
  echo "║  Failed:       ${failed_tests}"
  echo "║                                                            ║"
  echo "║  Results:                                                  ║"
  echo "║    Dashboard:  ${RESULTS_DIR}/dashboard.html"
  echo "║    CSV:        ${RESULTS_DIR}/combined_results.csv"
  echo "║    JSON:       ${RESULTS_DIR}/combined_results.json"
  echo "║    Raw k6:     ${RESULTS_DIR}/*.json"
  echo "║    Monitors:   ${RESULTS_DIR}/resource_*.csv"
  echo "╚══════════════════════════════════════════════════════════════════╝"
  echo ""

  if [ "$failed_tests" -gt 0 ]; then
    exit 1
  fi
}

main "$@"
