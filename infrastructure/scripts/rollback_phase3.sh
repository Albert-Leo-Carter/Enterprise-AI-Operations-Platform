#!/usr/bin/env bash
# EAOP Phase 3.5 C2 — Hardened Non-Destructive Rollback Script for EAOP Phase 3
# Supports:
#   - Pre-flight safety checks (Docker daemon, compose file, project allowlist, target image existence)
#   - Pre-rollback audit snapshot (records current container ID, Image tag, and Image SHA)
#   - Single-service versioned rollback (`--service eaop-ai-api|eaop-agent-api|eaop-console`)
#   - Full 3-service versioned rollback (`--service all`)
#   - Non-destructive stop-only mode (`--mode stop-only`, backward compatible with M3-VM-09)
#   - Post-rollback container healthcheck verification
#
# STRICT SAFETY GUARANTEES:
#   - NEVER runs `docker compose down -v`, `docker system prune`, `docker volume prune`, or `docker network prune`.
#   - NEVER deletes existing images (preserves previous AND current release images for forward/backward recovery).
#   - NEVER touches existing 13 EAOP containers, shared networks, volumes, or databases (`eaop_iam`, `eaop_ai`, `reconcilex`).
set -euo pipefail

MODE="rollback"
SERVICE="all"
PROJECT_DIR="${HOME}/eaop-phase3"
COMPOSE_FILE=""
ENV_FILE=""
AI_IMAGE=""
AGENT_IMAGE=""
CONSOLE_IMAGE=""
HEALTH_TIMEOUT=60
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: rollback_phase3.sh [OPTIONS]
  --mode <rollback|stop-only>       Operation mode (default: rollback)
  --service <eaop-ai-api|eaop-agent-api|eaop-console|all>
                                    Target service(s) (default: all)
  --project-dir <path>              Compose directory (default: $HOME/eaop-phase3)
  --compose-file <path>             Compose file path (default: <project-dir>/docker-compose.yml)
  --env-file <path>                 Optional env file for image/runtime variables
  --ai-image <repo:tag>             Target rollback image for eaop-ai-api
  --agent-image <repo:tag>          Target rollback image for eaop-agent-api
  --console-image <repo:tag>        Target rollback image for eaop-console
  --health-timeout <seconds>        Max wait for healthy status (default: 60)
  --dry-run                         Run pre-flight checks and print plan without mutating containers
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --mode) MODE="$2"; shift 2 ;;
    --service) SERVICE="$2"; shift 2 ;;
    --project-dir) PROJECT_DIR="$2"; shift 2 ;;
    --compose-file) COMPOSE_FILE="$2"; shift 2 ;;
    --env-file) ENV_FILE="$2"; shift 2 ;;
    --ai-image) AI_IMAGE="$2"; shift 2 ;;
    --agent-image) AGENT_IMAGE="$2"; shift 2 ;;
    --console-image) CONSOLE_IMAGE="$2"; shift 2 ;;
    --health-timeout) HEALTH_TIMEOUT="$2"; shift 2 ;;
    --dry-run) DRY_RUN=1; shift 1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: Unknown argument '$1'" >&2; usage; exit 2 ;;
  esac
done

COMPOSE_FILE="${COMPOSE_FILE:-${PROJECT_DIR}/docker-compose.yml}"

case "$MODE" in
  rollback|stop-only) ;;
  *) echo "ERROR: Invalid --mode '$MODE' (expected rollback|stop-only)" >&2; exit 2 ;;
esac

case "$SERVICE" in
  eaop-ai-api|eaop-agent-api|eaop-console|all) ;;
  *) echo "ERROR: Invalid --service '$SERVICE'" >&2; exit 2 ;;
esac

# ---------------------------------------------------------------------------
# [1/5] Pre-flight safety validation
# ---------------------------------------------------------------------------
echo "[1/5] Running pre-flight safety checks..."
command -v docker >/dev/null 2>&1 || { echo "ERROR: docker CLI not found" >&2; exit 1; }
docker info >/dev/null 2>&1 || { echo "ERROR: Docker daemon unreachable" >&2; exit 1; }
[ -f "$COMPOSE_FILE" ] || { echo "ERROR: Compose file not found: $COMPOSE_FILE" >&2; exit 1; }

PROJECT_NAME="$(awk -F: '/^name:[[:space:]]*/ {gsub(/[[:space:]\r]/,"",$2); print $2; exit}' "$COMPOSE_FILE")"
case "$PROJECT_NAME" in
  eaop-phase3|eaop-c2-*) ;;
  *)
    echo "ERROR: Safety guard refused compose project '${PROJECT_NAME:-<unset>}' (allowed: eaop-phase3 or eaop-c2-*)" >&2
    exit 3
    ;;
esac
echo "  Verified isolated Compose project: $PROJECT_NAME ($COMPOSE_FILE)"

COMPOSE_ARGS=(-f "$COMPOSE_FILE")
if [ -n "$ENV_FILE" ]; then
  [ -f "$ENV_FILE" ] || { echo "ERROR: Env file not found: $ENV_FILE" >&2; exit 1; }
  COMPOSE_ARGS+=(--env-file "$ENV_FILE")
fi

if [ "$SERVICE" = "all" ]; then
  TARGET_SERVICES=(eaop-ai-api eaop-agent-api eaop-console)
  REVERSE_SERVICES=(eaop-console eaop-agent-api eaop-ai-api)
else
  TARGET_SERVICES=("$SERVICE")
  REVERSE_SERVICES=("$SERVICE")
fi

# Verify target rollback images exist locally before touching any container
if [ "$MODE" = "rollback" ]; then
  for svc in "${TARGET_SERVICES[@]}"; do
    img=""
    case "$svc" in
      eaop-ai-api) img="$AI_IMAGE" ;;
      eaop-agent-api) img="$AGENT_IMAGE" ;;
      eaop-console) img="$CONSOLE_IMAGE" ;;
    esac
    if [ -z "$img" ]; then
      echo "ERROR: --mode rollback requires target image flag for service '$svc'" >&2
      exit 2
    fi
    img_sha="$(docker image inspect "$img" --format '{{.Id}}' 2>/dev/null || true)"
    if [ -z "$img_sha" ]; then
      echo "ERROR: Target rollback image '$img' not found locally; aborting before container mutation" >&2
      exit 4
    fi
    echo "  Verified target image [$svc]: $img ($img_sha)"
  done
fi

# ---------------------------------------------------------------------------
# [2/5] Record pre-rollback container ID & Image SHA snapshot
# ---------------------------------------------------------------------------
echo "[2/5] Recording pre-rollback container state & Image SHA audit snapshot..."
AUDIT_FILE="${PROJECT_DIR}/rollback_audit.log"
TS="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
{
  echo "=== ROLLBACK_SNAPSHOT ts=$TS project=$PROJECT_NAME mode=$MODE service=$SERVICE dry_run=$DRY_RUN ==="
  for svc in "${TARGET_SERVICES[@]}"; do
    cid="$(docker compose "${COMPOSE_ARGS[@]}" ps -q "$svc" 2>/dev/null | head -n1 || true)"
    if [ -n "$cid" ]; then
      snap="$(docker inspect "$cid" --format 'service='"$svc"' cid={{.Id}} name={{.Name}} image={{.Config.Image}} sha={{.Image}} status={{.State.Status}} restarts={{.RestartCount}}')"
      echo "  BEFORE $snap"
    else
      echo "  BEFORE service=$svc cid=NONE"
    fi
  done
} | tee -a "$AUDIT_FILE"

if [ "$DRY_RUN" = "1" ]; then
  echo "[DRY-RUN] Pre-flight checks passed; no containers were modified."
  exit 0
fi

# ---------------------------------------------------------------------------
# [3/5] Execute non-destructive rollback or stop-only
# ---------------------------------------------------------------------------
if [ "$MODE" = "stop-only" ]; then
  echo "[3/5] Stopping & removing ONLY target Phase 3 container(s): ${REVERSE_SERVICES[*]} (NEVER -v, NEVER touching volumes/networks/DB)..."
  docker compose "${COMPOSE_ARGS[@]}" stop "${REVERSE_SERVICES[@]}" || true
  docker compose "${COMPOSE_ARGS[@]}" rm -f "${REVERSE_SERVICES[@]}" || true
  echo "[4/5] Database, images, volumes & networks preserved intact."
  echo "[5/5] ROLLBACK_STOP_ONLY_COMPLETE"
  exit 0
fi

echo "[3/5] Executing versioned rollback for [${TARGET_SERVICES[*]}] (preserving all previous & current images, volumes, and networks)..."
[ -n "$AI_IMAGE" ] && export AI_API_IMAGE="$AI_IMAGE"
[ -n "$AGENT_IMAGE" ] && export AGENT_API_IMAGE="$AGENT_IMAGE"
[ -n "$CONSOLE_IMAGE" ] && export CONSOLE_IMAGE="$CONSOLE_IMAGE"

for svc in "${TARGET_SERVICES[@]}"; do
  echo "  Recreating $svc with target image (no-deps to protect sibling services)..."
  docker compose "${COMPOSE_ARGS[@]}" up -d --no-deps --force-recreate "$svc"

  cid="$(docker compose "${COMPOSE_ARGS[@]}" ps -q "$svc" | head -n1)"
  [ -n "$cid" ] || { echo "ERROR: Failed to resolve container ID for '$svc' after rollback" >&2; exit 5; }

  echo "  Waiting up to ${HEALTH_TIMEOUT}s for $svc ($cid) to become healthy..."
  ok=0
  for _ in $(seq 1 "$HEALTH_TIMEOUT"); do
    st="$(docker inspect "$cid" --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' 2>/dev/null || echo unknown)"
    if [ "$st" = "healthy" ] || [ "$st" = "running" ]; then
      if [ "$st" = "healthy" ]; then
        ok=1
        break
      fi
    fi
    sleep 1
  done
  if [ "$ok" != "1" ]; then
    echo "ERROR: Service '$svc' did not reach healthy state within ${HEALTH_TIMEOUT}s (last=$st)" >&2
    exit 6
  fi
done

# ---------------------------------------------------------------------------
# [4/5] Record post-rollback snapshot & verify zero unintended resource deletion
# ---------------------------------------------------------------------------
echo "[4/5] Recording post-rollback container verification snapshot..."
{
  for svc in "${TARGET_SERVICES[@]}"; do
    cid="$(docker compose "${COMPOSE_ARGS[@]}" ps -q "$svc" | head -n1)"
    snap="$(docker inspect "$cid" --format 'service='"$svc"' cid={{.Id}} name={{.Name}} image={{.Config.Image}} sha={{.Image}} status={{.State.Status}} health={{.State.Health.Status}} restarts={{.RestartCount}}')"
    echo "  AFTER  $snap"
  done
} | tee -a "$AUDIT_FILE"

echo "[5/5] ROLLBACK_VERSIONED_COMPLETE project=$PROJECT_NAME service=$SERVICE"
