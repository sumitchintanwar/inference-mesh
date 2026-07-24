#!/usr/bin/env bash
# ============================================================================
# Kubernetes Scaling Benchmark
# ============================================================================
#
# Measures:
#   - Scaling latency: 1→2, 2→5, 5→10 workers
#   - Pods created / destroyed per operation
#   - Traffic distribution across pods
#   - Scaling event timeline
#   - Resource usage during scaling
#
# Usage:
#   ./bench_k8s_scaling.sh [--namespace NS] [--iterations N] [--results-dir DIR]
# ============================================================================

set -euo pipefail

NAMESPACE="${NAMESPACE:-default}"
ITERATIONS="${ITERATIONS:-3}"
RESULTS_DIR="${RESULTS_DIR:-results/k8s}"
WORKER_DEPLOY="worker"
GATEWAY_DEPLOY="gateway"

timestamp_ms() { date +%s%3N; }

# ─── Measure Scale Up ────────────────────────────────────────────────────────

measure_scale() {
  local from=$1
  local to=$2
  local direction="up"
  [ "$to" -lt "$from" ] && direction="down"

  echo "  Scaling $direction: $from → $to workers..."

  # Get current pod IPs for traffic distribution analysis
  local pre_pods
  pre_pods=$(kubectl get pods -n "$NAMESPACE" -l "app=inferencemesh,component=$worker" \
    -o jsonpath="{.items[*].status.podIP}" 2>/dev/null)
  local pre_count
  pre_count=$(echo "$pre_pods" | wc -w)

  local start_ms
  start_ms=$(timestamp_ms)

  # Scale the deployment
  kubectl scale deployment "$WORKER_DEPLOY" --replicas="$to" -n "$NAMESPACE" 2>/dev/null

  # Track pod creation/deletion timeline
  local new_pods=0
  local deleted_pods=0
  local pod_names_created=()
  local pod_names_deleted=()

  # Monitor scaling progress
  local wait_count=0
  local max_wait=120
  while [ $wait_count -lt $max_wait ]; do
    sleep 2
    wait_count=$((wait_count + 2))

    local current_ready
    current_ready=$(kubectl get deployment "$WORKER_DEPLOY" -n "$NAMESPACE" \
      -o jsonpath="{.status.readyReplicas}" 2>/dev/null || echo "0")
    current_ready=${current_ready:-0}

    local current_available
    current_available=$(kubectl get deployment "$WORKER_DEPLOY" -n "$NAMESPACE" \
      -o jsonpath="{.status.availableReplicas}" 2>/dev/null || echo "0")
    current_available=${current_available:-0}

    echo "    [${wait_count}s] Ready: $current_ready/$to | Available: $current_available"

    if [ "$current_ready" -ge "$to" ]; then
      break
    fi
  done

  local end_ms
  end_ms=$(timestamp_ms)
  local scaling_duration_ms=$((end_ms - start_ms))

  # Get final pod list
  local post_pods
  post_pods=$(kubectl get pods -n "$NAMESPACE" -l "app=inferencemesh,component=$worker" \
    -o jsonpath="{.items[*].metadata.name}" 2>/dev/null)
  local post_count
  post_count=$(echo "$post_pods" | wc -w)

  local post_ips
  post_ips=$(kubectl get pods -n "$NAMESPACE" -l "app=inferencemesh,component=$worker" \
    -o jsonpath="{.items[*].status.podIP}" 2>/dev/null)

  # Traffic distribution test (round-robin check via gateway)
  local traffic_dist
  traffic_dist=$(measure_traffic_distribution "$to")

  echo "    Duration: ${scaling_duration_ms}ms"
  echo "    Pods before: $pre_count | after: $post_count"

  echo "{\"from\":$from,\"to\":$to,\"scaling_duration_ms\":$scaling_duration_ms,\"pods_before\":$pre_count,\"pods_after\":$post_count,\"traffic_distribution\":\"$traffic_dist\"}"
}

# ─── Measure Traffic Distribution ────────────────────────────────────────────

measure_traffic_distribution() {
  local expected_pods=$1
  local hit_counts=""

  # Send requests and track which pod handles them
  # This uses the headless worker-service to resolve individual pod IPs
  local gw_pod
  gw_pod=$(kubectl get pod -n "$NAMESPACE" -l "app=inferencemesh,component=gateway" \
    -o jsonpath="{.items[0].metadata.name}" 2>/dev/null)
  if [ -z "$gw_pod" ]; then
    echo "no_gateway"
    return
  fi

  # Get all worker pod IPs
  local worker_ips
  worker_ips=$(kubectl get pods -n "$NAMESPACE" -l "app=inferencemesh,component=$WORKER_DEPLOY" \
    -o jsonpath="{.items[*].status.podIP}" 2>/dev/null)

  # Simple traffic distribution via health checks
  declare -A ip_counts
  for ip in $worker_ips; do
    ip_counts[$ip]=0
  done

  local total_requests=20
  for i in $(seq 1 $total_requests); do
    # Use kubectl exec to make requests from gateway pod
    local resp
    resp=$(kubectl exec -n "$NAMESPACE" "$gw_pod" -- \
      curl -s -o /dev/null -w "%{remote_ip}" "http://worker-service:50061/health" 2>/dev/null || echo "unknown")
    if [ -n "${ip_counts[$resp]+x}" ]; then
      ip_counts[$resp]=$(( ${ip_counts[$resp]} + 1 ))
    fi
    sleep 0.1
  done

  # Format as JSON
  local dist="{"
  local first_entry=true
  for ip in "${!ip_counts[@]}"; do
    if [ "$first_entry" = true ]; then
      first_entry=false
    else
      dist+=","
    fi
    dist+="\"$ip\":${ip_counts[$ip]}"
  done
  dist+="}"

  echo "$dist"
}

# ─── Main ────────────────────────────────────────────────────────────────────

main() {
  mkdir -p "$RESULTS_DIR"

  echo ""
  echo "╔══════════════════════════════════════════════════════════════════╗"
  echo "║          Kubernetes Scaling Benchmark                          ║"
  echo "╚══════════════════════════════════════════════════════════════════╝"
  echo ""
  echo "  Namespace:  $NAMESPACE"
  echo "  Iterations: $ITERATIONS"
  echo ""

  local timestamp
  timestamp=$(date +%Y%m%d_%H%M%S)
  local output_file="${RESULTS_DIR}/scaling_${timestamp}.json"

  if ! kubectl cluster-info &>/dev/null; then
    echo "ERROR: Cannot access Kubernetes cluster"
    exit 1
  fi

  # Record initial state
  echo "  Initial state:"
  kubectl get deployments -n "$NAMESPACE" -l "app=inferencemesh" 2>/dev/null
  echo ""

  echo "[" > "$output_file"
  local first=true

  for i in $(seq 1 "$ITERATIONS"); do
    echo ""
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo "  Iteration $i / $ITERATIONS"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

    # Reset to 1 worker
    echo "  Resetting to 1 worker..."
    kubectl scale deployment "$WORKER_DEPLOY" --replicas=1 -n "$NAMESPACE" 2>/dev/null
    kubectl rollout status deployment/"$WORKER_DEPLOY" -n "$NAMESPACE" --timeout=60s 2>/dev/null || true
    sleep 5

    # 1 → 2
    echo ""
    echo "  [Scale 1→2]"
    if [ "$first" = true ]; then first=false; else echo "," >> "$output_file"; fi
    measure_scale 1 2 >> "$output_file"
    sleep 10

    # 2 → 5
    echo ""
    echo "  [Scale 2→5]"
    echo "," >> "$output_file"
    measure_scale 2 5 >> "$output_file"
    sleep 10

    # 5 → 10
    echo ""
    echo "  [Scale 5→10]"
    echo "," >> "$output_file"
    measure_scale 5 10 >> "$output_file"
    sleep 10

    # 10 → 1 (scale down)
    echo ""
    echo "  [Scale 10→1]"
    echo "," >> "$output_file"
    measure_scale 10 1 >> "$output_file"
    sleep 15
  done

  echo "]" >> "$output_file"

  echo ""
  echo "══════════════════════════════════════════════════════════════════"
  echo "  SCALING RESULTS: $output_file"
  echo "══════════════════════════════════════════════════════════════════"
  echo ""
}

main "$@"
