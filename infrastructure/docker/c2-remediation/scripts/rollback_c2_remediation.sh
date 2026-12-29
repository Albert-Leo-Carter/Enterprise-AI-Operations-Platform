#!/usr/bin/env bash
# EAOP C2R-10 — Unified Non-Destructive Rollback Script (Dry-Run By Default)
# Supports ALL 7 required C2R-10 rollback capabilities:
#   1. Single-container rollback (`--scope container --compose-file <f> --service <svc> --image-var <VAR> --image <tag>`)
#   2. Single-service rollback (`--scope service ...`)
#   3. Full Phase 3 3-service rollback (`--scope phase3-all`)
#   4. Emergency stop-only for Phase 3 (`--scope phase3-stop-only`)
#   5. Original image retention (NEVER deletes previous or current images)
#   6. Data volume & DB protection (NEVER runs `down -v`, `volume rm`, `prune`, or `alembic downgrade`)
#   7. Append-only structured `rollback_audit.log` (Container ID, Image SHA, Health, RestartCount before & after)
set -euo pipefail

DRY_RUN=1
SCOPE="phase3-all"
COMPOSE_FILE=""
ENV_FILE=""
SERVICE=""
IMAGE_VAR=""
IMAGE_TAG=""
AI_IMAGE=""
AGENT_IMAGE=""
CONSOLE_IMAGE=""
AUDIT_LOG="${AUDIT_LOG:-$HOME/c2_remediation_rollback_audit.log}"
HEALTH_TIMEOUT=60

usage() {
  cat <<'EOF'
Usage: rollback_c2_remediation.sh [OPTIONS]
  --scope <container|service|phase3-all|phase3-stop-only>  Rollback scope (default: phase3-all)
  --compose-file <path>          Target Compose file (allowed projects: eaop-phase3|eaop-iam|eaop-iam-admin|reconcilex|eaop-c2*)
  --env-file <path>              Optional Compose env file
  --service <name>               Service name for container/service scope
  --image-var <ENV_NAME>         Compose image variable name (e.g. AI_API_IMAGE, RECONCILEX_BACKEND_IMAGE)
  --image <repo:tag>             Target known-good rollback image for container/service scope
  --ai-image <repo:tag>          Target image for eaop-ai-api (phase3-all)
  --agent-image <repo:tag>       Target image for eaop-agent-api (phase3-all)
  --console-image <repo:tag>     Target image for eaop-console (phase3-all)
  --audit-log <path>             Append-only rollback audit log
  --health-timeout <seconds>     Health wait timeout (default: 60)
  --execute                      Disable default DRY_RUN=1 and apply rollback
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --scope) SCOPE="$2"; shift 2 ;;
    --compose-file) COMPOSE_FILE="$2"; shift 2 ;;
    --env-file) ENV_FILE="$2"; shift 2 ;;
    --service) SERVICE="$2"; shift 2 ;;
    --image-var) IMAGE_VAR="$2"; shift 2 ;;
    --image) IMAGE_TAG="$2"; shift 2 ;;
    --ai-image) AI_IMAGE="$2"; shift 2 ;;
    --agent-image) AGENT_IMAGE="$2"; shift 2 ;;
    --console-image) CONSOLE_IMAGE="$2"; shift 2 ;;
    --audit-log) AUDIT_LOG="$2"; shift 2 ;;
    --health-timeout) HEALTH_TIMEOUT="$2"; shift 2 ;;
    --execute) DRY_RUN=0; shift 1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: Unknown argument '$1'" >&2; usage; exit 2 ;;
  esac
done

[ -n "$COMPOSE_FILE" ] && [ -f "$COMPOSE_FILE" ] || { echo "ERROR: Valid --compose-file is required" >&2; exit 2; }
command -v docker >/dev/null 2>&1 || { echo "ERROR: docker CLI not found" >&2; exit 1; }
docker info >/dev/null 2>&1 || { echo "ERROR: Docker daemon unreachable" >&2; exit 1; }

PROJECT_NAME="$(awk -F: '/^name:[[:space:]]*/ {gsub(/[[:space:]\r]/,"",$2); print $2; exit}' "$COMPOSE_FILE")"
case "$PROJECT_NAME" in
  eaop-phase3|eaop-iam|eaop-iam-admin|reconcilex|eaop-c2*) ;;
  *)
    echo "ERROR: Project allowlist rejected '${PROJECT_NAME:-<unset>}'" >&2
    exit 3
    ;;
esac

COMPOSE_ARGS=(-f "$COMPOSE_FILE")
if [ -n "$ENV_FILE" ]; then
  [ -f "$ENV_FILE" ] || { echo "ERROR: Env file not found: $ENV_FILE" >&2; exit 2; }
  COMPOSE_ARGS+=(--env-file "$ENV_FILE")
fi

TARGET_SERVICES=()
case "$SCOPE" in
  container|service)
    [ -n "$SERVICE" ] && [ -n "$IMAGE_VAR" ] && [ -n "$IMAGE_TAG" ] || {
      echo "ERROR: --scope $SCOPE requires --service, --image-var, and --image" >&2
      exit 2
    }
    case "$IMAGE_VAR" in
      AI_API_IMAGE|AGENT_API_IMAGE|CONSOLE_IMAGE|IAM_ADMIN_IMAGE|IAM_API_IMAGE|IAM_PG_IMAGE|IAM_REDIS_IMAGE|RECONCILEX_BACKEND_IMAGE|RECONCILEX_NGINX_IMAGE|RECONCILEX_PG_IMAGE|RECONCILEX_REDIS_IMAGE) ;;
      *)
        echo "ERROR: --image-var allowlist rejected '${IMAGE_VAR}'" >&2
        exit 3
        ;;
    esac
    docker image inspect "$IMAGE_TAG" >/dev/null 2>&1 || { echo "ERROR: Rollback image '$IMAGE_TAG' not found locally" >&2; exit 4; }
    TARGET_SERVICES=("$SERVICE")
    ;;
  phase3-all)
    [ -n "$AI_IMAGE" ] && [ -n "$AGENT_IMAGE" ] && [ -n "$CONSOLE_IMAGE" ] || {
      echo "ERROR: --scope phase3-all requires --ai-image, --agent-image, and --console-image" >&2
      exit 2
    }
    for img in "$AI_IMAGE" "$AGENT_IMAGE" "$CONSOLE_IMAGE"; do
      docker image inspect "$img" >/dev/null 2>&1 || { echo "ERROR: Rollback image '$img' not found locally" >&2; exit 4; }
    done
    TARGET_SERVICES=(eaop-ai-api eaop-agent-api eaop-console)
    ;;
  phase3-stop-only)
    TARGET_SERVICES=(eaop-console eaop-agent-api eaop-ai-api)
    ;;
  *)
    echo "ERROR: Invalid --scope '$SCOPE'" >&2
    exit 2
    ;;
esac

TS="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
{
  echo "=== C2R_ROLLBACK ts=$TS project=$PROJECT_NAME scope=$SCOPE dry_run=$DRY_RUN ==="
  for svc in "${TARGET_SERVICES[@]}"; do
    cid="$(docker compose "${COMPOSE_ARGS[@]}" ps -q "$svc" 2>/dev/null | head -n1 || true)"
    if [ -n "$cid" ]; then
      docker inspect "$cid" --format '  BEFORE svc='"$svc"' cid={{slice .Id 0 12}} name={{.Name}} img={{.Config.Image}} sha={{slice .Image 7 19}} status={{.State.Status}} health={{with index .State "Health"}}{{.Status}}{{else}}none{{end}} rc={{.RestartCount}}'
    else
      echo "  BEFORE svc=$svc cid=ABSENT"
    fi
  done
} | tee -a "$AUDIT_LOG"

if [ "$DRY_RUN" = "1" ]; then
  echo "[DRY-RUN] Pre-flight safety checks, project guard ($PROJECT_NAME), and target image existence PASSED. ZERO containers mutated."
  exit 0
fi

if [ "$SCOPE" = "phase3-stop-only" ]; then
  docker compose "${COMPOSE_ARGS[@]}" stop "${TARGET_SERVICES[@]}" || true
  docker compose "${COMPOSE_ARGS[@]}" rm -f "${TARGET_SERVICES[@]}" || true
  echo "  AFTER  mode=phase3-stop-only status=STOPPED_REMOVED volumes_preserved=YES images_preserved=YES" | tee -a "$AUDIT_LOG"
  echo "C2R_ROLLBACK_STOP_ONLY_COMPLETE"
  exit 0
fi

if [ "$SCOPE" = "container" ] || [ "$SCOPE" = "service" ]; then
  export "${IMAGE_VAR}=${IMAGE_TAG}"
else
  export AI_API_IMAGE="$AI_IMAGE"
  export AGENT_API_IMAGE="$AGENT_IMAGE"
  export CONSOLE_IMAGE="$CONSOLE_IMAGE"
fi

for svc in "${TARGET_SERVICES[@]}"; do
  docker compose "${COMPOSE_ARGS[@]}" up -d --no-deps --force-recreate "$svc"
  cid="$(docker compose "${COMPOSE_ARGS[@]}" ps -q "$svc" | head -n1)"
  [ -n "$cid" ] || { echo "ERROR: Could not resolve container ID for $svc" >&2; exit 5; }
  has_hc="$(docker inspect "$cid" --format '{{if .Config.Healthcheck}}yes{{else}}no{{end}}')"
  ok=0
  last_st="unknown"
  for _ in $(seq 1 "$HEALTH_TIMEOUT"); do
    if [ "$has_hc" = "yes" ]; then
      last_st="$(docker inspect "$cid" --format '{{with index .State "Health"}}{{.Status}}{{else}}starting{{end}}' 2>/dev/null || echo unknown)"
      [ "$last_st" = "healthy" ] && { ok=1; break; }
    else
      last_st="$(docker inspect "$cid" --format '{{.State.Status}}' 2>/dev/null || echo unknown)"
      [ "$last_st" = "running" ] && { ok=1; break; }
    fi
    sleep 1
  done
  if [ "$ok" != "1" ]; then
    echo "ERROR: Rollback target $svc failed readiness within ${HEALTH_TIMEOUT}s (last=$last_st)" >&2
    exit 6
  fi
done

{
  for svc in "${TARGET_SERVICES[@]}"; do
    cid="$(docker compose "${COMPOSE_ARGS[@]}" ps -q "$svc" | head -n1)"
    docker inspect "$cid" --format '  AFTER  svc='"$svc"' cid={{slice .Id 0 12}} name={{.Name}} img={{.Config.Image}} sha={{slice .Image 7 19}} status={{.State.Status}} health={{with index .State "Health"}}{{.Status}}{{else}}none{{end}} rc={{.RestartCount}}'
  done
} | tee -a "$AUDIT_LOG"

echo "C2R_ROLLBACK_COMPLETE project=$PROJECT_NAME scope=$SCOPE"
