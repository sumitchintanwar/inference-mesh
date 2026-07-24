#!/usr/bin/env bash
# ============================================================================
# Scalability Benchmark — Master Runner
# ============================================================================
#
# Runs a fixed-VU load test at each worker count (1, 2, 3, 5, 10),
# scales workers via `kubectl scale`, and captures per-step metrics.
# Produces JSON files consumed by analyze_scale.py.
#
# Usage:
#     ./run_scale.sh [OPTIONS]
#
# Options:
#     --url URL             Gateway URL (default: http://localhost:8080)
#     --key KEY             API key (default: secret-key-1)
#     --vus N               Fixed VUs per step (default: 50)
#     --duration SEC        Test duration per step (default: 60)
#     --cooldown SEC        Wait between scale events (default: 30)
#     --steps COUNTS        Comma-separated worker counts (default: 1,2,3,5,10)
#     --namespace NS        K8s namespace (default: default)
#     --deploy NAME         Worker deployment name (default: worker)
#     --results-dir DIR     Results directory (default: results/scale)
#     --skip-k8s            Skip kubectl scaling (use for manual setup)
#
# ============================================================================

set -euo pipefail

GATEWAY_URL="${GATEWAY_URL:-http://localhost:8080}"
API_KEY="${API_KEY:-secret-key-1}"
MODEL="${MODEL:-smollm2-135m}"
VUS="${VUS:-50}"
DURATION="${DURATION:-60}"
COOLDOWN="${COOLDOWN:-30}"
STEPS="${STEPS:-1,2,3,5,10}"
NAMESPACE="${NAMESPACE:-default}"
DEPLOY="${DEPLOY:-worker}"
RESULTS_DIR="results/scale"
SKIP_K8S=false
K6_BINARY=""

while [[ $# -gt 0 ]]; do
  case $1 in
    --url)           GATEWAY_URL="$2"; shift 2 ;;
    --key)           API_KEY="$2"; shift 2 ;;
    --model)         MODEL="$2"; shift 2 ;;
    --vus)           VUS="$2"; shift 2 ;;
    --duration)      DURATION="$2"; shift 2 ;;
    --cooldown)      COOLDOWN="$2"; shift 2 ;;
    --steps)         STEPS="$2"; shift 2 ;;
    --namespace)     NAMESPACE="$2"; shift 2 ;;
    --deploy)        DEPLOY="$2"; shift 2 ;;
    --results-dir)   RESULTS_DIR="$2"; shift 2 ;;
    --skip-k8s)      SKIP_K8S=true; shift ;;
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

scale_workers() {
  local count=$1
  if [ "$SKIP_K8S" = true ]; then
    echo "  [skip-k8s] Assuming $count workers already running"
    return 0
  fi
  kubectl scale deployment "$DEPLOY" --replicas="$count" -n "$NAMESPACE" 2>/dev/null
  kubectl rollout status deployment/"$DEPLOY" -n "$NAMESPACE" --timeout=120s 2>/dev/null || true
  sleep 3
}

get_worker_count() {
  if [ "$SKIP_K8S" = true ]; then
    echo "?"
    return
  fi
  kubectl get deployment "$DEPLOY" -n "$NAMESPACE" \
    -o jsonpath="{.status.readyReplicas}" 2>/dev/null || echo "0"
}

main() {
  echo ""
  echo "╔══════════════════════════════════════════════════════════════════╗"
  echo "║          SCALABILITY BENCHMARK — Worker Scaling Analysis       ║"
  echo "╚══════════════════════════════════════════════════════════════════╝"
  echo ""
  echo "  Gateway:    $GATEWAY_URL"
  echo "  VUs:        $VUS (fixed)"
  echo "  Duration:   ${DURATION}s per step"
  echo "  Cooldown:   ${COOLDOWN}s between steps"
  echo "  Steps:      $STEPS workers"
  echo "  Results:    $RESULTS_DIR/"
  echo ""

  mkdir -p "$RESULTS_DIR"
  find_k6

  # Check gateway
  local gw_status
  gw_status=$(curl -s -o /dev/null -w "%{http_code}" "${GATEWAY_URL}/health" --max-time 5 2>/dev/null || echo "000")
  echo "  Gateway: HTTP $gw_status"
  echo ""

  if [ "$gw_status" != "200" ]; then
    echo "  ERROR: Gateway not reachable at $GATEWAY_URL"
    exit 1
  fi

  local all_start
  all_start=$(date +%s)

  # Start resource monitor
  echo "  Starting resource monitor..."
  python3 "$SCRIPT_DIR/../monitor.py" \
    --auto --gateway-port 8080 --worker-port 50061 \
    --interval 1 \
    --output "${RESULTS_DIR}/resources.csv" \
    &>"${RESULTS_DIR}/monitor.log" &
  MONITOR_PID=$!
  echo "  Monitor PID: $MONITOR_PID"
  echo ""

  # Split steps into array
  IFS=',' read -ra STEP_ARRAY <<< "$STEPS"
  local total_steps=${#STEP_ARRAY[@]}
  local step_num=0

  # Summary collector
  local summary_file="${RESULTS_DIR}/scale_summary.json"
  echo "[" > "$summary_file"
  local first_entry=true

  for worker_count in "${STEP_ARRAY[@]}"; do
    step_num=$((step_num + 1))

    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  Step $step_num / $total_steps: $worker_count workers"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

    # Scale workers
    echo "  Scaling to $worker_count workers..."
    scale_workers "$worker_count"
    local actual
    actual=$(get_worker_count)
    echo "  Ready workers: $actual"

    # Wait for stabilization
    echo "  Waiting ${COOLDOWN}s for stabilization..."
    sleep "$COOLDOWN"

    # Run k6
    local test_name="scale_${worker_count}workers"
    echo "  Running k6: VUs=$VUS, Duration=${DURATION}s"

    "$K6_BINARY" run \
      --env "BASE_URL=$GATEWAY_URL" \
      --env "API_KEY=$API_KEY" \
      --env "MODEL=$MODEL" \
      --env "VUS=$VUS" \
      --env "DURATION=$DURATION" \
      --env "WORKERS=$worker_count" \
      --env "TEST_NAME=$test_name" \
      --out "json=${RESULTS_DIR}/${test_name}_raw.json" \
      --no-color \
      "$SCRIPT_DIR/k6_scale.js" 2>&1 | tee "${RESULTS_DIR}/${test_name}_console.txt"

    # Append to summary
    if [ "$first_entry" = true ]; then first_entry=false; else echo "," >> "$summary_file"; fi
    local json_file
    json_file=$(ls -t "${RESULTS_DIR}/${test_name}_"*.json 2>/dev/null | head -1)
    if [ -n "$json_file" ]; then
      cat "$json_file" >> "$summary_file"
    fi

    echo ""
    echo "  Step $step_num complete. Sleeping ${COOLDOWN}s before next..."
    sleep "$COOLDOWN"
  done

  echo "]" >> "$summary_file"

  # Stop monitor
  kill $MONITOR_PID 2>/dev/null || true
  wait $MONITOR_PID 2>/dev/null || true

  # Generate analysis
  echo ""
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
  echo "  Generating Scalability Analysis"
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

  python3 "$SCRIPT_DIR/analyze_scale.py" \
    --results-dir "$RESULTS_DIR" \
    --output "${RESULTS_DIR}"

  local all_end
  all_end=$(date +%s)
  local total=$((all_end - all_start))

  echo ""
  echo "╔══════════════════════════════════════════════════════════════════╗"
  echo "║            SCALABILITY BENCHMARK COMPLETE                      ║"
  echo "╠══════════════════════════════════════════════════════════════════╣"
  echo "║  Total Time: ${total}s"
  echo "║                                                            ║"
  echo "║  Results:                                                  ║"
  echo "║    Scale JSON:    ${RESULTS_DIR}/scale_summary.json"
  echo "║    Resources:     ${RESULTS_DIR}/resources.csv"
  echo "║    Analysis:      ${RESULTS_DIR}/analysis.json"
  echo "║    Plots:         ${RESULTS_DIR}/plots/"
  echo "║    Dashboard:     ${RESULTS_DIR}/scale_dashboard.html"
  echo "╚══════════════════════════════════════════════════════════════════╝"
  echo ""
}

main "$@"
