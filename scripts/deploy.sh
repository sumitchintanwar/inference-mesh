#!/usr/bin/env bash
set -euo pipefail

# deploy.sh — deploy a specific image tag with health checks and rollback on failure
#
# Usage:
#   ./scripts/deploy.sh <service> <image_tag>
#
# Examples:
#   ./scripts/deploy.sh orchestrator ghcr.io/your-username/orchestrator:v1.2.3
#   ./scripts/deploy.sh all ghcr.io/your-username/orchestrator:v1.2.3

SERVICE="${1:?usage: deploy.sh <service> <image_tag>}"
IMAGE_TAG="${2:?usage: deploy.sh <service> <image_tag>}"
COMPOSE_FILE="docker-compose.prod.yml"
DEPLOY_LOG="/var/log/deployments.log"
ROLLBACK_DIR="/var/lib/deploy-rollback"

mkdir -p "$(dirname "$DEPLOY_LOG")" "$ROLLBACK_DIR"

log()  { echo "[$(date -Iseconds)] $*" | tee -a "$DEPLOY_LOG"; }
fail() { log "FATAL: $*"; exit 1; }

# ── Record current state for rollback ──────────────────────────────────
record_state() {
    local service="$1"
    # Save the current image tag used by this service
    docker inspect --format '{{.Config.Image}}' "$service" 2>/dev/null > "$ROLLBACK_DIR/$service.previous" || true
}

# ── Pull image ─────────────────────────────────────────────────────────
pull_image() {
    log "Pulling image: $IMAGE_TAG"
    docker pull "$IMAGE_TAG" || fail "Failed to pull $IMAGE_TAG"
}

# ── Update compose file to use image instead of build ─────────────────
update_compose() {
    local service="$1"
    # Tag the compose override so the service uses the pre-built image
    export IMAGE_TAG
    docker compose -f "$COMPOSE_FILE" pull "$service" 2>/dev/null || true
}

# ── Deploy service ─────────────────────────────────────────────────────
deploy_service() {
    local service="$1"
    log "Deploying $service with $IMAGE_TAG"
    record_state "$service"
    export IMAGE_TAG
    docker compose -f "$COMPOSE_FILE" up -d --no-build "$service" || fail "Deploy of $service failed"
}

# ── Health check ───────────────────────────────────────────────────────
health_check() {
    local service="$1"
    local retries=12
    local wait=5

    log "Waiting for $service to become healthy"

    for i in $(seq 1 $retries); do
        # gRPC health check via container inspect or direct probe
        if docker ps --filter "name=$service" --filter "status=running" --format '{{.Names}}' | grep -q "$service"; then
            # Service is running. For gRPC services we probe the Prometheus metrics endpoint.
            local port
            port=$(docker port "$service" 2>/dev/null | grep -oP '\d+(?=->)' | head -1 || echo "")
            if [ -n "$port" ]; then
                if curl -sf "http://localhost:$port/metrics" > /dev/null 2>&1; then
                    log "Health check passed for $service (metrics endpoint)"
                    return 0
                fi
            fi
            # Fallback: just check the container is running for >5s
            local running_since
            running_since=$(docker inspect --format '{{.State.StartedAt}}' "$service" 2>/dev/null || echo "")
            if [ -n "$running_since" ]; then
                local started_epoch
                started_epoch=$(date -d "$running_since" +%s 2>/dev/null || echo "")
                local now_epoch
                now_epoch=$(date +%s)
                if [ -n "$started_epoch" ] && [ $((now_epoch - started_epoch)) -gt 5 ]; then
                    log "Health check passed for $service (container running)"
                    return 0
                fi
            fi
        fi
        log "  Health check $i/$retries for $service ... waiting ${wait}s"
        sleep "$wait"
    done

    return 1
}

# ── Smoke test ──────────────────────────────────────────────────────────
smoke_test() {
    local service="$1"
    log "Running smoke tests for $service"

    case "$service" in
        gateway)
            local status
            status=$(curl -so /dev/null -w '%{http_code}' http://localhost:8000/health 2>/dev/null || echo "000")
            if [ "$status" = "200" ]; then
                log "Smoke test passed for gateway (HTTP $status)"
                return 0
            fi
            log "Smoke test FAILED for gateway (HTTP $status)"
            return 1
            ;;
        orchestrator)
            # Orchestrator doesn't have an HTTP endpoint, check metrics
            if curl -sf http://localhost:8002/metrics > /dev/null 2>&1; then
                log "Smoke test passed for orchestrator (metrics endpoint)"
                return 0
            fi
            log "Smoke test FAILED for orchestrator"
            return 1
            ;;
        text-worker-1|text-worker-2|vision-worker-1|audio-worker-1)
            local metrics_port
            case "$service" in
                text-worker-1) metrics_port=8003 ;;
                text-worker-2) metrics_port=8004 ;;
                vision-worker-1) metrics_port=8005 ;;
                audio-worker-1) metrics_port=8006 ;;
            esac
            if curl -sf "http://localhost:$metrics_port/metrics" > /dev/null 2>&1; then
                log "Smoke test passed for $service (metrics endpoint)"
                return 0
            fi
            log "Smoke test FAILED for $service"
            return 1
            ;;
        *)
            log "No smoke test defined for $service, skipping"
            return 0
            ;;
    esac
}

# ── Record successful deployment ──────────────────────────────────────
record_deployment() {
    local service="$1"
    local tag="$2"
    local timestamp
    timestamp=$(date -Iseconds)
    echo "$timestamp $service $tag" >> "$DEPLOY_LOG"
    echo "$tag" > "$ROLLBACK_DIR/$service.current"
    # Rotate rollback log: keep last 5
    local rollback_log="$ROLLBACK_DIR/$service.history"
    echo "$tag" >> "$rollback_log"
    tail -n 5 "$rollback_log" > "${rollback_log}.tmp" && mv "${rollback_log}.tmp" "$rollback_log"
}

# ── Rollback on failure ───────────────────────────────────────────────
rollback() {
    local service="$1"
    log "ROLLBACK: Reverting $service"
    if [ -f "$ROLLBACK_DIR/$service.previous" ]; then
        local prev
        prev=$(cat "$ROLLBACK_DIR/$service.previous")
        if [ -n "$prev" ]; then
            log "Rolling back $service to $prev"
            export IMAGE_TAG="$prev"
            docker compose -f "$COMPOSE_FILE" up -d --no-build "$service" || log "Rollback failed for $service"
        fi
    fi
}

# ── Main ───────────────────────────────────────────────────────────────
main() {
    if [ "$SERVICE" = "all" ]; then
        for svc in orchestrator text-worker-1 text-worker-2 vision-worker-1 audio-worker-1 gateway; do
            main "$svc" "$IMAGE_TAG"
        done
        return 0
    fi

    pull_image
    deploy_service "$SERVICE"

    if health_check "$SERVICE"; then
        if smoke_test "$SERVICE"; then
            record_deployment "$SERVICE" "$IMAGE_TAG"
            log "Deployment of $SERVICE ($IMAGE_TAG) completed successfully"
        else
            log "Smoke test failed for $SERVICE, initiating rollback"
            rollback "$SERVICE"
            fail "Deployment of $SERVICE failed smoke test, rolled back"
        fi
    else
        log "Health check failed for $SERVICE, initiating rollback"
        rollback "$SERVICE"
        fail "Deployment of $SERVICE failed health check, rolled back"
    fi
}

main
