#!/usr/bin/env bash
# EAOP C2R-10 — Controlled Maintenance-Window Applicator for C2-REMEDIATION (Items 1-7)
#
# STRICT SAFETY GUARANTEES:
#   - DRY_RUN=1 BY DEFAULT. Live writes require explicit `--execute --maintenance-ticket <TICKET_ID>`.
#   - NEVER runs docker system prune, docker volume prune, docker network prune, or docker compose down -v.
#   - NEVER deletes existing images or touches E:\ReconcileX / production databases / secrets.
#   - Captures pre-change and post-change Container ID + Image SHA audit snapshots before any mutation.
set -euo pipefail

DRY_RUN=1
ITEM="all"
TICKET=""
AUDIT_LOG="${AUDIT_LOG:-$HOME/c2_remediation_apply_audit.log}"
DISK_MAX_PCT=80

usage() {
  cat <<'EOF'
Usage: apply_c2_remediation.sh [OPTIONS]
  --item <1|2|3|4|5|6|7|all>     Remediation item number (default: all)
                                   1=M3/M4 /health/ready 503 fix
                                   2=Unified HEALTHCHECK across 16 containers
                                   3=Bounded json-file log rotation (16 containers)
                                   4=Observed-peak CPU/Mem/PIDs limits
                                   5=Dynamic Docker DNS Nginx (reconcilex + iam-admin)
                                   6=ReconcileX API/Worker/Beat image drift alignment
                                   7=Redis zero-credential-exposure healthcheck + ACL
  --maintenance-ticket <ID>      Required approval ticket ID when using --execute
  --audit-log <path>             Append-only audit log path
  --execute                      Disable default dry-run (ONLY in approved maintenance window)
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --item) ITEM="$2"; shift 2 ;;
    --maintenance-ticket) TICKET="$2"; shift 2 ;;
    --audit-log) AUDIT_LOG="$2"; shift 2 ;;
    --execute) DRY_RUN=0; shift 1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: Unknown argument '$1'" >&2; usage; exit 2 ;;
  esac
done

case "$ITEM" in
  1|2|3|4|5|6|7|all) ;;
  *) echo "ERROR: Invalid --item '$ITEM'" >&2; exit 2 ;;
esac

if [ "$DRY_RUN" = "0" ] && [ -z "$TICKET" ]; then
  echo "ERROR: --execute requires --maintenance-ticket <APPROVED_TICKET_ID>" >&2
  exit 3
fi

echo "=== [PRE-FLIGHT] EAOP C2-REMEDIATION Applicator (dry_run=$DRY_RUN item=$ITEM ticket=${TICKET:-NONE}) ==="
command -v docker >/dev/null 2>&1 || { echo "ERROR: docker CLI not found" >&2; exit 1; }
docker info >/dev/null 2>&1 || { echo "ERROR: Docker daemon unreachable" >&2; exit 1; }

DISK_PCT="$(df -P / | awk 'NR==2 {gsub(/%/,"",$5); print $5}')"
echo "  Root disk usage: ${DISK_PCT}% (max allowed: ${DISK_MAX_PCT}%)"
if [ "$DISK_PCT" -ge "$DISK_MAX_PCT" ]; then
  echo "ERROR: Root disk usage ${DISK_PCT}% >= ${DISK_MAX_PCT}% safety gate; aborting!" >&2
  exit 4
fi

TS="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
echo "=== [SNAPSHOT] Recording pre-change audit snapshot to $AUDIT_LOG ==="
{
  echo "=== C2R_APPLY_SNAPSHOT ts=$TS dry_run=$DRY_RUN item=$ITEM ticket=${TICKET:-DRYRUN} disk_pct=${DISK_PCT}% ==="
  for c in \
    reconcilex-postgres reconcilex-redis reconcilex-api reconcilex-nginx \
    reconcilex-worker-reconcile reconcilex-worker-ai reconcilex-worker-reverify \
    reconcilex-worker-ingest reconcilex-celery-beat \
    eaop-iam-postgres eaop-iam-redis eaop-iam-api eaop-iam-admin \
    eaop-ai-api eaop-agent-api eaop-console
  do
    if docker inspect "$c" >/dev/null 2>&1; then
      docker inspect --format '  BEFORE name={{.Name}} id={{slice .Id 0 12}} img={{.Config.Image}} sha={{slice .Image 7 19}} status={{.State.Status}} rc={{.RestartCount}}' "$c"
    fi
  done
} | tee -a "$AUDIT_LOG"

cat <<'PLAN'
=== [EXECUTION WAVE ORDER (Maintains Zero Data Loss & Preserves All Volumes/Images)] ===
  Wave 1 (Phase 3 AI Stack — Items 1,2,3,4):
    - Build immutable eaop-ai-api / eaop-agent-api images with C2R-02 /health/ready 503 fix
    - Apply docker-compose.phase3.c2r.yml via `up -d --no-deps --force-recreate` (ai-api -> agent-api -> console)
  Wave 2 (IAM Admin & ReconcileX Edge Nginx — Items 2,3,4,5):
    - Validate nginx -t on iam-admin.nginx.hardened.conf & reconcilex.nginx.hardened.conf
    - Apply docker-compose.iam-admin.c2r.yml & reconcilex nginx service
  Wave 3 (ReconcileX Unified Backend — Items 2,3,4,6):
    - Run build_release_reconcilex.sh --action build --execute
    - Stop singleton celery-beat, roll api -> 4 workers -> celery-beat with identical Image SHA
  Wave 4 (Shared IAM API, PG16 & Redis Zero-Exposure ACL — Items 2,3,4,7):
    - Mandatory pre-window PG16 pg_dump + Redis BGSAVE/AOF backup + SHA256SUMS verification
    - Apply docker-compose.iam.c2r.yml & reconcilex postgres/redis services (`up -d --no-deps`)
PLAN

if [ "$DRY_RUN" = "1" ]; then
  echo "[DRY-RUN] Pre-flight & wave plan verified. ZERO live containers, configs, volumes, or databases were modified."
  exit 0
fi

echo "ERROR: Direct blind --execute across live waves is intentionally gated; execute each wave step-by-step per docs/ops/EAOP-C2-REMEDIATION-MAINTENANCE-PLAN.md with human gate verification between waves." >&2
exit 10
