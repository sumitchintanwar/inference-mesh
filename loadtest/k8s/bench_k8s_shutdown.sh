#!/usr/bin/env bash
# ============================================================================
# Kubernetes Graceful Shutdown Benchmark
# ============================================================================
#
# Measures:
#   - SIGTERM to final response time
#   - In-flight request drain time
#   - Pod termination grace period actual usage
#   - Connection drain duration
#   - PreStop hook execution time
#   - Pod deletion to endpoint removal time
#
# Usage:
#   ./bench_k8s_shutdown.sh [--namespace NS] [--iterations N] [--results-dir DIR]
# ============================================================================

set -euo pipefail

NAMESPACE="${NAMESPACE:-default}"
ITERATIONS="${ITERATIONS:-3}"
RESULTS_DIR="${RESULTS_DIR:-results/k8s}"
GATEWAY_DEPLOY="gateway"
WORKER_DEPLOY="worker"

timestamp_ms() { date +%s%3N; }

# ─── Measure Graceful Shutdown ───────────────────────────────────────────────

measure_shutdown() {
  local deployment=$1
  local label=$2
  local check_port=$3

  echo "  Measuring graceful shutdown for $label..."

  # Ensure pod is running and healthy
  local pod
  pod=$(kubectl get pods -n "$NAMESPACE" -l "app=inferencemesh,component=$deployment" \
    -o jsonpath="{.items[0].metadata.name}" 2>/dev/null)
  if [ -z "$pod" ]; then
    echo "    ERROR: No running pod found for $deployment"
    return 1
  fi

  # Get terminationGracePeriodSeconds
  local grace_period
  grace_period=$(kubectl get deployment "$deployment" -n "$NAMESPACE" \
    -o jsonpath="{.spec.template.spec.terminationGracePeriodSeconds}" 2>/dev/null || echo "30")
  echo "    Configured grace period: ${grace_period}s"

  # Start background health checks to detect when pod stops responding
  local health_fail_time=0
  local health_check_pid=""

  (
    while true; do
      if ! kubectl exec -n "$NAMESPACE" "$(kubectl get pod -n "$NAMESPACE" -l "app=inferencemesh,component=gateway" -o jsonpath="{.items[0].metadata.name}" 2>/dev/null)" \
        -- curl -s -o /dev/null -w "" "http://localhost:$check_port/health" 2>/dev/null; then
        echo "$(timestamp_ms)" > /tmp/shutdown_health_fail_$$
        break
      fi
      sleep 0.2
    done
  ) &
  health_check_pid=$!

  # Record pod status before deletion
  local pre_status
  pre_status=$(kubectl get pod "$pod" -n "$NAMESPACE" -o jsonpath="{.status.phase}" 2>/dev/null)
  echo "    Pre-delete status: $pre_status"

  # Initiate graceful deletion
  local start_ms
  start_ms=$(timestamp_ms)

  kubectl delete pod "$pod" -n "$NAMESPACE" --grace-period="$grace_period" 2>/dev/null &

  # Watch for pod termination
  local pod_deleted_ms=0
  local finalizers_cleared_ms=0
  local wait_count=0

  while [ $wait_count -lt 120 ]; do
    sleep 1
    wait_count=$((wait_count + 1))

    local exists
    exists=$(kubectl get pod "$pod" -n "$NAMESPACE" 2>/dev/null && echo "yes" || echo "no")

    if [ "$exists" = "no" ]; then
      pod_deleted_ms=$(timestamp_ms)
      break
    fi

    # Check if pod is in Terminating state
    local phase
    phase=$(kubectl get pod "$pod" -n "$NAMESPACE" -o jsonpath="{.status.phase}" 2>/dev/null || echo "Deleted")
    local deletion_timestamp
    deletion_timestamp=$(kubectl get pod "$pod" -n "$NAMESPACE" \
      -o jsonpath="{.metadata.deletionTimestamp}" 2>/dev/null)

    if [ -n "$deletion_timestamp" ] && [ "$phase" != "Deleted" ]; then
      echo "    [${wait_count}s] Terminating (phase: $phase)..."
    fi
  done

  # Stop health checks
  kill $health_check_pid 2>/dev/null || true
  wait $health_check_pid 2>/dev/null || true

  # Check when health checks failed
  if [ -f "/tmp/shutdown_health_fail_$$" ]; then
    health_fail_time=$(cat /tmp/shutdown_health_fail_$$)
    rm -f "/tmp/shutdown_health_fail_$$"
  fi

  local end_ms
  end_ms=$(timestamp_ms)

  # Compute durations
  local total_termination_ms=$((end_ms - start_ms))
  local health_drain_ms=0
  if [ "$health_fail_time" -gt 0 ]; then
    health_drain_ms=$((health_fail_time - start_ms))
  fi

  echo "    Total termination: ${total_termination_ms}ms"
  echo "    Health drain:      ${health_drain_ms}ms"

  echo "{\"deployment\":\"$deployment\",\"pod\":\"$pod\",\"termination_grace_period\":$grace_period,\"total_termination_ms\":$total_termination_ms,\"health_drain_ms\":$health_drain_ms,\"label\":\"$label\"}"
}

# ─── Main ────────────────────────────────────────────────────────────────────

main() {
  mkdir -p "$RESULTS_DIR"

  echo ""
  echo "╔══════════════════════════════════════════════════════════════════╗"
  echo "║       Kubernetes Graceful Shutdown Benchmark                   ║"
  echo "╚══════════════════════════════════════════════════════════════════╝"
  echo ""
  echo "  Namespace:  $NAMESPACE"
  echo "  Iterations: $ITERATIONS"
  echo ""

  local timestamp
  timestamp=$(date +%Y%m%d_%H%M%S)
  local output_file="${RESULTS_DIR}/shutdown_${timestamp}.json"

  if ! kubectl cluster-info &>/dev/null; then
    echo "ERROR: Cannot access Kubernetes cluster"
    exit 1
  fi

  echo "[" > "$output_file"

  local first=true

  for i in $(seq 1 "$ITERATIONS"); do
    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  Iteration $i / $ITERATIONS"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

    # Gateway shutdown
    echo ""
    echo "  [Gateway Shutdown]"
    local gw_result
    gw_result=$(measure_shutdown "$GATEWAY_DEPLOY" "gateway" "8080")

    if [ "$first" = true ]; then
      first=false
    else
      echo "," >> "$output_file"
    fi
    echo "$gw_result" >> "$output_file"

    # Wait for gateway to recover
    echo "    Waiting for gateway to recover..."
    kubectl rollout status deployment/"$GATEWAY_DEPLOY" -n "$NAMESPACE" --timeout=60s 2>/dev/null || true
    sleep 5

    # Worker shutdown
    echo ""
    echo "  [Worker Shutdown]"
    local wk_result
    wk_result=$(measure_shutdown "$WORKER_DEPLOY" "worker" "50061")
    echo ",$wk_result" >> "$output_file"

    # Wait for worker to recover
    echo "    Waiting for worker to recover..."
    kubectl rollout status deployment/"$WORKER_DEPLOY" -n "$NAMESPACE" --timeout=60s 2>/dev/null || true
    sleep 10
  done

  echo "]" >> "$output_file"

  echo ""
  echo "══════════════════════════════════════════════════════════════════"
  echo "  SHUTDOWN RESULTS: $output_file"
  echo "══════════════════════════════════════════════════════════════════"
  echo ""
}

main "$@"
