#!/usr/bin/env bash
set -euo pipefail

# smoke-test.sh — verify an active deployment by running end-to-end probes
#
# Usage:
#   ./scripts/smoke-test.sh                    # test all services
#   ./scripts/smoke-test.sh --verbose           # detailed output
#   ./scripts/smoke-test.sh gateway            # test a single service

SERVICE="${1:-all}"
VERBOSE=false
[ "${1:-}" = "--verbose" ] && VERBOSE=true && SERVICE="${2:-all}"

EXIT_CODE=0
FAILURES=""

log()  { echo "[$(date -Iseconds)] $*"; }
pass() { log "PASS: $*"; }
fail() { log "FAIL: $*"; EXIT_CODE=1; FAILURES="$FAILURES $1"; }

# ── Gateway smoke tests ────────────────────────────────────────────────
test_gateway() {
    log "=== Gateway Smoke Tests ==="

    # 1. Health endpoint
    local health_status
    health_status=$(curl -so /dev/null -w '%{http_code}' http://localhost:8000/health 2>/dev/null || echo "000")
    if [ "$health_status" = "200" ]; then
        pass "GET /health → 200"
    else
        fail "gateway_health" "GET /health → $health_status (expected 200)"
    fi

    # 2. Readiness endpoint
    local ready_status
    ready_status=$(curl -so /dev/null -w '%{http_code}' http://localhost:8000/ready 2>/dev/null || echo "000")
    if [ "$ready_status" = "200" ]; then
        pass "GET /ready → 200"
    else
        fail "gateway_ready" "GET /ready → $ready_status (expected 200)"
    fi

    # 3. Prometheus metrics
    local metric_count
    metric_count=$(curl -sf http://localhost:8000/metrics 2>/dev/null | grep -c 'gateway_http_' || true)
    if [ "$metric_count" -ge 2 ]; then
        pass "GET /metrics → $metric_count gateway metrics found"
    else
        fail "gateway_metrics" "/metrics returned $metric_count gateway metrics (expected ≥2)"
    fi

    # 4. Chat endpoint (basic connectivity)
    local chat_status
    chat_status=$(curl -so /dev/null -w '%{http_code}' -X POST http://localhost:8000/chat \
        -F "prompt=Say hello" -F "model=smollm" 2>/dev/null || echo "000")
    if [ "$chat_status" = "200" ]; then
        pass "POST /chat → 200"
    else
        fail "gateway_chat" "POST /chat → $chat_status (expected 200)"
    fi
}

# ── Orchestrator smoke tests ───────────────────────────────────────────
test_orchestrator() {
    log "=== Orchestrator Smoke Tests ==="

    # 1. Prometheus metrics
    local uptime
    uptime=$(curl -sf http://localhost:8002/metrics 2>/dev/null | grep 'orchestrator_requests_total' | head -1 || true)
    if [ -n "$uptime" ]; then
        pass "Metrics endpoint: orchestrator_requests_total found"
    else
        fail "orchestrator_metrics" "No orchestrator_requests_total metric found"
    fi

    # 2. gRPC health (via prometheus metrics as indicator)
    local healthy
    healthy=$(curl -sf http://localhost:8002/metrics 2>/dev/null | grep 'orchestrator_healthy_workers' || true)
    if [ -n "$healthy" ]; then
        pass "Healthy workers metric present"
    else
        fail "orchestrator_healthy" "No healthy workers metric"
    fi
}

# ── Worker smoke tests ─────────────────────────────────────────────────
test_worker() {
    local name="$1"
    local port="$2"
    log "=== $name Smoke Tests ==="

    local requests
    requests=$(curl -sf "http://localhost:$port/metrics" 2>/dev/null | grep 'worker_requests_total' | head -1 || true)
    if [ -n "$requests" ]; then
        pass "$name: worker_requests_total found"
    else
        fail "${name}_metrics" "No worker_requests_total metric"
    fi
}

# ── Main ───────────────────────────────────────────────────────────────
main() {
    log "Starting smoke tests ($(date -Iseconds))"

    if [ "$SERVICE" = "all" ] || [ "$SERVICE" = "gateway" ]; then
        test_gateway
    fi

    if [ "$SERVICE" = "all" ] || [ "$SERVICE" = "orchestrator" ]; then
        test_orchestrator
    fi

    if [ "$SERVICE" = "all" ] || [ "$SERVICE" = "text" ]; then
        test_worker "text-worker-1" 8003
        test_worker "text-worker-2" 8004
    fi

    if [ "$SERVICE" = "all" ] || [ "$SERVICE" = "vision" ]; then
        test_worker "vision-worker-1" 8005
    fi

    if [ "$SERVICE" = "all" ] || [ "$SERVICE" = "audio" ]; then
        test_worker "audio-worker-1" 8006
    fi

    echo ""
    if [ $EXIT_CODE -eq 0 ]; then
        log "All smoke tests passed"
    else
        log "Some smoke tests failed:$FAILURES"
    fi

    exit $EXIT_CODE
}

main
