#!/usr/bin/env bash
set -euo pipefail

# healthcheck.sh — probe all services and report status
#
# Usage:
#   ./scripts/healthcheck.sh                        # check all services
#   ./scripts/healthcheck.sh orchestrator           # check one service
#   ./scripts/healthcheck.sh --json                 # JSON output

SERVICE="${1:-all}"
OUTPUT_JSON=false
if [ "$SERVICE" = "--json" ]; then
    OUTPUT_JSON=true
    SERVICE="all"
fi

COMPOSE_FILE="docker-compose.prod.yml"
EXIT_CODE=0

check_container() {
    local svc="$1"
    if docker ps --filter "name=$svc" --filter "status=running" --format '{{.Names}}' | grep -q "$svc"; then
        return 0
    fi
    return 1
}

check_http_endpoint() {
    local url="$1"
    curl -sf -o /dev/null "$url" 2>/dev/null
}

check_grpc_metrics() {
    local host="$1"
    local port="$2"
    curl -sf -o /dev/null "http://${host}:${port}/metrics" 2>/dev/null
}

print_result() {
    local svc="$1"
    local status="$2"
    local detail="$3"
    if $OUTPUT_JSON; then
        printf '{"service":"%s","status":"%s","detail":"%s"}\n' "$svc" "$status" "$detail"
    else
        if [ "$status" = "healthy" ]; then
            printf "  %-20s %s\n" "$svc" "HEALTHY"
        else
            printf "  %-20s %s (%s)\n" "$svc" "UNHEALTHY" "$detail"
            EXIT_CODE=1
        fi
    fi
}

check_single() {
    local svc="$1"
    if ! check_container "$svc"; then
        print_result "$svc" "unhealthy" "container not running"
        return
    fi

    case "$svc" in
        gateway)
            if check_http_endpoint "http://localhost:8000/health"; then
                print_result "$svc" "healthy" "HTTP 200"
            else
                print_result "$svc" "unhealthy" "/health unreachable"
            fi
            ;;
        orchestrator)
            if check_grpc_metrics "localhost" "8002"; then
                print_result "$svc" "healthy" "metrics endpoint"
            else
                print_result "$svc" "unhealthy" "metrics unreachable"
            fi
            ;;
        text-worker-1)
            check_grpc_metrics "localhost" "8003" && print_result "$svc" "healthy" "metrics endpoint" || print_result "$svc" "unhealthy" "metrics unreachable"
            ;;
        text-worker-2)
            check_grpc_metrics "localhost" "8004" && print_result "$svc" "healthy" "metrics endpoint" || print_result "$svc" "unhealthy" "metrics unreachable"
            ;;
        vision-worker-1)
            check_grpc_metrics "localhost" "8005" && print_result "$svc" "healthy" "metrics endpoint" || print_result "$svc" "unhealthy" "metrics unreachable"
            ;;
        audio-worker-1)
            check_grpc_metrics "localhost" "8006" && print_result "$svc" "healthy" "metrics endpoint" || print_result "$svc" "unhealthy" "metrics unreachable"
            ;;
        prometheus)
            check_http_endpoint "http://localhost:9090/-/healthy" && print_result "$svc" "healthy" "HTTP 200" || print_result "$svc" "unhealthy" "/-/healthy unreachable"
            ;;
        grafana)
            check_http_endpoint "http://localhost:3001/api/health" && print_result "$svc" "healthy" "HTTP 200" || print_result "$svc" "unhealthy" "/api/health unreachable"
            ;;
        jaeger)
            check_http_endpoint "http://localhost:16686" && print_result "$svc" "healthy" "HTTP 200" || print_result "$svc" "unhealthy" "UI unreachable"
            ;;
        alertmanager)
            check_http_endpoint "http://localhost:9093/-/healthy" && print_result "$svc" "healthy" "HTTP 200" || print_result "$svc" "unhealthy" "/-/healthy unreachable"
            ;;
        *)
            print_result "$svc" "healthy" "no custom check"
            ;;
    esac
}

# ── Main ────────────────────────────────────────────────────────────────
main() {
    if ! $OUTPUT_JSON; then
        echo "Health check report ($(date -Iseconds))"
        echo "=========================================="
    fi

    if [ "$SERVICE" = "all" ]; then
        for svc in jaeger prometheus alertmanager grafana orchestrator text-worker-1 text-worker-2 vision-worker-1 audio-worker-1 gateway; do
            check_single "$svc"
        done
    else
        check_single "$SERVICE"
    fi

    if ! $OUTPUT_JSON; then
        echo "=========================================="
        if [ $EXIT_CODE -eq 0 ]; then
            echo "All services healthy"
        else
            echo "Some services are unhealthy"
        fi
    fi

    exit $EXIT_CODE
}

main
