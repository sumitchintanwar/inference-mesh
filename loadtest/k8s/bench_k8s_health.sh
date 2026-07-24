#!/usr/bin/env bash
# ============================================================================
# Kubernetes Health Detection & Recovery Benchmark
# ============================================================================
#
# Measures:
#   - Time to detect unhealthy worker (liveness probe interval)
#   - Time to remove unhealthy worker (pod eviction)
#   - Time to replace unhealthy worker (new pod scheduling)
#   - Full recovery time (unhealthy → replacement serving traffic)
#   - Worker replacement pod startup time
#
# Usage:
#   ./bench_k8s_health.sh [--namespace NS] [--iterations N] [--results-dir DIR]
# ============================================================================

set -euo pipefail

NAMESPACE="${NAMESPACE:-default}"
ITERATIONS="${ITERATIONS:-3}"
RESULTS_DIR="${RESULTS_DIR:-results/k8s}"
WORKER_DEPLOY="worker"

timestamp_ms() { date +%s%3N; }

# ─── Simulate Unhealthy Worker ───────────────────────────────────────────────

simulate_unhealthy_worker() {
  local pod=$1

  echo "    Simulating unhealthy worker: $pod"

  # Method 1: Scale down the process inside the container to force liveness failure
  # This kills the main process, which causes the container to restart
  kubectl exec -n "$NAMESPACE" "$pod" -- kill -9 1 2>/dev/null || true
}

# ─── Measure Health Detection ────────────────────────────────────────────────

measure_health_detection() {
  echo "  Measuring health detection time..."

  # Get a running worker pod
  local target_pod
  target_pod=$(kubectl get pods -n "$NAMESPACE" -l "app=inferencemesh,component=$WORKER_DEPLOY" \
    -o jsonpath="{.items[0].metadata.name}" 2>/dev/null)
  if [ -z "$target_pod" ]; then
    echo "    ERROR: No running worker pod found"
    return 1
  fi

  echo "    Target pod: $target_pod"

  # Record pod status before failure
  local pre_restart_count
  pre_restart_count=$(kubectl get pod "$target_pod" -n "$NAMESPACE" \
    -o jsonpath="{.status.containerStatuses[0].restartCount}" 2>/dev/null || echo "0")

  local start_ms
  start_ms=$(timestamp_ms)

  # Simulate failure
  simulate_unhealthy_worker "$target_pod"

  # Watch for restart or eviction
  local detected_ms=0
  local evicted_ms=0
  local wait_count=0
  local max_wait=120

  while [ $wait_count -lt $max_wait ]; do
    sleep 2
    wait_count=$((wait_count + 2))

    # Check if pod was restarted
    local current_restart_count
    current_restart_count=$(kubectl get pod "$target_pod" -n "$NAMESPACE" \
      -o jsonpath="{.status.containerStatuses[0].restartCount}" 2>/dev/null || echo "0")

    local current_status
    current_status=$(kubectl get pod "$target_pod" -n "$NAMESPACE" \
      -o jsonpath="{.status.phase}" 2>/dev/null || echo "Unknown")

    local current_ready
    current_ready=$(kubectl get pod "$target_pod" -n "$NAMESPACE" \
      -o jsonpath="{.status.containerStatuses[0].ready}" 2>/dev/null || echo "false")

    echo "    [${wait_count}s] Status: $current_status | Ready: $current_ready | Restarts: $current_restart_count"

    # Detection: restart count increased or ready=false
    if [ "$detected_ms" -eq 0 ] && { [ "$current_restart_count" -gt "$pre_restart_count" ] || [ "$current_ready" = "false" ]; }; then
      detected_ms=$(timestamp_ms)
      echo "    DETECTED at ${wait_count}s"
    fi

    # Pod eviction/replacement: old pod gone or new pod running
    local new_pod
    new_pod=$(kubectl get pods -n "$NAMESPACE" -l "app=inferencemesh,component=$WORKER_DEPLOY" \
      --sort-by=.metadata.creationTimestamp \
      -o jsonpath="{.items[-1].metadata.name}" 2>/dev/null)

    if [ -n "$new_pod" ] && [ "$new_pod" != "$target_pod" ]; then
      local new_phase
      new_phase=$(kubectl get pod "$new_pod" -n "$NAMESPACE" \
        -o jsonpath="{.status.phase}" 2>/dev/null)
      if [ "$new_phase" = "Running" ]; then
        evicted_ms=$(timestamp_ms)
        echo "    REPLACED: $new_pod is running"
        break
      fi
    fi

    # Also check if old pod recovered
    if [ "$current_ready" = "true" ] && [ "$current_restart_count" -gt "$pre_restart_count" ]; then
      evicted_ms=$(timestamp_ms)
      echo "    RECOVERED: $target_pod restarted and ready"
      break
    fi
  done

  local detection_time_ms=0
  if [ "$detected_ms" -gt 0 ]; then
    detection_time_ms=$((detected_ms - start_ms))
  fi

  local replacement_time_ms=0
  if [ "$evicted_ms" -gt 0 ]; then
    replacement_time_ms=$((evicted_ms - start_ms))
  fi

  echo "    Detection time: ${detection_time_ms}ms"
  echo "    Replacement time: ${replacement_time_ms}ms"

  echo "{\"pod\":\"$target_pod\",\"detection_ms\":$detection_time_ms,\"replacement_ms\":$replacement_time_ms,\"pre_restarts\":$pre_restart_count}"
}

# ─── Measure Full Recovery ───────────────────────────────────────────────────

measure_full_recovery() {
  echo "  Measuring full recovery time..."

  local start_ms
  start_ms=$(timestamp_ms)

  # Wait for all pods to be ready
  kubectl rollout status deployment/"$WORKER_DEPLOY" -n "$NAMESPACE" --timeout=120s 2>/dev/null

  # Verify the replacement pod can serve traffic
  local gw_pod
  gw_pod=$(kubectl get pod -n "$NAMESPACE" -l "app=inferencemesh,component=gateway" \
    -o jsonpath="{.items[0].metadata.name}" 2>/dev/null)

  local traffic_ok=false
  local wait_count=0
  while [ $wait_count -lt 30 ]; do
    sleep 2
    wait_count=$((wait_count + 2))

    local status
    status=$(kubectl exec -n "$NAMESPACE" "$gw_pod" -- \
      curl -s -o /dev/null -w "%{http_code}" "http://worker-service:50061/health" 2>/dev/null || echo "000")

    if [ "$status" = "200" ]; then
      traffic_ok=true
      break
    fi
  done

  local end_ms
  end_ms=$(timestamp_ms)
  local recovery_ms=$((end_ms - start_ms))

  echo "    Traffic serving: $traffic_ok"
  echo "    Full recovery: ${recovery_ms}ms"

  echo "{\"full_recovery_ms\":$recovery_ms,\"traffic_serving\":$traffic_ok}"
}

# ─── Main ────────────────────────────────────────────────────────────────────

main() {
  mkdir -p "$RESULTS_DIR"

  echo ""
  echo "╔══════════════════════════════════════════════════════════════════╗"
  echo "║     Kubernetes Health Detection & Recovery Benchmark           ║"
  echo "╚══════════════════════════════════════════════════════════════════╝"
  echo ""
  echo "  Namespace:  $NAMESPACE"
  echo "  Iterations: $ITERATIONS"
  echo ""

  local timestamp
  timestamp=$(date +%Y%m%d_%H%M%S)
  local output_file="${RESULTS_DIR}/health_${timestamp}.json"

  if ! kubectl cluster-info &>/dev/null; then
    echo "ERROR: Cannot access Kubernetes cluster"
    exit 1
  fi

  # Get liveness probe config
  local liveness_period
  liveness_period=$(kubectl get deployment "$WORKER_DEPLOY" -n "$NAMESPACE" \
    -o jsonpath="{.spec.template.spec.containers[0].livenessProbe.periodSeconds}" 2>/dev/null || echo "15")
  local liveness_delay
  liveness_delay=$(kubectl get deployment "$WORKER_DEPLOY" -n "$NAMESPACE" \
    -o jsonpath="{.spec.template.spec.containers[0].livenessProbe.initialDelaySeconds}" 2>/dev/null || echo "30")

  echo "  Liveness probe: initial_delay=${liveness_delay}s period=${liveness_period}s"
  echo "  Expected detection window: ${liveness_delay}s-${liveness_delay}+${liveness_period}s"
  echo ""

  echo "[" > "$output_file"
  local first=true

  for i in $(seq 1 "$ITERATIONS"); do
    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  Iteration $i / $ITERATIONS"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

    # Ensure healthy starting state
    echo "  Ensuring healthy state..."
    kubectl rollout status deployment/"$WORKER_DEPLOY" -n "$NAMESPACE" --timeout=60s 2>/dev/null || true
    sleep 5

    # Measure detection
    local detection_result
    detection_result=$(measure_health_detection)

    if [ "$first" = true ]; then first=false; else echo "," >> "$output_file"; fi
    echo "$detection_result" >> "$output_file"

    # Measure recovery
    echo ""
    local recovery_result
    recovery_result=$(measure_full_recovery)
    echo ",$recovery_result" >> "$output_file"

    # Wait for everything to stabilize
    echo ""
    echo "  Waiting for cluster to stabilize..."
    sleep 30
  done

  echo "]" >> "$output_file"

  echo ""
  echo "══════════════════════════════════════════════════════════════════"
  echo "  HEALTH DETECTION RESULTS: $output_file"
  echo "══════════════════════════════════════════════════════════════════"
  echo ""
}

main "$@"
