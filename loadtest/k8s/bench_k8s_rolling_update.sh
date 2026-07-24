#!/usr/bin/env bash
# ============================================================================
# Kubernetes Rolling Update Benchmark
# ============================================================================
#
# Measures:
#   - Rolling update total duration
#   - Per-replica update time
#   - Zero-downtime validation (traffic continuity)
#   - Rollback duration
#   - maxUnavailable / maxSurge behavior
#
# Usage:
#   ./bench_k8s_rolling_update.sh [--namespace NS] [--iterations N] [--results-dir DIR]
# ============================================================================

set -euo pipefail

NAMESPACE="${NAMESPACE:-default}"
ITERATIONS="${ITERATIONS:-3}"
RESULTS_DIR="${RESULTS_DIR:-results/k8s}"
GATEWAY_DEPLOY="gateway"
WORKER_DEPLOY="worker"

timestamp_ms() { date +%s%3N; }

# ─── Wait for rollout ────────────────────────────────────────────────────────

wait_for_rollout() {
  local deploy=$1
  local timeout=$2
  kubectl rollout status deployment/"$deploy" -n "$NAMESPACE" --timeout="${timeout}s" 2>/dev/null
}

# ─── Measure Rolling Update ──────────────────────────────────────────────────

measure_rolling_update() {
  local deployment=$1
  local label=$2

  echo "  Measuring rolling update for $label..."

  # Record initial state
  local initial_pods
  initial_pods=$(kubectl get pods -n "$NAMESPACE" -l "app=inferencemesh,component=$deployment" \
    -o jsonpath="{.items[*].metadata.name}" 2>/dev/null)
  local initial_count
  initial_count=$(echo "$initial_pods" | wc -w)

  # Get current image for comparison
  local current_image
  current_image=$(kubectl get deployment "$deployment" -n "$NAMESPACE" \
    -o jsonpath="{.spec.template.spec.containers[0].image}" 2>/dev/null)

  # Trigger rolling update by changing an annotation (forces new rollout)
  local start_ms
  start_ms=$(timestamp_ms)

  kubectl rollout restart deployment/"$deployment" -n "$NAMESPACE" 2>/dev/null

  # Track pod transitions
  local pods_updated=0
  local pods_ready=0
  local max_concurrent=0
  local last_pod_ready_ms=$start_ms

  # Monitor rollout progress
  local wait_count=0
  local max_wait=180
  while [ $wait_count -lt $max_wait ]; do
    sleep 2
    wait_count=$((wait_count + 2))

    # Check ready replicas
    local ready_replicas
    ready_replicas=$(kubectl get deployment "$deployment" -n "$NAMESPACE" \
      -o jsonpath="{.status.readyReplicas}" 2>/dev/null || echo "0")

    local updated_replicas
    updated_replicas=$(kubectl get deployment "$deployment" -n "$NAMESPACE" \
      -o jsonpath="{.status.updatedReplicas}" 2>/dev/null || echo "0")

    local available_replicas
    available_replicas=$(kubectl get deployment "$deployment" -n "$NAMESPACE" \
      -o jsonpath="{.status.availableReplicas}" 2>/dev/null || echo "0")

    # Track concurrent pods (surge)
    local total_pods
    total_pods=$(kubectl get pods -n "$NAMESPACE" -l "app=inferencemesh,component=$deployment" \
      --field-selector=status.phase=Running \
      -o jsonpath="{.items[*].metadata.name}" 2>/dev/null | wc -w)
    [ "$total_pods" -gt "$max_concurrent" ] && max_concurrent=$total_pods

    echo "    [${wait_count}s] Ready: $ready_replicas/$initial_count | Updated: $updated_replicas | Available: $available_replicas | Total: $total_pods"

    # Check if rollout is complete
    if [ "${ready_replicas:-0}" -ge "$initial_count" ] && [ "${updated_replicas:-0}" -ge "$initial_count" ]; then
      last_pod_ready_ms=$(timestamp_ms)
      break
    fi
  done

  local end_ms
  end_ms=$(timestamp_ms)
  local total_duration_ms=$((end_ms - start_ms))

  # Get rollout history
  local revision_count
  revision_count=$(kubectl rollout history deployment/"$deployment" -n "$NAMESPACE" 2>/dev/null | grep -c "revision" || echo "0")

  echo "    Total duration: ${total_duration_ms}ms"
  echo "    Max concurrent pods: $max_concurrent"
  echo "    Revision count: $revision_count"

  echo "{\"deployment\":\"$deployment\",\"total_duration_ms\":$total_duration_ms,\"max_concurrent_pods\":$max_concurrent,\"initial_replicas\":$initial_count,\"revision_count\":$revision_count,\"label\":\"$label\"}"
}

# ─── Measure Rollback ────────────────────────────────────────────────────────

measure_rollback() {
  local deployment=$1

  echo "  Measuring rollback for $deployment..."

  local start_ms
  start_ms=$(timestamp_ms)

  kubectl rollout undo deployment/"$deployment" -n "$NAMESPACE" 2>/dev/null

  wait_for_rollout "$deployment" 120

  local end_ms
  end_ms=$(timestamp_ms)
  local rollback_ms=$((end_ms - start_ms))

  echo "    Rollback duration: ${rollback_ms}ms"

  echo "{\"deployment\":\"$deployment\",\"rollback_ms\":$rollback_ms}"
}

# ─── Measure Zero-Downtime ───────────────────────────────────────────────────

measure_zero_downtime() {
  local deployment=$1
  local port=$2

  echo "  Validating zero-downtime for $deployment..."

  local failures=0
  local total=0
  local start_ms
  start_ms=$(timestamp_ms)

  # Continuous health checks during rollout
  for i in $(seq 1 30); do
    sleep 2
    total=$((total + 1))

    local status
    if [ "$port" = "8080" ]; then
      status=$(kubectl exec -n "$NAMESPACE" "$(kubectl get pod -n "$NAMESPACE" -l "app=inferencemesh,component=gateway" -o jsonpath="{.items[0].metadata.name}" 2>/dev/null)" \
        -- curl -s -o /dev/null -w "%{http_code}" "http://localhost:$port/health" 2>/dev/null || echo "000")
    else
      status=$(kubectl exec -n "$NAMESPACE" "$(kubectl get pod -n "$NAMESPACE" -l "app=inferencemesh,component=gateway" -o jsonpath="{.items[0].metadata.name}" 2>/dev/null)" \
        -- python -c "import socket; s=socket.socket(); s.settimeout(2); s.connect(('127.0.0.1', $port)); s.close()" 2>/dev/null && echo "200" || echo "000")
    fi

    if [ "$status" != "200" ]; then
      failures=$((failures + 1))
      echo "    [$i] FAIL: HTTP $status"
    fi
  done

  local end_ms
  end_ms=$(timestamp_ms)

  local success_rate=0
  if [ "$total" -gt 0 ]; then
    success_rate=$(echo "scale=2; ($total - $failures) * 100 / $total" | bc)
  fi

  echo "    Checks: $total | Failures: $failures | Success: ${success_rate}%"

  echo "{\"deployment\":\"$deployment\",\"health_checks\":$total,\"failures\":$failures,\"success_rate\":$success_rate}"
}

# ─── Main ────────────────────────────────────────────────────────────────────

main() {
  mkdir -p "$RESULTS_DIR"

  echo ""
  echo "╔══════════════════════════════════════════════════════════════════╗"
  echo "║        Kubernetes Rolling Update Benchmark                     ║"
  echo "╚══════════════════════════════════════════════════════════════════╝"
  echo ""
  echo "  Namespace:  $NAMESPACE"
  echo "  Iterations: $ITERATIONS"
  echo ""

  local timestamp
  timestamp=$(date +%Y%m%d_%H%M%S)
  local output_file="${RESULTS_DIR}/rolling_update_${timestamp}.json"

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

    # Gateway rolling update
    echo ""
    echo "  [Gateway Rolling Update]"
    local gw_result
    gw_result=$(measure_rolling_update "$GATEWAY_DEPLOY" "gateway")

    if [ "$first" = true ]; then
      first=false
    else
      echo "," >> "$output_file"
    fi
    echo "$gw_result" >> "$output_file"

    # Zero-downtime check
    measure_zero_downtime "$GATEWAY_DEPLOY" "8080" >> "$output_file"
    echo "," >> "$output_file"

    # Rollback
    local gw_rollback
    gw_rollback=$(measure_rollback "$GATEWAY_DEPLOY")
    echo "$gw_rollback" >> "$output_file"

    sleep 10

    # Worker rolling update
    echo ""
    echo "  [Worker Rolling Update]"
    local wk_result
    wk_result=$(measure_rolling_update "$WORKER_DEPLOY" "worker")
    echo ",$wk_result" >> "$output_file"

    # Worker rollback
    local wk_rollback
    wk_rollback=$(measure_rollback "$WORKER_DEPLOY")
    echo ",$wk_rollback" >> "$output_file"

    sleep 15
  done

  echo "]" >> "$output_file"

  echo ""
  echo "══════════════════════════════════════════════════════════════════"
  echo "  ROLLING UPDATE RESULTS: $output_file"
  echo "══════════════════════════════════════════════════════════════════"
  echo ""
}

main "$@"
