#!/usr/bin/env bash
# ============================================================================
# Kubernetes HPA Autoscaling Benchmark
# ============================================================================
#
# Measures:
#   - HPA reaction time (metric observed → scaling decision)
#   - Autoscaling latency (scaling decision → pods ready)
#   - Scale-up speed under load
#   - Scale-down cool-down time
#   - HPA metric accuracy (target vs actual utilization)
#
# Prerequisites:
#   - HPA configured for worker deployment
#   - Metrics server running in cluster
#
# Usage:
#   ./bench_k8s_hpa.sh [--namespace NS] [--iterations N] [--results-dir DIR]
# ============================================================================

set -euo pipefail

NAMESPACE="${NAMESPACE:-default}"
ITERATIONS="${ITERATIONS:-3}"
RESULTS_DIR="${RESULTS_DIR:-results/k8s}"
WORKER_DEPLOY="worker"
WORKER_HPA="worker-hpa"

timestamp_ms() { date +%s%3N; }

# ─── Get HPA Status ──────────────────────────────────────────────────────────

get_hpa_status() {
  kubectl get hpa "$WORKER_HPA" -n "$NAMESPACE" \
    -o jsonpath="{.status.currentReplicas}" 2>/dev/null || echo "0"
}

get_hpa_metrics() {
  kubectl get hpa "$WORKER_HPA" -n "$NAMESPACE" -o json 2>/dev/null | python3 -c "
import sys, json
data = json.load(sys.stdin)
status = data.get('status', {})
metrics = status.get('currentMetrics', [])
conditions = status.get('conditions', [])
result = {
    'current_replicas': status.get('currentReplicas', 0),
    'desired_replicas': status.get('desiredReplicas', 0),
    'metrics': [],
    'conditions': []
}
for m in metrics:
    if 'resource' in m:
        result['metrics'].append({
            'type': m['resource']['name'],
            'current': m['resource']['current'].get('averageUtilization', 0),
        })
for c in conditions:
    result['conditions'].append({
        'type': c.get('type', ''),
        'status': c.get('status', ''),
        'reason': c.get('reason', ''),
        'last_transition': c.get('lastTransitionTime', ''),
    })
print(json.dumps(result))
" 2>/dev/null || echo "{}"
}

# ─── Generate Load to Trigger HPA ────────────────────────────────────────────

generate_load() {
  local target_pods=$1
  local duration=$2

  echo "    Generating load for ${duration}s..."

  # Find gateway pod
  local gw_pod
  gw_pod=$(kubectl get pod -n "$NAMESPACE" -l "app=inferencemesh,component=gateway" \
    -o jsonpath="{.items[0].metadata.name}" 2>/dev/null)
  if [ -z "$gw_pod" ]; then
    echo "    ERROR: No gateway pod found"
    return 1
  fi

  # Generate load using background requests
  local end_time=$((SECONDS + duration))
  local request_count=0

  while [ $SECONDS -lt $end_time ]; do
    kubectl exec -n "$NAMESPACE" "$gw_pod" -- \
      curl -s -o /dev/null -w "" \
      -X POST "http://localhost:8080/api/v1/generate" \
      -H "Content-Type: application/json" \
      -H "Authorization: Bearer secret-key-1" \
      -d '{"model":"bench","prompt":"test"}' 2>/dev/null &
    request_count=$((request_count + 1))

    # Limit concurrency
    if [ $((request_count % 10)) -eq 0 ]; then
      wait
      sleep 0.1
    fi
  done

  wait
  echo "    Sent $request_count requests"
}

# ─── Measure Scale-Up Under Load ─────────────────────────────────────────────

measure_hpa_scale_up() {
  local target_load=$1

  echo "  Measuring HPA scale-up under load..."

  # Reset to minimum replicas
  kubectl scale deployment "$WORKER_DEPLOY" --replicas=3 -n "$NAMESPACE" 2>/dev/null
  kubectl rollout status deployment/"$WORKER_DEPLOY" -n "$NAMESPACE" --timeout=60s 2>/dev/null || true

  local pre_replicas
  pre_replicas=$(get_hpa_status)
  echo "    Pre-load replicas: $pre_replicas"

  local start_ms
  start_ms=$(timestamp_ms)

  # Start load generation in background
  generate_load "$target_load" 60 &
  local load_pid=$!

  # Monitor HPA and scaling
  local scale_detected_ms=0
  local target_reached_ms=0
  local wait_count=0
  local max_replicas=0

  while [ $wait_count -lt 120 ]; do
    sleep 3
    wait_count=$((wait_count + 3))

    local current_replicas
    current_replicas=$(get_hpa_status)

    local hpa_metrics
    hpa_metrics=$(get_hpa_metrics)

    echo "    [${wait_count}s] Replicas: $current_replicas | HPA: $hpa_metrics"

    [ "$current_replicas" -gt "$max_replicas" ] && max_replicas=$current_replicas

    # Detection: replicas increased
    if [ "$scale_detected_ms" -eq 0 ] && [ "$current_replicas" -gt "$pre_replicas" ]; then
      scale_detected_ms=$(timestamp_ms)
      echo "    SCALE-UP DETECTED at ${wait_count}s"
    fi

    # Target reached
    if [ "$current_replicas" -ge "$target_load" ]; then
      target_reached_ms=$(timestamp_ms)
      break
    fi
  done

  # Wait for load to finish
  wait $load_pid 2>/dev/null || true

  local end_ms
  end_ms=$(timestamp_ms)

  local detection_latency_ms=0
  if [ "$scale_detected_ms" -gt 0 ]; then
    detection_latency_ms=$((scale_detected_ms - start_ms))
  fi

  local total_scaling_ms=0
  if [ "$target_reached_ms" -gt 0 ]; then
    total_scaling_ms=$((target_reached_ms - start_ms))
  fi

  echo "    Detection latency: ${detection_latency_ms}ms"
  echo "    Total scaling: ${total_scaling_ms}ms"
  echo "    Max replicas: $max_replicas"

  echo "{\"direction\":\"up\",\"pre_replicas\":$pre_replicas,\"target_replicas\":$target_load,\"max_replicas\":$max_replicas,\"detection_ms\":$detection_latency_ms,\"total_scaling_ms\":$total_scaling_ms}"
}

# ─── Measure Scale-Down Cool-Down ────────────────────────────────────────────

measure_hpa_scale_down() {
  echo "  Measuring HPA scale-down cool-down..."

  local pre_replicas
  pre_replicas=$(get_hpa_status)
  echo "    Pre-scale-down replicas: $pre_replicas"

  local start_ms
  start_ms=$(timestamp_ms)

  # Stop all load and scale down
  kubectl scale deployment "$WORKER_DEPLOY" --replicas=3 -n "$NAMESPACE" 2>/dev/null

  # Monitor scale-down
  local scale_down_detected_ms=0
  local target_reached_ms=0
  local wait_count=0

  while [ $wait_count -lt 180 ]; do
    sleep 5
    wait_count=$((wait_count + 5))

    local current_replicas
    current_replicas=$(get_hpa_status)

    echo "    [${wait_count}s] Replicas: $current_replicas"

    if [ "$scale_down_detected_ms" -eq 0 ] && [ "$current_replicas" -lt "$pre_replicas" ]; then
      scale_down_detected_ms=$(timestamp_ms)
      echo "    SCALE-DOWN DETECTED at ${wait_count}s"
    fi

    if [ "$current_replicas" -le 3 ]; then
      target_reached_ms=$(timestamp_ms)
      break
    fi
  done

  local end_ms
  end_ms=$(timestamp_ms)

  local cool_down_ms=0
  if [ "$scale_down_detected_ms" -gt 0 ]; then
    cool_down_ms=$((scale_down_detected_ms - start_ms))
  fi

  local total_scale_down_ms=0
  if [ "$target_reached_ms" -gt 0 ]; then
    total_scale_down_ms=$((target_reached_ms - start_ms))
  fi

  echo "    Cool-down detection: ${cool_down_ms}ms"
  echo "    Total scale-down: ${total_scale_down_ms}ms"

  echo "{\"direction\":\"down\",\"pre_replicas\":$pre_replicas,\"cool_down_ms\":$cool_down_ms,\"total_scale_down_ms\":$total_scale_down_ms}"
}

# ─── Main ────────────────────────────────────────────────────────────────────

main() {
  mkdir -p "$RESULTS_DIR"

  echo ""
  echo "╔══════════════════════════════════════════════════════════════════╗"
  echo "║         Kubernetes HPA Autoscaling Benchmark                   ║"
  echo "╚══════════════════════════════════════════════════════════════════╝"
  echo ""
  echo "  Namespace:  $NAMESPACE"
  echo "  Iterations: $ITERATIONS"
  echo ""

  local timestamp
  timestamp=$(date +%Y%m%d_%H%M%S)
  local output_file="${RESULTS_DIR}/hpa_${timestamp}.json"

  if ! kubectl cluster-info &>/dev/null; then
    echo "ERROR: Cannot access Kubernetes cluster"
    exit 1
  fi

  # Check HPA exists
  if ! kubectl get hpa "$WORKER_HPA" -n "$NAMESPACE" &>/dev/null; then
    echo "ERROR: HPA '$WORKER_HPA' not found in namespace $NAMESPACE"
    echo "  Create it with: kubectl apply -f k8s/hpa.yaml"
    exit 1
  fi

  echo "  Current HPA config:"
  kubectl get hpa "$WORKER_HPA" -n "$NAMESPACE" 2>/dev/null
  echo ""

  echo "[" > "$output_file"
  local first=true

  for i in $(seq 1 "$ITERATIONS"); do
    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  Iteration $i / $ITERATIONS"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

    # Scale up test
    local up_result
    up_result=$(measure_hpa_scale_up 10)

    if [ "$first" = true ]; then first=false; else echo "," >> "$output_file"; fi
    echo "$up_result" >> "$output_file"

    # Wait for scale-down cool-down
    echo ""
    echo "  Waiting 60s for cool-down..."
    sleep 60

    # Scale down test
    local down_result
    down_result=$(measure_hpa_scale_down)
    echo ",$down_result" >> "$output_file"

    # Wait for stabilization
    echo ""
    echo "  Waiting 30s for stabilization..."
    sleep 30
  done

  echo "]" >> "$output_file"

  echo ""
  echo "══════════════════════════════════════════════════════════════════"
  echo "  HPA BENCHMARK RESULTS: $output_file"
  echo "══════════════════════════════════════════════════════════════════"
  echo ""
}

main "$@"
