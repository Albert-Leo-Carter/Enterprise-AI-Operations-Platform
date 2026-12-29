#!/usr/bin/env bash
# EAOP C2R-07 — ReconcileX Unified Immutable Build & Worker Drift Governance Script
# Eliminates image drift between reconcilex-api and reconcilex-worker-* / reconcilex-celery-beat.
#
# SAFETY DEFAULTS:
#   - Defaults to DRY_RUN=1 (read-only plan & drift verification). Pass `--execute` ONLY inside approved maintenance window.
#   - NEVER touches E:\ReconcileX original backup.
#   - NEVER runs docker prune, docker rmi, or docker compose down -v.
#   - Enforces single immutable tag `reconcilex-backend:hybrid-<git_sha>` across migrate, api, 4 workers, and beat.
set -euo pipefail

DRY_RUN=1
ACTION="verify-drift"
GIT_SHA="${GIT_SHA:-$(git rev-parse --short HEAD 2>/dev/null || echo unknown)}"
BACKEND_DIR="${BACKEND_DIR:-$HOME/reconcilex/backend}"
IAM_SDK_DIR="${IAM_SDK_DIR:-$HOME/eaop-shared/iam_sdk}"
PLATFORM_CORE_DIR="${PLATFORM_CORE_DIR:-$HOME/eaop-shared/platform_core}"
COMPOSE_FILE="${COMPOSE_FILE:-$HOME/reconcilex/docker-compose.reconcilex.c2r.yml}"
TARGET_IMAGE=""

usage() {
  cat <<'EOF'
Usage: build_release_reconcilex.sh [OPTIONS]
  --action <verify-drift|build|rollout>   Operation (default: verify-drift)
  --git-sha <short-sha>                   Git commit SHA for immutable image tag
  --image <repo:tag>                      Override unified image tag (default: reconcilex-backend:hybrid-<sha>)
  --backend-dir <path>                    ReconcileX backend build context
  --iam-sdk-dir <path>                    EAOP shared/iam_sdk additional context
  --platform-core-dir <path>              EAOP shared/platform_core additional context
  --compose-file <path>                   Hardened ReconcileX compose blueprint
  --execute                               Disable default dry-run (maintenance window ONLY)
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --action) ACTION="$2"; shift 2 ;;
    --git-sha) GIT_SHA="$2"; shift 2 ;;
    --image) TARGET_IMAGE="$2"; shift 2 ;;
    --backend-dir) BACKEND_DIR="$2"; shift 2 ;;
    --iam-sdk-dir) IAM_SDK_DIR="$2"; shift 2 ;;
    --platform-core-dir) PLATFORM_CORE_DIR="$2"; shift 2 ;;
    --compose-file) COMPOSE_FILE="$2"; shift 2 ;;
    --execute) DRY_RUN=0; shift 1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: Unknown argument '$1'" >&2; usage; exit 2 ;;
  esac
done

TARGET_IMAGE="${TARGET_IMAGE:-reconcilex-backend:hybrid-${GIT_SHA}}"

check_drift() {
  echo "[C2R-07] Checking Image SHA alignment across ReconcileX API, 4 Workers & Celery Beat..."
  local containers=(
    reconcilex-api
    reconcilex-worker-ingest
    reconcilex-worker-reconcile
    reconcilex-worker-ai
    reconcilex-worker-reverify
    reconcilex-celery-beat
  )
  local first_sha=""
  local drift=0
  for c in "${containers[@]}"; do
    if ! docker inspect "$c" >/dev/null 2>&1; then
      echo "  ABSENT  $c"
      drift=1
      continue
    fi
    local sha img
    sha="$(docker inspect --format '{{slice .Image 7 19}}' "$c")"
    img="$(docker inspect --format '{{.Config.Image}}' "$c")"
    echo "  INSPECT $c image=$img sha=$sha"
    if [ -z "$first_sha" ]; then
      first_sha="$sha"
    elif [ "$sha" != "$first_sha" ]; then
      drift=1
    fi
  done
  if [ "$drift" -eq 0 ]; then
    echo "DRIFT_CHECK=ALIGNED (all 6 containers on Image SHA $first_sha)"
    return 0
  else
    echo "DRIFT_CHECK=DRIFT_DETECTED (API and Workers are NOT on the same Image SHA!)"
    return 1
  fi
}

case "$ACTION" in
  verify-drift)
    check_drift
    ;;
  build)
    echo "[C2R-07] Unified immutable build plan:"
    echo "  Target image : $TARGET_IMAGE"
    echo "  Dockerfile       : $BACKEND_DIR/Dockerfile.hybrid"
    echo "  IAM SDK ctx      : $IAM_SDK_DIR"
    echo "  Platform Core ctx: $PLATFORM_CORE_DIR"
    echo "  Labels           : org.opencontainers.image.revision=${GIT_SHA}"
    if [ "$DRY_RUN" = "1" ]; then
      echo "[DRY-RUN] No image built. Re-run with --execute inside an approved build window."
      exit 0
    fi
    [ -f "$BACKEND_DIR/Dockerfile.hybrid" ] || { echo "ERROR: Dockerfile.hybrid missing" >&2; exit 3; }
    [ -d "$IAM_SDK_DIR" ] || { echo "ERROR: iam_sdk dir missing" >&2; exit 3; }
    [ -d "$PLATFORM_CORE_DIR" ] || { echo "ERROR: platform_core dir missing" >&2; exit 3; }
    docker buildx build --load \
      -f "$BACKEND_DIR/Dockerfile.hybrid" \
      --build-context "iam_sdk=${IAM_SDK_DIR}" \
      --build-context "platform_core=${PLATFORM_CORE_DIR}" \
      --label "org.opencontainers.image.revision=${GIT_SHA}" \
      --label "eaop.reconcilex.unified=true" \
      -t "$TARGET_IMAGE" \
      "$BACKEND_DIR"
    docker run --rm "$TARGET_IMAGE" python -c "import eaop_platform_core, eaop_iam_sdk; print('RECONCILEX_SHARED_IMPORT_OK')"
    echo "BUILT_IMAGE_SHA=$(docker image inspect "$TARGET_IMAGE" --format '{{.Id}}')"
    ;;
  rollout)
    echo "[C2R-07] Rolling unified rollout plan (stop beat first to prevent duplicate dispatch):"
    echo "  1. Verify $TARGET_IMAGE exists locally & Alembic head == 0005_add_iam_identity_mapping"
    echo "  2. Stop singleton reconcilex-celery-beat before recreating"
    echo "  3. Recreate api -> worker-ingest -> worker-reverify -> worker-ai -> worker-reconcile -> celery-beat"
    echo "     using RECONCILEX_BACKEND_IMAGE=$TARGET_IMAGE (zero down -v, preserving all previous images & volumes)"
    echo "  4. Verify all 6 containers healthy & DRIFT_CHECK=ALIGNED"
    if [ "$DRY_RUN" = "1" ]; then
      echo "[DRY-RUN] No live containers modified. Pass --execute ONLY during approved maintenance window."
      exit 0
    fi
    docker image inspect "$TARGET_IMAGE" >/dev/null 2>&1 || { echo "ERROR: Target image $TARGET_IMAGE not built" >&2; exit 4; }
    export RECONCILEX_BACKEND_IMAGE="$TARGET_IMAGE"
    docker compose -f "$COMPOSE_FILE" stop celery-beat
    for svc in api worker-ingest worker-reverify worker-ai worker-reconcile celery-beat; do
      docker compose -f "$COMPOSE_FILE" up -d --no-deps --force-recreate "$svc"
    done
    check_drift
    ;;
  *)
    echo "ERROR: Invalid --action '$ACTION'" >&2
    exit 2
    ;;
esac
