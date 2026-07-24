#!/usr/bin/env bash
set -euo pipefail

# rollback.sh — rollback a service to a previous version
#
# Usage:
#   ./scripts/rollback.sh <service>              # rollback to the immediately previous tag
#   ./scripts/rollback.sh <service> <tag>         # rollback to a specific tag
#   ./scripts/rollback.sh <service> --list        # show deployment history
#   ./scripts/rollback.sh all                     # rollback all services
#   ./scripts/rollback.sh all --list              # show history for all services

SERVICE="${1:?usage: rollback.sh <service> [tag|--list]}"
TAG="${2:-}"
COMPOSE_FILE="docker-compose.prod.yml"
ROLLBACK_DIR="/var/lib/deploy-rollback"
DEPLOY_LOG="/var/log/deployments.log"

log()  { echo "[$(date -Iseconds)] $*"; }
fail() { log "FATAL: $*"; exit 1; }

# ── Show deployment history ────────────────────────────────────────────
list_history() {
    local svc="$1"
    local history_file="$ROLLBACK_DIR/$svc.history"
    if [ -f "$history_file" ]; then
        echo "Deployment history for $svc:"
        awk '{print NR")", $0}' "$history_file"
    else
        echo "No deployment history for $svc"
    fi
}

# ── Get the previous tag (one before current) ──────────────────────────
get_previous_tag() {
    local svc="$1"
    local history_file="$ROLLBACK_DIR/$svc.history"
    if [ ! -f "$history_file" ]; then
        return 1
    fi
    local count
    count=$(wc -l < "$history_file")
    if [ "$count" -lt 2 ]; then
        return 1
    fi
    # The second-to-last line is the previous tag
    head -n $((count - 1)) "$history_file" | tail -n 1
}

# ── Rollback a single service ──────────────────────────────────────────
rollback_service() {
    local svc="$1"
    local target_tag="$2"

    if [ "$target_tag" = "--list" ]; then
        list_history "$svc"
        return 0
    fi

    if [ -z "$target_tag" ]; then
        target_tag=$(get_previous_tag "$svc") || fail "No previous deployment found for $svc"
        log "Auto-selected previous tag: $target_tag"
    fi

    log "Rolling back $svc to $target_tag"
    export IMAGE_TAG="$target_tag"

    # Pull the image if it's not local
    docker pull "$target_tag" 2>/dev/null || true

    docker compose -f "$COMPOSE_FILE" up -d --no-build "$svc" || fail "Rollback of $svc failed"
    log "Rollback of $svc to $target_tag completed"
}

# ── Main ───────────────────────────────────────────────────────────────
main() {
    if [ "$SERVICE" = "all" ]; then
        if [ "$TAG" = "--list" ]; then
            list_history orchestrator
            list_history text-worker-1
            list_history text-worker-2
            list_history vision-worker-1
            list_history audio-worker-1
            list_history gateway
        else
            for svc in orchestrator text-worker-1 text-worker-2 vision-worker-1 audio-worker-1 gateway; do
                local prev
                prev=$(get_previous_tag "$svc") && rollback_service "$svc" "$prev" || log "No rollback available for $svc"
            done
        fi
        return 0
    fi

    rollback_service "$SERVICE" "$TAG"
}

main
