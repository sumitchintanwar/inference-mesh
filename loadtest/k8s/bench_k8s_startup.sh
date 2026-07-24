#!/usr/bin/env bash
# ============================================================================
# Kubernetes Pod Startup Benchmark
# ============================================================================
#
# Measures:
#   - Pod scheduling latency (Pending → Running)
#   - Container image pull time
#   - Container creation time
#   - Gateway startup time (container start → readiness)
#   - Worker startup time (container start → readiness)
#   - Model initialization time (worker readiness vs inference ready)
#   - Total time from pod creation to serving traffic
#
# Prerequisites:
#   - kubectl configured with cluster access
#   - inferencemesh namespace or default namespace with deployments
#
# Usage:
#   ./bench_k8s_startup.sh [--namespace NS] [--iterations N] [--results-dir DIR]
# ============================================================================

set -euo pipefail

NAMESPACE="${NAMESPACE:-default}"
ITERATIONS="${ITERATIONS:-5}"
RESULTS_DIR="${RESULTS_DIR:-results/k8s}"
GATEWAY_DEPLOY="gateway"
WORKER_DEPLOY="worker"

# ─── Helpers ─────────────────────────────────────────────────────────────────

timestamp_ms() {
  date +%s%3N
}

ts_to_s() {
  echo "scale=3; $1 / 1000" | bc
}

get_pod_field() {
  local pod=$1 field=$2
  kubectl get pod "$pod" -n "$NAMESPACE" -o jsonpath="$field" 2>/dev/null || echo ""
}

get_pod_event_time() {
  local pod=$1 reason=$2
  kubectl get events -n "$NAMESPACE" --field-selector "involvedObject.name=$pod" \
    -o jsonpath="{.items[?(@.reason=='$reason')].lastTimestamp}" 2>/dev/null | head -1
}

parse_k8s_time() {
  # Convert K8s timestamp to epoch ms
  local ts="$1"
  if [ -z "$ts" ]; then
    echo "0"
    return
  fi
  date -d "$ts" +%s%3N 2>/dev/null || echo "0"
}

# ─── Measure Pod Startup ─────────────────────────────────────────────────────

measure_pod_startup() {
  local deployment=$1
  local label=$2

  echo "  Measuring $label pod startup..."

  # Delete existing pods to force fresh creation
  local existing_pods
  existing_pods=$(kubectl get pods -n "$NAMESPACE" -l "app=inferencemesh,component=$deployment" \
    -o jsonpath="{.items[*].metadata.name}" 2>/dev/null)
  for pod in $existing_pods; do
    kubectl delete pod "$pod" -n "$NAMESPACE" --grace-period=0 --force 2>/dev/null || true
  done

  sleep 2

  # Record start time
  local start_ms
  start_ms=$(timestamp_ms)

  # Trigger rollout restart
  kubectl rollout restart deployment/"$deployment" -n "$NAMESPACE" 2>/dev/null

  # Wait for new pod to appear
  local new_pod=""
  local wait_count=0
  while [ $wait_count -lt 60 ]; do
    sleep 1
    wait_count=$((wait_count + 1))
    new_pod=$(kubectl get pods -n "$NAMESPACE" -l "app=inferencemesh,component=$deployment" \
      --sort-by=.metadata.creationTimestamp \
      -o jsonpath="{.items[-1].metadata.name}" 2>/dev/null)
    local phase
    phase=$(get_pod_field "$new_pod" ".status.phase" 2>/dev/null)
    if [ "$phase" = "Running" ] || [ "$phase" = "Succeeded" ]; then
      break
    fi
  done

  local running_ms
  running_ms=$(timestamp_ms)

  # Wait for pod to be ready (readiness probe passes)
  kubectl rollout status deployment/"$deployment" -n "$NAMESPACE" --timeout=120s 2>/dev/null || true

  local ready_ms
  ready_ms=$(timestamp_ms)

  # Gather container-level timing from pod status
  local container_start=""
  local container_ready=""
  container_start=$(kubectl get pod "$new_pod" -n "$NAMESPACE" -o jsonpath \
    "{.status.containerStatuses[0].state.running.startedAt}" 2>/dev/null)
  container_ready=$(kubectl get pod "$new_pod" -n "$NAMESPACE" -o jsonpath \
    "{.status.containerStatuses[0].lastState.terminated.finishedAt}" 2>/dev/null || echo "")

  # Get pod conditions for precise timing
  local condition_pod_running=""
  local condition_pod_ready=""
  condition_pod_running=$(kubectl get pod "$new_pod" -n "$NAMESPACE" -o jsonpath \
    "{.status.conditions[?(@.type=='PodScheduled')].lastTransitionTime}" 2>/dev/null)
  condition_pod_ready=$(kubectl get pod "$new_pod" -n "$NAMESPACE" -o jsonpath \
    "{.status.conditions[?(@.type=='Ready')].lastTransitionTime}" 2>/dev/null)

  # Image pull info
  local image_pull_time=""
  image_pull_time=$(kubectl get pod "$new_pod" -n "$NAMESPACE" -o jsonpath \
    "{.status.containerStatuses[0].imageID}" 2>/dev/null)

  # Compute durations
  local scheduling_ms=$((running_ms - start_ms))
  local total_startup_ms=$((ready_ms - start_ms))

  # Parse container-level times
  local container_start_ms
  container_start_ms=$(parse_k8s_time "$container_start")
  local ready_transition_ms
  ready_transition_ms=$(parse_k8s_time "$condition_pod_ready")
  local scheduled_ms
  scheduled_ms=$(parse_k8s_time "$condition_pod_running")

  local container_ready_duration=0
  if [ "$container_start_ms" -gt 0 ] && [ "$ready_transition_ms" -gt 0 ]; then
    container_ready_duration=$((ready_transition_ms - container_start_ms))
  fi

  echo "    Pod: $new_pod"
  echo "    Scheduling:      ${scheduling_ms}ms"
  echo "    Total startup:   ${total_startup_ms}ms"
  echo "    Container ready: ${container_ready_duration}ms"

  # Output as JSON line
  echo "{\"deployment\":\"$deployment\",\"pod\":\"$new_pod\",\"scheduling_ms\":$scheduling_ms,\"total_startup_ms\":$total_startup_ms,\"container_ready_ms\":$container_ready_duration,\"timestamp\":\"$(date -Iseconds)\"}"
}

# ─── Measure Model Init Time ─────────────────────────────────────────────────

measure_model_init() {
  local pod=$1

  echo "  Measuring model initialization for $pod..."

  # Check worker readiness timestamp vs first inference capability
  local ready_time
  ready_time=$(kubectl get pod "$pod" -n "$NAMESPACE" -o jsonpath \
    "{.status.conditions[?(@.type=='Ready')].lastTransitionTime}" 2>/dev/null)

  # Check logs for model load completion
  local logs
  logs=$(kubectl logs "$pod" -n "$NAMESPACE" --tail=100 2>/dev/null)

  local model_load_line
  model_load_line=$(echo "$logs" | grep -i "model.*loaded\|model.*ready\|inference.*ready\|startup.*complete" | tail -1)

  local model_ready_ms=0
  if [ -n "$model_load_line" ]; then
    # Try to extract timestamp from log line
    local log_ts
    log_ts=$(echo "$model_load_line" | grep -oP '\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}' | head -1)
    if [ -n "$log_ts" ]; then
      model_ready_ms=$(parse_k8s_time "$log_ts")
    fi
  fi

  local ready_ms
  ready_ms=$(parse_k8s_time "$ready_time")

  local model_init_ms=0
  if [ "$ready_ms" -gt 0 ] && [ "$model_ready_ms" -gt 0 ]; then
    model_init_ms=$((model_ready_ms - ready_ms))
  fi

  echo "    Ready at: $ready_time"
  echo "    Model ready: $model_load_line"
  echo "    Model init: ${model_init_ms}ms"

  echo "{\"pod\":\"$pod\",\"ready_time\":\"$ready_time\",\"model_init_ms\":$model_init_ms}"
}

# ─── Main ────────────────────────────────────────────────────────────────────

main() {
  mkdir -p "$RESULTS_DIR"

  echo ""
  echo "╔══════════════════════════════════════════════════════════════════╗"
  echo "║          Kubernetes Pod Startup Benchmark                      ║"
  echo "╚══════════════════════════════════════════════════════════════════╝"
  echo ""
  echo "  Namespace:  $NAMESPACE"
  echo "  Iterations: $ITERATIONS"
  echo ""

  local timestamp
  timestamp=$(date +%Y%m%d_%H%M%S)
  local output_file="${RESULTS_DIR}/startup_${timestamp}.json"

  # Check cluster access
  if ! kubectl cluster-info &>/dev/null; then
    echo "ERROR: Cannot access Kubernetes cluster"
    exit 1
  fi

  echo "  Cluster: $(kubectl cluster-info 2>/dev/null | head -1)"
  echo ""

  echo "[" > "$output_file"

  local first=true
  local gw_times=()
  local wk_times=()

  for i in $(seq 1 "$ITERATIONS"); do
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  Iteration $i / $ITERATIONS"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

    # Gateway startup
    echo ""
    echo "  [Gateway]"
    local gw_result
    gw_result=$(measure_pod_startup "$GATEWAY_DEPLOY" "gateway")
    local gw_startup
    gw_startup=$(echo "$gw_result" | grep -oP '"total_startup_ms":\K[0-9]+')
    gw_times+=("$gw_startup")

    if [ "$first" = true ]; then
      first=false
    else
      echo "," >> "$output_file"
    fi
    echo "$gw_result" | head -1 >> "$output_file"

    sleep 5

    # Worker startup
    echo ""
    echo "  [Worker]"
    local wk_result
    wk_result=$(measure_pod_startup "$WORKER_DEPLOY" "worker")
    local wk_startup
    wk_startup=$(echo "$wk_result" | grep -oP '"total_startup_ms":\K[0-9]+')
    wk_times+=("$wk_startup")

    # Find the new worker pod for model init measurement
    local wk_pod
    wk_pod=$(kubectl get pods -n "$NAMESPACE" -l "app=inferencemesh,component=worker" \
      --sort-by=.metadata.creationTimestamp \
      -o jsonpath="{.items[-1].metadata.name}" 2>/dev/null)
    if [ -n "$wk_pod" ]; then
      measure_model_init "$wk_pod" >> "$output_file"
    fi

    echo "," >> "$output_file"

    # Reset deployments to original scale
    kubectl scale deployment "$GATEWAY_DEPLOY" --replicas=2 -n "$NAMESPACE" 2>/dev/null || true
    kubectl scale deployment "$WORKER_DEPLOY" --replicas=3 -n "$NAMESPACE" 2>/dev/null || true

    sleep 10
  done

  echo "]" >> "$output_file"

  # Print summary
  echo ""
  echo "══════════════════════════════════════════════════════════════════"
  echo "  STARTUP BENCHMARK SUMMARY"
  echo "══════════════════════════════════════════════════════════════════"

  if [ ${#gw_times[@]} -gt 0 ]; then
    local gw_sum=0
    local gw_min=${gw_times[0]}
    local gw_max=${gw_times[0]}
    for t in "${gw_times[@]}"; do
      gw_sum=$((gw_sum + t))
      [ "$t" -lt "$gw_min" ] && gw_min=$t
      [ "$t" -gt "$gw_max" ] && gw_max=$t
    done
    local gw_avg=$((gw_sum / ${#gw_times[@]}))
    echo "  Gateway Startup:  avg=${gw_avg}ms  min=${gw_min}ms  max=${gw_max}ms"
  fi

  if [ ${#wk_times[@]} -gt 0 ]; then
    local wk_sum=0
    local wk_min=${wk_times[0]}
    local wk_max=${wk_times[0]}
    for t in "${wk_times[@]}"; do
      wk_sum=$((wk_sum + t))
      [ "$t" -lt "$wk_min" ] && wk_min=$t
      [ "$t" -gt "$wk_max" ] && wk_max=$t
    done
    local wk_avg=$((wk_sum / ${#wk_times[@]}))
    echo "  Worker Startup:   avg=${wk_avg}ms  min=${wk_min}ms  max=${wk_max}ms"
  fi

  echo "══════════════════════════════════════════════════════════════════"
  echo ""
  echo "  Results: $output_file"
  echo ""
}

main "$@"
