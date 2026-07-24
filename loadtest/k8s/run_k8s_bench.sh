#!/usr/bin/env bash
# ============================================================================
# Kubernetes Deployment Benchmark — Master Runner
# ============================================================================
#
# Runs all K8s deployment benchmarks and produces a combined report.
#
# Usage:
#     ./run_k8s_bench.sh [OPTIONS]
#
# Options:
#     --namespace NS         K8s namespace (default: default)
#     --iterations N         Iterations per benchmark (default: 3)
#     --skip-startup         Skip pod startup benchmark
#     --skip-rolling         Skip rolling update benchmark
#     --skip-shutdown        Skip graceful shutdown benchmark
#     --skip-scaling         Skip scaling benchmark
#     --skip-health          Skip health detection benchmark
#     --skip-hpa             Skip HPA autoscaling benchmark
#     --results-dir DIR      Results directory (default: results/k8s)
#
# ============================================================================

set -euo pipefail

NAMESPACE="${NAMESPACE:-default}"
ITERATIONS="${ITERATIONS:-3}"
RESULTS_DIR="${RESULTS_DIR:-results/k8s}"
SKIP_STARTUP=false
SKIP_ROLLING=false
SKIP_SHUTDOWN=false
SKIP_SCALING=false
SKIP_HEALTH=false
SKIP_HPA=false

while [[ $# -gt 0 ]]; do
  case $1 in
    --namespace)       NAMESPACE="$2"; shift 2 ;;
    --iterations)      ITERATIONS="$2"; shift 2 ;;
    --skip-startup)    SKIP_STARTUP=true; shift ;;
    --skip-rolling)    SKIP_ROLLING=true; shift ;;
    --skip-shutdown)   SKIP_SHUTDOWN=true; shift ;;
    --skip-scaling)    SKIP_SCALING=true; shift ;;
    --skip-health)     SKIP_HEALTH=true; shift ;;
    --skip-hpa)        SKIP_HPA=true; shift ;;
    --results-dir)     RESULTS_DIR="$2"; shift 2 ;;
    -h|--help)
      head -20 "$0" | tail -15
      exit 0
      ;;
    *) echo "Unknown: $1"; exit 1 ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

main() {
  echo ""
  echo "╔══════════════════════════════════════════════════════════════════╗"
  echo "║       Kubernetes Deployment Benchmark Suite                    ║"
  echo "╚══════════════════════════════════════════════════════════════════╝"
  echo ""
  echo "  Namespace:   $NAMESPACE"
  echo "  Iterations:  $ITERATIONS"
  echo "  Results:     $RESULTS_DIR/"
  echo ""

  # Verify cluster access
  if ! kubectl cluster-info &>/dev/null; then
    echo "ERROR: Cannot access Kubernetes cluster"
    exit 1
  fi

  echo "  Cluster: $(kubectl cluster-info 2>/dev/null | head -1)"
  echo "  Current deployments:"
  kubectl get deployments -n "$NAMESPACE" -l "app=inferencemesh" 2>/dev/null
  echo ""

  mkdir -p "$RESULTS_DIR"

  # Start resource monitor in background
  echo "  Starting K8s resource monitor..."
  python3 "$SCRIPT_DIR/k8s_monitor.py" \
    --namespace "$NAMESPACE" \
    --interval 5 \
    --output "${RESULTS_DIR}/k8s_resources.csv" \
    &>"${RESULTS_DIR}/k8s_monitor.log" &
  MONITOR_PID=$!
  echo "  Monitor PID: $MONITOR_PID"

  local all_start
  all_start=$(date +%s)

  # Run benchmarks
  if [ "$SKIP_STARTUP" = false ]; then
    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  1/6: Pod Startup Benchmark"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    NAMESPACE=$NAMESPACE ITERATIONS=$ITERATIONS RESULTS_DIR=$RESULTS_DIR \
      bash "$SCRIPT_DIR/bench_k8s_startup.sh" 2>&1 | tee "${RESULTS_DIR}/startup_console.txt"
  fi

  if [ "$SKIP_ROLLING" = false ]; then
    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  2/6: Rolling Update Benchmark"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    NAMESPACE=$NAMESPACE ITERATIONS=$ITERATIONS RESULTS_DIR=$RESULTS_DIR \
      bash "$SCRIPT_DIR/bench_k8s_rolling_update.sh" 2>&1 | tee "${RESULTS_DIR}/rolling_console.txt"
  fi

  if [ "$SKIP_SHUTDOWN" = false ]; then
    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  3/6: Graceful Shutdown Benchmark"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    NAMESPACE=$NAMESPACE ITERATIONS=$ITERATIONS RESULTS_DIR=$RESULTS_DIR \
      bash "$SCRIPT_DIR/bench_k8s_shutdown.sh" 2>&1 | tee "${RESULTS_DIR}/shutdown_console.txt"
  fi

  if [ "$SKIP_SCALING" = false ]; then
    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  4/6: Scaling Benchmark [1->2, 2->5, 5->10]"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    NAMESPACE=$NAMESPACE ITERATIONS=$ITERATIONS RESULTS_DIR=$RESULTS_DIR \
      bash "$SCRIPT_DIR/bench_k8s_scaling.sh" 2>&1 | tee "${RESULTS_DIR}/scaling_console.txt"
  fi

  if [ "$SKIP_HEALTH" = false ]; then
    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  5/6: Health Detection & Recovery Benchmark"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    NAMESPACE=$NAMESPACE ITERATIONS=$ITERATIONS RESULTS_DIR=$RESULTS_DIR \
      bash "$SCRIPT_DIR/bench_k8s_health.sh" 2>&1 | tee "${RESULTS_DIR}/health_console.txt"
  fi

  if [ "$SKIP_HPA" = false ]; then
    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  6/6: HPA Autoscaling Benchmark"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    NAMESPACE=$NAMESPACE ITERATIONS=$ITERATIONS RESULTS_DIR=$RESULTS_DIR \
      bash "$SCRIPT_DIR/bench_k8s_hpa.sh" 2>&1 | tee "${RESULTS_DIR}/hpa_console.txt"
  fi

  # Stop resource monitor
  echo ""
  echo "  Stopping resource monitor..."
  kill $MONITOR_PID 2>/dev/null || true
  wait $MONITOR_PID 2>/dev/null || true

  local all_end
  all_end=$(date +%s)
  local total_elapsed=$((all_end - all_start))

  # Generate combined report
  echo ""
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
  echo "  Generating Combined K8s Benchmark Report"
  echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

  python3 "$SCRIPT_DIR/k8s_report.py" "$RESULTS_DIR" 2>&1

  echo ""
  echo "╔══════════════════════════════════════════════════════════════════╗"
  echo "║            K8s BENCHMARK SUITE COMPLETE                        ║"
  echo "╠══════════════════════════════════════════════════════════════════╣"
  echo "║  Total Time: ${total_elapsed}s"
  echo "║                                                            ║"
  echo "║  Results:                                                  ║"
  echo "║    Combined:    ${RESULTS_DIR}/k8s_combined.json"
  echo "║    Startup:     ${RESULTS_DIR}/startup_*.json"
  echo "║    Rolling:     ${RESULTS_DIR}/rolling_update_*.json"
  echo "║    Shutdown:    ${RESULTS_DIR}/shutdown_*.json"
  echo "║    Scaling:     ${RESULTS_DIR}/scaling_*.json"
  echo "║    Health:      ${RESULTS_DIR}/health_*.json"
  echo "║    HPA:         ${RESULTS_DIR}/hpa_*.json"
  echo "║    Resources:   ${RESULTS_DIR}/k8s_resources.csv"
  echo "╚══════════════════════════════════════════════════════════════════╝"
  echo ""
}

main "$@"
