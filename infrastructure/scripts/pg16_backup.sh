#!/usr/bin/env bash
# EAOP Phase 3.5 C3-02 (QSR-W5 Hardened: C3-04 / COR-06) — Unified PostgreSQL 16 Backup Script
#
# Supported topology:
#   - eaop-iam-postgres   : eaop_iam, eaop_ai
#   - reconcilex-postgres : reconcilex
#   - Isolated mode       : eaop-c3-* / eaop-w5-* containers (databases: eaop_iam, eaop_ai, reconcilex, eaop_c3_*, eaop_w5_*)
#
# Exit codes:
#   0  = Success
#   2  = Invalid CLI arguments
#   10 = Insufficient disk space
#   11 = Unauthorized / unknown PostgreSQL instance (allowlist blocked)
#   12 = Invalid / disallowed database name for instance
#   13 = Database connectivity / readiness check failed
#   14 = pg_dumpall or pg_dump execution failed (or empty artifact)
#   15 = SHA256 generation or verification failed
#   16 = Backup static encryption (age/gpg) configuration or execution failed
#   24 = Insecure directory/file permissions
#   25 = Unsafe backup path (traversal or protected system directory)
set -euo pipefail
umask 077

MODE="isolated"
INSTANCE=""
DATABASE="all"
OUTPUT_DIR=""
MIN_FREE_MB=2048
RETENTION_DAYS=7
PRUNE_EXPIRED=0
INCLUDE_ROLE_PASSWORDS=0
CONFIRM_PROD_READ=0
DRY_RUN=0
STRICT_PERMS=1
ENCRYPT_MODE="auto"
ENCRYPT_RECIPIENT=""
ALLOW_UNENCRYPTED=0
GATEWAY_KEY_ID="${GATEWAY_ENCRYPTION_KEY_ID:-}"
KEEP_FAILED_DIR=0

usage() {
  cat <<'EOF'
Usage: pg16_backup.sh [OPTIONS]
  --mode <isolated|production>      Execution mode (default: isolated)
  --confirm-production-read         Required guard when --mode production is selected
  --instance <name|all>             Target PG16 container (isolated: eaop-c3-*/eaop-w5-*; prod: eaop-iam-postgres|reconcilex-postgres|all)
  --database <name|all>             Target database name or 'all' (default: all)
  --output-dir <path>               Backup root directory (REQUIRED; no '..' or system paths)
  --min-free-mb <int>               Minimum free disk space in MB (default: 2048)
  --retention-days <int>            Retention window in days for managed backups (default: 7)
  --prune-expired                   Enable pruning ONLY of script-managed (.eaop_managed_backup) expired backups
  --include-role-passwords          Include role password hashes in pg_dumpall (default: --no-role-passwords)
  --encrypt <auto|age|gpg|none>     Static encryption pipeline (default: auto -> age in production, none in isolated)
  --encrypt-recipient <id>          Recipient key for age (or EAOP_BACKUP_AGE_RECIPIENT) / gpg (or EAOP_BACKUP_GPG_RECIPIENT)
  --allow-unencrypted               Explicitly allow --encrypt none in production mode (for non-prod drills only)
  --gateway-key-id <id>             Non-secret GATEWAY_ENCRYPTION_KEY_ID custody reference recorded in manifest.json
  --keep-failed-dir                 Retain failed run directory for diagnostics (default: auto-reclaim on failure)
  --no-strict-perms                 Skip strict stat mode check (only for non-POSIX dev filesystems)
  --dry-run                         Validate guards, allowlist, encryption config, and disk space without executing dumps
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --mode) MODE="$2"; shift 2 ;;
    --confirm-production-read) CONFIRM_PROD_READ=1; shift 1 ;;
    --instance) INSTANCE="$2"; shift 2 ;;
    --database) DATABASE="$2"; shift 2 ;;
    --output-dir) OUTPUT_DIR="$2"; shift 2 ;;
    --min-free-mb) MIN_FREE_MB="$2"; shift 2 ;;
    --retention-days) RETENTION_DAYS="$2"; shift 2 ;;
    --prune-expired) PRUNE_EXPIRED=1; shift 1 ;;
    --include-role-passwords) INCLUDE_ROLE_PASSWORDS=1; shift 1 ;;
    --encrypt) ENCRYPT_MODE="$2"; shift 2 ;;
    --encrypt-recipient) ENCRYPT_RECIPIENT="$2"; shift 2 ;;
    --allow-unencrypted) ALLOW_UNENCRYPTED=1; shift 1 ;;
    --gateway-key-id) GATEWAY_KEY_ID="$2"; shift 2 ;;
    --keep-failed-dir) KEEP_FAILED_DIR=1; shift 1 ;;
    --no-strict-perms) STRICT_PERMS=0; shift 1 ;;
    --dry-run) DRY_RUN=1; shift 1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: Unknown argument '$1'" >&2; usage; exit 2 ;;
  esac
done

case "$MODE" in
  isolated|production) ;;
  *) echo "ERROR: Invalid --mode '$MODE' (expected isolated|production)" >&2; exit 2 ;;
esac

case "$ENCRYPT_MODE" in
  auto|age|gpg|none) ;;
  *) echo "ERROR: Invalid --encrypt '$ENCRYPT_MODE' (expected auto|age|gpg|none)" >&2; exit 2 ;;
esac

if [ "$MODE" = "production" ] && [ "$CONFIRM_PROD_READ" != "1" ]; then
  echo "ERROR: Production mode requires explicit --confirm-production-read authorization flag" >&2
  exit 11
fi

if [ -z "$INSTANCE" ] || [ -z "$OUTPUT_DIR" ]; then
  echo "ERROR: Both --instance and --output-dir are required" >&2
  usage
  exit 2
fi

if ! [[ "$MIN_FREE_MB" =~ ^[0-9]+$ ]] || ! [[ "$RETENTION_DAYS" =~ ^[0-9]+$ ]]; then
  echo "ERROR: --min-free-mb and --retention-days must be non-negative integers" >&2
  exit 2
fi

# ---------------------------------------------------------------------------
# Guard 1: Path traversal & protected system directory validation (realpath -m)
# ---------------------------------------------------------------------------
_check_protected_path() {
  local p="$1"
  case "$p" in
    /|/etc|/etc/*|/bin|/bin/*|/sbin|/sbin/*|/usr|/usr/*|/boot|/boot/*|/dev|/dev/*|/proc|/proc/*|/sys|/sys/*|/var/lib/docker|/var/lib/docker/*|/root|/root/*)
      echo "ERROR: Unsafe protected system directory rejected: $p" >&2
      exit 25
      ;;
  esac
}

validate_safe_path() {
  local raw="$1"
  if [[ "$raw" == *".."* ]] || [[ "$raw" =~ [[:space:]\;\&\|\$\`] ]]; then
    echo "ERROR: Unsafe backup path rejected (traversal or shell metacharacters): $raw" >&2
    exit 25
  fi
  _check_protected_path "$raw"
  if command -v realpath >/dev/null 2>&1; then
    local resolved
    resolved="$(realpath -m -- "$raw" 2>/dev/null || echo "$raw")"
    _check_protected_path "$resolved"
  fi
}

validate_safe_path "$OUTPUT_DIR"

# ---------------------------------------------------------------------------
# Guard 2: Instance & database allowlist validation
# ---------------------------------------------------------------------------
declare -a TARGET_PAIRS=()

resolve_targets() {
  if [ "$MODE" = "production" ]; then
    case "$INSTANCE" in
      eaop-iam-postgres)
        case "$DATABASE" in
          all)
            TARGET_PAIRS+=("eaop-iam-postgres:eaop_iam")
            TARGET_PAIRS+=("eaop-iam-postgres:eaop_ai")
            ;;
          eaop_iam|eaop_ai)
            TARGET_PAIRS+=("eaop-iam-postgres:${DATABASE}")
            ;;
          *)
            echo "ERROR: Database '$DATABASE' is NOT allowed on instance 'eaop-iam-postgres'" >&2
            exit 12
            ;;
        esac
        ;;
      reconcilex-postgres)
        case "$DATABASE" in
          all|reconcilex)
            TARGET_PAIRS+=("reconcilex-postgres:reconcilex")
            ;;
          *)
            echo "ERROR: Database '$DATABASE' is NOT allowed on instance 'reconcilex-postgres'" >&2
            exit 12
            ;;
        esac
        ;;
      all)
        case "$DATABASE" in
          all)
            TARGET_PAIRS+=("eaop-iam-postgres:eaop_iam")
            TARGET_PAIRS+=("eaop-iam-postgres:eaop_ai")
            TARGET_PAIRS+=("reconcilex-postgres:reconcilex")
            ;;
          eaop_iam|eaop_ai)
            TARGET_PAIRS+=("eaop-iam-postgres:${DATABASE}")
            ;;
          reconcilex)
            TARGET_PAIRS+=("reconcilex-postgres:reconcilex")
            ;;
          *)
            echo "ERROR: Database '$DATABASE' is NOT in EAOP 3-database allowlist" >&2
            exit 12
            ;;
        esac
        ;;
      *)
        echo "ERROR: Unauthorized production PostgreSQL instance '$INSTANCE' (allowlist: eaop-iam-postgres, reconcilex-postgres, all)" >&2
        exit 11
        ;;
    esac
  else
    # Isolated mode: ONLY allow eaop-c3-* or eaop-w5-* test instances, NEVER production containers!
    if ! [[ "$INSTANCE" =~ ^(eaop-c3-|eaop-w5-)[a-zA-Z0-9_-]+$ ]]; then
      echo "ERROR: Unauthorized isolated instance '$INSTANCE' (must match 'eaop-c3-*' or 'eaop-w5-*'; production containers are blocked in isolated mode)" >&2
      exit 11
    fi
    case "$DATABASE" in
      all)
        TARGET_PAIRS+=("${INSTANCE}:eaop_iam")
        TARGET_PAIRS+=("${INSTANCE}:eaop_ai")
        TARGET_PAIRS+=("${INSTANCE}:reconcilex")
        ;;
      eaop_iam|eaop_ai|reconcilex)
        TARGET_PAIRS+=("${INSTANCE}:${DATABASE}")
        ;;
      *)
        if [[ "$DATABASE" =~ ^(eaop_c3_|eaop_w5_)[a-zA-Z0-9_]+$ ]]; then
          TARGET_PAIRS+=("${INSTANCE}:${DATABASE}")
        else
          echo "ERROR: Invalid database name '$DATABASE' for isolated instance '$INSTANCE'" >&2
          exit 12
        fi
        ;;
    esac
  fi
}

resolve_targets

# ---------------------------------------------------------------------------
# Guard 2b: Static encryption configuration validation (C3-04 / COR-06)
# ---------------------------------------------------------------------------
if [ "$ENCRYPT_MODE" = "auto" ]; then
  if [ "$MODE" = "production" ]; then
    ENCRYPT_MODE="age"
  else
    ENCRYPT_MODE="none"
  fi
fi

if [ "$MODE" = "production" ] && [ "$ENCRYPT_MODE" = "none" ] && [ "$ALLOW_UNENCRYPTED" != "1" ]; then
  echo "ERROR: Production backup requires static encryption (--encrypt age|gpg) unless --allow-unencrypted is explicitly passed" >&2
  exit 16
fi

if [ "$ENCRYPT_MODE" = "age" ]; then
  ENCRYPT_RECIPIENT="${ENCRYPT_RECIPIENT:-${EAOP_BACKUP_AGE_RECIPIENT:-}}"
  if [ -z "$ENCRYPT_RECIPIENT" ]; then
    echo "ERROR: --encrypt age requires --encrypt-recipient or EAOP_BACKUP_AGE_RECIPIENT" >&2
    exit 16
  fi
  if [ "$DRY_RUN" != "1" ] && ! command -v age >/dev/null 2>&1; then
    echo "ERROR: 'age' encryption CLI not found in PATH" >&2
    exit 16
  fi
elif [ "$ENCRYPT_MODE" = "gpg" ]; then
  ENCRYPT_RECIPIENT="${ENCRYPT_RECIPIENT:-${EAOP_BACKUP_GPG_RECIPIENT:-}}"
  if [ -z "$ENCRYPT_RECIPIENT" ]; then
    echo "ERROR: --encrypt gpg requires --encrypt-recipient or EAOP_BACKUP_GPG_RECIPIENT" >&2
    exit 16
  fi
  if [ "$DRY_RUN" != "1" ] && ! command -v gpg >/dev/null 2>&1; then
    echo "ERROR: 'gpg' encryption CLI not found in PATH" >&2
    exit 16
  fi
fi

# ---------------------------------------------------------------------------
# Guard 3: Output directory permission audit BEFORE any chmod (fixes C3-04 / COR-06)
# ---------------------------------------------------------------------------
if [ -e "$OUTPUT_DIR" ] && [ ! -d "$OUTPUT_DIR" ]; then
  echo "ERROR: --output-dir exists and is not a directory: $OUTPUT_DIR" >&2
  exit 25
fi

if [ -d "$OUTPUT_DIR" ]; then
  # Audit EXISTING directory permissions BEFORE creating/mutating anything!
  if [ "$STRICT_PERMS" = "1" ]; then
    DIR_MODE="$(stat -c '%a' "$OUTPUT_DIR" 2>/dev/null || echo '')"
    if [ -n "$DIR_MODE" ] && [[ ! "$DIR_MODE" =~ ^700$ ]]; then
      echo "ERROR: Insecure backup root permissions '$DIR_MODE' on existing '$OUTPUT_DIR' (expected 700)" >&2
      exit 24
    fi
  fi
elif [ "$DRY_RUN" != "1" ]; then
  mkdir -m 700 -p "$OUTPUT_DIR"
  if [ "$STRICT_PERMS" = "1" ]; then
    DIR_MODE="$(stat -c '%a' "$OUTPUT_DIR" 2>/dev/null || echo '')"
    if [ -n "$DIR_MODE" ] && [[ ! "$DIR_MODE" =~ ^700$ ]]; then
      echo "ERROR: Insecure backup root permissions '$DIR_MODE' on '$OUTPUT_DIR' (expected 700)" >&2
      exit 24
    fi
  fi
fi

CHECK_DF_DIR="$OUTPUT_DIR"
if [ ! -d "$CHECK_DF_DIR" ]; then
  CHECK_DF_DIR="$(dirname "$OUTPUT_DIR")"
  [ -d "$CHECK_DF_DIR" ] || CHECK_DF_DIR="."
fi

FREE_MB="$(df -Pm "$CHECK_DF_DIR" | awk 'NR==2 {print $4}')"
if ! [[ "$FREE_MB" =~ ^[0-9]+$ ]]; then
  echo "ERROR: Unable to determine available disk space for '$CHECK_DF_DIR'" >&2
  exit 10
fi
if [ "$FREE_MB" -lt "$MIN_FREE_MB" ]; then
  echo "ERROR: Insufficient disk space on '$CHECK_DF_DIR': free=${FREE_MB}MB < required=${MIN_FREE_MB}MB" >&2
  exit 10
fi

# Collect unique target instances preserving order
declare -a UNIQUE_INSTANCES=()
for pair in "${TARGET_PAIRS[@]}"; do
  inst="${pair%%:*}"
  seen=0
  for existing in "${UNIQUE_INSTANCES[@]:-}"; do
    if [ "$existing" = "$inst" ]; then
      seen=1
      break
    fi
  done
  [ "$seen" = "0" ] && UNIQUE_INSTANCES+=("$inst")
done

TS="$(date -u +%Y%m%dT%H%M%SZ)"

if [ "$DRY_RUN" = "1" ]; then
  echo "DRY_RUN=PASS mode=$MODE encrypt=$ENCRYPT_MODE free_mb=$FREE_MB min_free_mb=$MIN_FREE_MB instances=${UNIQUE_INSTANCES[*]} targets=${TARGET_PAIRS[*]} output_dir=$OUTPUT_DIR retention_days=$RETENTION_DAYS prune_expired=$PRUNE_EXPIRED"
  exit 0
fi

# ---------------------------------------------------------------------------
# Guard 4: Unique backup run directory with automatic failed-dir reclamation
# ---------------------------------------------------------------------------
RUN_DIR="${OUTPUT_DIR}/pg16_backup_${MODE}_${TS}_$$"
SEQ=1
while [ -e "$RUN_DIR" ]; do
  RUN_DIR="${OUTPUT_DIR}/pg16_backup_${MODE}_${TS}_$$_${SEQ}"
  SEQ=$((SEQ + 1))
done
mkdir -m 700 -p "$RUN_DIR"

LOG_FILE="${RUN_DIR}/backup.log"
MANIFEST_FILE="${RUN_DIR}/manifest.json"
touch "$LOG_FILE"
chmod 600 "$LOG_FILE" 2>/dev/null || true

log() {
  local msg="[$(date -u +%Y-%m-%dT%H:%M:%SZ)] $*"
  echo "$msg" | tee -a "$LOG_FILE"
}

json_escape() {
  local s="$1"
  s="${s//\\/\\\\}"
  s="${s//\"/\\\"}"
  printf '%s' "$s"
}

START_EPOCH="$(date +%s)"
PG_VERSIONS_CSV=""
TOTAL_ARTIFACT_BYTES=0
log "START pg16_backup mode=${MODE} encrypt=${ENCRYPT_MODE} instances=${UNIQUE_INSTANCES[*]} targets=${TARGET_PAIRS[*]} free_mb=${FREE_MB}"

write_manifest() {
  local status="$1"
  local exit_code="$2"
  local end_epoch dur enc_enabled key_custody_ok
  end_epoch="$(date +%s)"
  dur=$((end_epoch - START_EPOCH))
  enc_enabled=$([ "$ENCRYPT_MODE" != "none" ] && echo "true" || echo "false")
  key_custody_ok=$([ -n "$GATEWAY_KEY_ID" ] && echo "true" || echo "false")
  cat > "$MANIFEST_FILE" <<EOF
{
  "timestamp_utc": "${TS}",
  "mode": "${MODE}",
  "status": "${status}",
  "exit_code": ${exit_code},
  "duration_seconds": ${dur},
  "free_mb_at_start": ${FREE_MB},
  "backup_dir": "$(json_escape "$RUN_DIR")",
  "instances": "$(printf '%s,' "${UNIQUE_INSTANCES[@]}" | sed 's/,$//')",
  "targets": "$(printf '%s,' "${TARGET_PAIRS[@]}" | sed 's/,$//')",
  "pg_versions": "$(json_escape "${PG_VERSIONS_CSV:-unknown}")",
  "total_artifact_bytes": ${TOTAL_ARTIFACT_BYTES},
  "role_passwords_included": $([ "$INCLUDE_ROLE_PASSWORDS" = "1" ] && echo "true" || echo "false"),
  "encryption": {
    "enabled": ${enc_enabled},
    "tool": "${ENCRYPT_MODE}",
    "plaintext_retained": false
  },
  "gateway_encryption_key_custody": {
    "gateway_encryption_key_id": "$(json_escape "${GATEWAY_KEY_ID:-unset}")",
    "custody_metadata_recorded": ${key_custody_ok},
    "key_material_stored_in_backup": false
  }
}
EOF
  chmod 600 "$MANIFEST_FILE" 2>/dev/null || true
}

fail_and_reclaim() {
  local code="$1"
  local reason="$2"
  log "ERROR: ${reason}"
  if [ "$KEEP_FAILED_DIR" = "1" ]; then
    write_manifest "FAILED" "$code"
  else
    rm -rf "$RUN_DIR"
  fi
  exit "$code"
}

encrypt_artifact_if_enabled() {
  local plain_path="$1"
  if [ "$ENCRYPT_MODE" = "none" ]; then
    printf '%s' "$plain_path"
    return 0
  fi

  local enc_path=""
  if [ "$ENCRYPT_MODE" = "age" ]; then
    enc_path="${plain_path}.age"
    if ! age -r "$ENCRYPT_RECIPIENT" -o "$enc_path" "$plain_path" >> "$LOG_FILE" 2>&1; then
      rm -f "$enc_path" "$plain_path"
      return 1
    fi
  elif [ "$ENCRYPT_MODE" = "gpg" ]; then
    enc_path="${plain_path}.gpg"
    if ! gpg --batch --yes --trust-model always -e -r "$ENCRYPT_RECIPIENT" -o "$enc_path" "$plain_path" >> "$LOG_FILE" 2>&1; then
      rm -f "$enc_path" "$plain_path"
      return 1
    fi
  fi

  if [ ! -s "$enc_path" ]; then
    rm -f "$enc_path" "$plain_path"
    return 1
  fi
  chmod 600 "$enc_path" 2>/dev/null || true
  rm -f "$plain_path"
  printf '%s' "$enc_path"
}

# ---------------------------------------------------------------------------
# Step 1: Verify connectivity, readiness & PostgreSQL version on every target instance
# ---------------------------------------------------------------------------
command -v docker >/dev/null 2>&1 || fail_and_reclaim 13 "docker CLI not found"

for inst in "${UNIQUE_INSTANCES[@]}"; do
  log "Checking PostgreSQL readiness on instance '${inst}'..."
  if ! docker exec "$inst" sh -c 'pg_isready -U "${POSTGRES_USER:-postgres}"' >> "$LOG_FILE" 2>&1; then
    fail_and_reclaim 13 "Database connectivity/readiness failed for instance '${inst}'"
  fi
  inst_ver="$(docker exec "$inst" sh -c 'PGPASSWORD="${POSTGRES_PASSWORD:-}" psql -U "${POSTGRES_USER:-postgres}" -d postgres -Atc "SHOW server_version;"' 2>/dev/null | head -n 1 | tr -d '\r\n"' || true)"
  [ -n "$inst_ver" ] || inst_ver="unknown"
  PG_VERSIONS_CSV="${PG_VERSIONS_CSV:+${PG_VERSIONS_CSV},}${inst}=${inst_ver}"
  log "Instance '${inst}' PostgreSQL version: ${inst_ver}"
done

# ---------------------------------------------------------------------------
# Step 2: Export global roles per instance (pg_dumpall --globals-only)
# ---------------------------------------------------------------------------
declare -a ARTIFACTS=()
GLOBALS_FLAGS="--globals-only"
if [ "$INCLUDE_ROLE_PASSWORDS" != "1" ]; then
  GLOBALS_FLAGS="--globals-only --no-role-passwords"
fi

for inst in "${UNIQUE_INSTANCES[@]}"; do
  glob_file="globals_${inst}.sql"
  glob_path="${RUN_DIR}/${glob_file}"
  log "Exporting global roles from '${inst}' -> ${glob_file} (${GLOBALS_FLAGS})..."
  if ! docker exec -e GLOBALS_FLAGS="$GLOBALS_FLAGS" "$inst" sh -c 'PGPASSWORD="${POSTGRES_PASSWORD:-}" pg_dumpall -U "${POSTGRES_USER:-postgres}" ${GLOBALS_FLAGS}' > "$glob_path" 2>> "$LOG_FILE"; then
    rm -f "$glob_path"
    fail_and_reclaim 14 "pg_dumpall failed for instance '${inst}'"
  fi
  if [ ! -s "$glob_path" ]; then
    fail_and_reclaim 14 "Empty global roles dump for instance '${inst}'"
  fi
  chmod 600 "$glob_path" 2>/dev/null || true
  if ! final_glob_path="$(encrypt_artifact_if_enabled "$glob_path")"; then
    fail_and_reclaim 16 "Static encryption (${ENCRYPT_MODE}) failed for '${glob_file}'"
  fi
  final_glob_file="$(basename "$final_glob_path")"
  ARTIFACTS+=("$final_glob_file")
  glob_bytes="$(wc -c < "$final_glob_path" | tr -d ' ')"
  TOTAL_ARTIFACT_BYTES=$((TOTAL_ARTIFACT_BYTES + glob_bytes))
  log "OK global roles '${final_glob_file}' bytes=${glob_bytes} encrypt=${ENCRYPT_MODE}"
done

# ---------------------------------------------------------------------------
# Step 3: Export each database independently using pg_dump -Fc
# ---------------------------------------------------------------------------
for pair in "${TARGET_PAIRS[@]}"; do
  inst="${pair%%:*}"
  db="${pair#*:}"
  dump_file="${inst}__${db}.dump"
  dump_path="${RUN_DIR}/${dump_file}"
  log "Dumping database '${db}' from instance '${inst}' -> ${dump_file} (pg_dump -Fc -Z 6)..."
  if ! docker exec -e TARGET_DB="$db" "$inst" sh -c 'PGPASSWORD="${POSTGRES_PASSWORD:-}" pg_dump -U "${POSTGRES_USER:-postgres}" -d "$TARGET_DB" --format=custom --compress=6 --encoding=UTF8 --no-sync' > "$dump_path" 2>> "$LOG_FILE"; then
    rm -f "$dump_path"
    fail_and_reclaim 14 "pg_dump failed for '${inst}/${db}'"
  fi
  if [ ! -s "$dump_path" ]; then
    fail_and_reclaim 14 "Empty dump produced for '${inst}/${db}'"
  fi
  chmod 600 "$dump_path" 2>/dev/null || true
  if ! final_dump_path="$(encrypt_artifact_if_enabled "$dump_path")"; then
    fail_and_reclaim 16 "Static encryption (${ENCRYPT_MODE}) failed for '${dump_file}'"
  fi
  final_dump_file="$(basename "$final_dump_path")"
  ARTIFACTS+=("$final_dump_file")
  dump_bytes="$(wc -c < "$final_dump_path" | tr -d ' ')"
  TOTAL_ARTIFACT_BYTES=$((TOTAL_ARTIFACT_BYTES + dump_bytes))
  log "OK dump '${final_dump_file}' bytes=${dump_bytes} encrypt=${ENCRYPT_MODE}"
done

# ---------------------------------------------------------------------------
# Step 4: Generate and self-verify SHA256SUMS + managed marker
# ---------------------------------------------------------------------------
log "Generating SHA256SUMS for ${#ARTIFACTS[@]} artifact(s)..."
if ! (cd "$RUN_DIR" && sha256sum "${ARTIFACTS[@]}" > SHA256SUMS && sha256sum -c SHA256SUMS >> "$LOG_FILE" 2>&1); then
  fail_and_reclaim 15 "SHA256 generation or self-verification failed"
fi
chmod 600 "${RUN_DIR}/SHA256SUMS" 2>/dev/null || true

printf 'managed_by=eaop_pg16_backup\ncreated_utc=%s\nmode=%s\nencrypt=%s\n' "$TS" "$MODE" "$ENCRYPT_MODE" > "${RUN_DIR}/.eaop_managed_backup"
chmod 600 "${RUN_DIR}/.eaop_managed_backup" 2>/dev/null || true

# ---------------------------------------------------------------------------
# Step 5: Retention policy evaluation (NEVER deletes unmanaged/historical backups!)
# ---------------------------------------------------------------------------
EXPIRED_COUNT=0
PRUNED_COUNT=0
if [ "$RETENTION_DAYS" -gt 0 ]; then
  while IFS= read -r candidate; do
    [ -z "$candidate" ] && continue
    [ "$candidate" = "$RUN_DIR" ] && continue
    if [ ! -f "${candidate}/.eaop_managed_backup" ]; then
      continue
    fi
    EXPIRED_COUNT=$((EXPIRED_COUNT + 1))
    if [ "$PRUNE_EXPIRED" = "1" ]; then
      rm -rf "$candidate"
      PRUNED_COUNT=$((PRUNED_COUNT + 1))
      log "PRUNED managed expired backup: $(basename "$candidate")"
    else
      log "RETENTION_CANDIDATE (not deleted; pass --prune-expired to remove): $(basename "$candidate")"
    fi
  done < <(find "$OUTPUT_DIR" -mindepth 1 -maxdepth 1 -type d -name 'pg16_backup_*' -mtime "+${RETENTION_DAYS}" 2>/dev/null || true)
fi

write_manifest "SUCCESS" 0
log "BACKUP_COMPLETE run_dir=${RUN_DIR} artifacts=${#ARTIFACTS[@]} encrypt=${ENCRYPT_MODE} expired_candidates=${EXPIRED_COUNT} pruned=${PRUNED_COUNT}"
echo "BACKUP_DIR=${RUN_DIR}"
exit 0
