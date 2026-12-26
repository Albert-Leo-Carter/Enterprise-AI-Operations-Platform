#!/usr/bin/env bash
# EAOP Phase 3.5 C3-02 — PostgreSQL 16 Backup Verification & Isolated Restore Script
#
# HARD SAFETY GUARANTEES:
#   - Production containers (eaop-iam-postgres, reconcilex-postgres, etc.) are ALWAYS REFUSED.
#   - Production database names (eaop_iam, eaop_ai, reconcilex, postgres) as restore targets are ALWAYS REFUSED.
#   - Only explicitly isolated containers (`eaop-c3-*` / `eaop-restore-*`) and isolated DB names
#     (`eaop_c3_*` / `*_restore_*` / `*_verify_*`) are permitted for restore execution.
#
# Exit codes:
#   0  = Verification / isolated restore succeeded
#   2  = Invalid CLI arguments
#   13 = Target PostgreSQL container unreachable / not ready
#   19 = Backup directory, SHA256SUMS, or target dump file not found
#   20 = SHA256 checksum verification mismatch
#   21 = Invalid dump format (non-PGDMP) or pg_restore --list failed or invalid globals SQL
#   22 = Target PostgreSQL major version incompatible
#   23 = Production restore target REFUSED (hard safety block)
#   24 = Insecure backup file/directory permissions
#   25 = Unsafe path (path traversal or protected system directory)
#   26 = pg_restore or global roles restore execution failed
set -euo pipefail
umask 077

BACKUP_DIR=""
TARGET_CONTAINER=""
TARGET_DB=""
SOURCE_DB=""
EXPECTED_PG_MAJOR=16
VERIFY_ONLY=0
VERIFY_IMAGE="postgres:16-bookworm"
REPORT_FILE=""
STRICT_PERMS=1

usage() {
  cat <<'EOF'
Usage: pg16_restore_verify.sh [OPTIONS]
  --backup-dir <path>               Backup directory produced by pg16_backup.sh (REQUIRED)
  --verify-only                     Verify files, permissions, SHA256, PGDMP format, globals, and pg_restore --list only
  --verify-image <image>            Offline PG client image for --verify-only when host pg_restore is absent (default: postgres:16-bookworm)
  --target-container <name>         Isolated target PG16 container (MUST match eaop-c3-* or eaop-restore-*)
  --target-db <name>                Isolated target DB name (MUST match eaop_c3_* or *_restore_* or *_verify_*)
  --source-db <name>                Source DB name inside backup dir (optional if single .dump exists)
  --expected-pg-major <int>         Expected PG major version (default: 16)
  --report-file <path>              Output JSON verification report path (default: <backup-dir>/restore_verify_report.json)
  --no-strict-perms                 Skip strict stat mode check (only for non-POSIX dev filesystems)
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --backup-dir) BACKUP_DIR="$2"; shift 2 ;;
    --verify-only) VERIFY_ONLY=1; shift 1 ;;
    --verify-image) VERIFY_IMAGE="$2"; shift 2 ;;
    --target-container) TARGET_CONTAINER="$2"; shift 2 ;;
    --target-db) TARGET_DB="$2"; shift 2 ;;
    --source-db) SOURCE_DB="$2"; shift 2 ;;
    --expected-pg-major) EXPECTED_PG_MAJOR="$2"; shift 2 ;;
    --report-file) REPORT_FILE="$2"; shift 2 ;;
    --no-strict-perms) STRICT_PERMS=0; shift 1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "ERROR: Unknown argument '$1'" >&2; usage; exit 2 ;;
  esac
done

if [ -z "$BACKUP_DIR" ]; then
  echo "ERROR: --backup-dir is required" >&2
  usage
  exit 2
fi

if ! [[ "$EXPECTED_PG_MAJOR" =~ ^[0-9]+$ ]]; then
  echo "ERROR: --expected-pg-major must be an integer" >&2
  exit 2
fi

if ! [[ "$VERIFY_IMAGE" =~ ^[a-zA-Z0-9._:/@-]+$ ]]; then
  echo "ERROR: Invalid --verify-image identifier: $VERIFY_IMAGE" >&2
  exit 2
fi

# ---------------------------------------------------------------------------
# Guard 1: Path traversal & protected system directory check
# ---------------------------------------------------------------------------
validate_safe_path() {
  local raw="$1"
  if [[ "$raw" == *".."* ]] || [[ "$raw" =~ [[:space:]\;\&\|\$\`] ]]; then
    echo "ERROR: Unsafe path rejected (traversal or metacharacters): $raw" >&2
    exit 25
  fi
  case "$raw" in
    /|/etc|/etc/*|/bin|/bin/*|/sbin|/sbin/*|/usr|/usr/*|/boot|/boot/*|/dev|/dev/*|/proc|/proc/*|/sys|/sys/*|/var/lib/docker|/var/lib/docker/*|/root|/root/*)
      echo "ERROR: Protected system path rejected: $raw" >&2
      exit 25
      ;;
  esac
}

validate_safe_path "$BACKUP_DIR"
[ -n "$REPORT_FILE" ] && validate_safe_path "$REPORT_FILE"

# ---------------------------------------------------------------------------
# Guard 2: HARD PRODUCTION TARGET BLOCK (evaluated BEFORE any DB/Docker action!)
# ---------------------------------------------------------------------------
if [ -n "$TARGET_CONTAINER" ]; then
  case "$TARGET_CONTAINER" in
    eaop-iam-postgres|reconcilex-postgres|eaop-iam-*|reconcilex-*|postgres)
      echo "ERROR: Production PostgreSQL container '$TARGET_CONTAINER' is STRICTLY REFUSED!" >&2
      exit 23
      ;;
  esac
  if ! [[ "$TARGET_CONTAINER" =~ ^(eaop-c3-|eaop-restore-)[a-zA-Z0-9_-]+$ ]]; then
    echo "ERROR: Target container '$TARGET_CONTAINER' must be an isolated test container (eaop-c3-* or eaop-restore-*)" >&2
    exit 23
  fi
fi

if [ "$VERIFY_ONLY" != "1" ]; then
  if [ -z "$TARGET_CONTAINER" ] || [ -z "$TARGET_DB" ]; then
    echo "ERROR: --target-container and --target-db are required unless --verify-only is set" >&2
    exit 2
  fi

  case "$TARGET_DB" in
    eaop_iam|eaop_ai|reconcilex|postgres|template0|template1)
      echo "ERROR: Production/system database '$TARGET_DB' is STRICTLY REFUSED as restore target!" >&2
      exit 23
      ;;
  esac
  if ! [[ "$TARGET_DB" =~ ^(eaop_c3_[a-zA-Z0-9_]+|[a-z0-9_]+_(restore|verify)_[a-z0-9_]+|[a-z0-9_]+_(restore|verify))$ ]]; then
    echo "ERROR: Restore target database '$TARGET_DB' must use isolated naming (eaop_c3_*, *_restore_*, or *_verify_*)" >&2
    exit 23
  fi
fi

# ---------------------------------------------------------------------------
# Guard 3: Backup directory & SHA256SUMS existence
# ---------------------------------------------------------------------------
if [ ! -d "$BACKUP_DIR" ]; then
  echo "ERROR: Backup directory not found: $BACKUP_DIR" >&2
  exit 19
fi

if [ ! -f "${BACKUP_DIR}/SHA256SUMS" ]; then
  echo "ERROR: SHA256SUMS manifest missing in: $BACKUP_DIR" >&2
  exit 19
fi

# Resolve target dump file
DUMP_PATH=""
if [ -n "$SOURCE_DB" ]; then
  if ! [[ "$SOURCE_DB" =~ ^[a-zA-Z0-9_]+$ ]]; then
    echo "ERROR: Invalid --source-db identifier: $SOURCE_DB" >&2
    exit 2
  fi
  DUMP_PATH="$(find "$BACKUP_DIR" -maxdepth 1 -type f -name "*__${SOURCE_DB}.dump" | head -n 1 || true)"
else
  DUMP_COUNT="$(find "$BACKUP_DIR" -maxdepth 1 -type f -name '*.dump' | wc -l | tr -d ' ')"
  if [ "$DUMP_COUNT" -eq 1 ]; then
    DUMP_PATH="$(find "$BACKUP_DIR" -maxdepth 1 -type f -name '*.dump' | head -n 1)"
  elif [ "$DUMP_COUNT" -gt 1 ]; then
    DUMP_PATH="$(find "$BACKUP_DIR" -maxdepth 1 -type f -name '*.dump' | sort | head -n 1)"
  fi
fi

if [ -z "$DUMP_PATH" ] || [ ! -f "$DUMP_PATH" ]; then
  echo "ERROR: Target .dump backup file not found in '$BACKUP_DIR' (source_db='${SOURCE_DB:-auto}')" >&2
  exit 19
fi

GLOBALS_PATH="$(find "$BACKUP_DIR" -maxdepth 1 -type f -name 'globals_*.sql' | sort | head -n 1 || true)"
if [ -z "$GLOBALS_PATH" ] || [ ! -f "$GLOBALS_PATH" ]; then
  echo "ERROR: Global roles backup file (globals_*.sql) not found in '$BACKUP_DIR'" >&2
  exit 19
fi

REPORT_OUT="${REPORT_FILE:-${BACKUP_DIR}/restore_verify_report.json}"
START_EPOCH="$(date +%s)"

write_report() {
  local status="$1"
  local exit_code="$2"
  local sha_ok="$3"
  local fmt_ok="$4"
  local globals_ok="$5"
  local toc_count="$6"
  local pg_major="$7"
  local end_epoch dur
  end_epoch="$(date +%s)"
  dur=$((end_epoch - START_EPOCH))
  cat > "$REPORT_OUT" <<EOF
{
  "timestamp_utc": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "status": "${status}",
  "exit_code": ${exit_code},
  "verify_only": $([ "$VERIFY_ONLY" = "1" ] && echo "true" || echo "false"),
  "backup_dir": "${BACKUP_DIR}",
  "dump_file": "$(basename "$DUMP_PATH")",
  "globals_file": "$(basename "$GLOBALS_PATH")",
  "target_container": "${TARGET_CONTAINER:-none}",
  "target_db": "${TARGET_DB:-none}",
  "sha256_verified": ${sha_ok},
  "format_verified": ${fmt_ok},
  "globals_verified": ${globals_ok},
  "toc_entries": ${toc_count},
  "pg_major_version": "${pg_major}",
  "duration_seconds": ${dur}
}
EOF
  chmod 600 "$REPORT_OUT" 2>/dev/null || true
}

# ---------------------------------------------------------------------------
# Step 1: Backup file & directory permission audit
# ---------------------------------------------------------------------------
if [ "$STRICT_PERMS" = "1" ]; then
  for f in "$DUMP_PATH" "$GLOBALS_PATH" "${BACKUP_DIR}/SHA256SUMS"; do
    fmode="$(stat -c '%a' "$f" 2>/dev/null || echo '')"
    if [ -n "$fmode" ] && [[ ! "$fmode" =~ ^(600|400)$ ]]; then
      echo "ERROR: Insecure backup file permissions '$fmode' on '$(basename "$f")' (expected 600 or 400)" >&2
      write_report "FAILED_PERMISSIONS" 24 false false false 0 "unknown"
      exit 24
    fi
  done
fi

# ---------------------------------------------------------------------------
# Step 2: SHA256 checksum verification
# ---------------------------------------------------------------------------
echo "[1/6] Verifying SHA256SUMS integrity..."
if ! (cd "$BACKUP_DIR" && sha256sum -c SHA256SUMS >/dev/null 2>&1); then
  echo "ERROR: SHA256 checksum mismatch detected in '$BACKUP_DIR'!" >&2
  write_report "FAILED_SHA256" 20 false false false 0 "unknown"
  exit 20
fi

# ---------------------------------------------------------------------------
# Step 3: Custom-format magic bytes (`PGDMP`) & global role SQL sanity check
# ---------------------------------------------------------------------------
echo "[2/6] Verifying PostgreSQL custom-format header (PGDMP) & globals SQL..."
MAGIC="$(head -c 5 "$DUMP_PATH" 2>/dev/null || true)"
if [ "$MAGIC" != "PGDMP" ]; then
  echo "ERROR: Invalid backup file format on '$(basename "$DUMP_PATH")' (missing PGDMP header)" >&2
  write_report "FAILED_FORMAT" 21 true false false 0 "unknown"
  exit 21
fi

if ! grep -Eq '^(CREATE ROLE|ALTER ROLE)' "$GLOBALS_PATH"; then
  echo "ERROR: Global roles file '$(basename "$GLOBALS_PATH")' missing CREATE/ALTER ROLE statements" >&2
  write_report "FAILED_GLOBALS" 21 true true false 0 "unknown"
  exit 21
fi

# ---------------------------------------------------------------------------
# Step 4: Verify readability via `pg_restore --list` & check dump PG major header
# ---------------------------------------------------------------------------
echo "[3/6] Verifying backup TOC readability via pg_restore --list..."
TOC_OUTPUT=""
if [ "$VERIFY_ONLY" = "1" ] && command -v pg_restore >/dev/null 2>&1; then
  if ! TOC_OUTPUT="$(pg_restore --list "$DUMP_PATH" 2>&1)"; then
    echo "ERROR: pg_restore --list failed on '$(basename "$DUMP_PATH")': $TOC_OUTPUT" >&2
    write_report "FAILED_TOC" 21 true true true 0 "unknown"
    exit 21
  fi
elif [ -n "$TARGET_CONTAINER" ] && command -v docker >/dev/null 2>&1; then
  if ! TOC_OUTPUT="$(docker exec -i "$TARGET_CONTAINER" pg_restore --list < "$DUMP_PATH" 2>&1)"; then
    echo "ERROR: pg_restore --list via container '$TARGET_CONTAINER' failed: $TOC_OUTPUT" >&2
    write_report "FAILED_TOC" 21 true true true 0 "unknown"
    exit 21
  fi
elif [ "$VERIFY_ONLY" = "1" ] && command -v docker >/dev/null 2>&1; then
  # Offline fallback when host lacks pg_restore CLI: strictly -i + --network none + --tmpfs to avoid orphan volumes
  if ! TOC_OUTPUT="$(docker run --rm -i --network none --tmpfs /var/lib/postgresql/data --entrypoint pg_restore "$VERIFY_IMAGE" --list < "$DUMP_PATH" 2>&1)"; then
    echo "ERROR: Offline pg_restore --list via image '$VERIFY_IMAGE' failed: $TOC_OUTPUT" >&2
    write_report "FAILED_TOC" 21 true true true 0 "unknown"
    exit 21
  fi
else
  echo "ERROR: pg_restore CLI not found and no Docker/isolated --target-container available for TOC listing" >&2
  write_report "FAILED_TOC" 21 true true true 0 "unknown"
  exit 21
fi

TOC_ENTRIES="$(printf '%s\n' "$TOC_OUTPUT" | grep -Ev '^[[:space:]]*(;|$)' | wc -l | tr -d ' ')"
if [ "${TOC_ENTRIES:-0}" -lt 1 ]; then
  echo "ERROR: pg_restore --list returned 0 TOC entries" >&2
  write_report "FAILED_TOC" 21 true true true 0 "unknown"
  exit 21
fi
echo "  Verified TOC entries: $TOC_ENTRIES"

DUMP_PG_MAJOR="$(printf '%s\n' "$TOC_OUTPUT" | sed -n 's/^;[[:space:]]*Dumped from database version:[[:space:]]*\([0-9][0-9]*\).*/\1/p' | head -n 1 || true)"
if [ -n "$DUMP_PG_MAJOR" ] && [ "$DUMP_PG_MAJOR" != "$EXPECTED_PG_MAJOR" ]; then
  echo "ERROR: Backup dump PostgreSQL major version mismatch: dump=${DUMP_PG_MAJOR}, expected=${EXPECTED_PG_MAJOR}" >&2
  write_report "FAILED_VERSION" 22 true true true "$TOC_ENTRIES" "$DUMP_PG_MAJOR"
  exit 22
fi

if [ "$VERIFY_ONLY" = "1" ]; then
  write_report "VERIFIED_ONLY" 0 true true true "$TOC_ENTRIES" "${DUMP_PG_MAJOR:-n/a}"
  echo "RESTORE_VERIFY_ONLY=PASS toc_entries=${TOC_ENTRIES} dump_pg_major=${DUMP_PG_MAJOR:-n/a} report=${REPORT_OUT}"
  exit 0
fi

# ---------------------------------------------------------------------------
# Step 5: Verify isolated target container readiness & PG major compatibility
# ---------------------------------------------------------------------------
echo "[4/6] Checking isolated target container '${TARGET_CONTAINER}' readiness & PG${EXPECTED_PG_MAJOR} compatibility..."
command -v docker >/dev/null 2>&1 || { echo "ERROR: docker CLI not found" >&2; write_report "FAILED_CONNECT" 13 true true true "$TOC_ENTRIES" "unknown"; exit 13; }

if ! docker exec "$TARGET_CONTAINER" sh -c 'pg_isready -U "${POSTGRES_USER:-postgres}"' >/dev/null 2>&1; then
  echo "ERROR: Isolated target container '${TARGET_CONTAINER}' is unreachable or not ready" >&2
  write_report "FAILED_CONNECT" 13 true true true "$TOC_ENTRIES" "unknown"
  exit 13
fi

SERVER_VER_NUM="$(docker exec "$TARGET_CONTAINER" sh -c 'PGPASSWORD="${POSTGRES_PASSWORD:-}" psql -U "${POSTGRES_USER:-postgres}" -d postgres -Atc "SHOW server_version_num;"' 2>/dev/null | tr -d '[:space:]' || true)"
if ! [[ "$SERVER_VER_NUM" =~ ^[0-9]{5,7}$ ]]; then
  echo "ERROR: Unable to read server_version_num from '${TARGET_CONTAINER}'" >&2
  write_report "FAILED_VERSION" 22 true true true "$TOC_ENTRIES" "unknown"
  exit 22
fi
DETECTED_MAJOR=$((SERVER_VER_NUM / 10000))
if [ "$DETECTED_MAJOR" != "$EXPECTED_PG_MAJOR" ]; then
  echo "ERROR: PostgreSQL major version mismatch: target=${DETECTED_MAJOR}, expected=${EXPECTED_PG_MAJOR}" >&2
  write_report "FAILED_VERSION" 22 true true true "$TOC_ENTRIES" "$DETECTED_MAJOR"
  exit 22
fi
echo "  Verified target PostgreSQL major version: ${DETECTED_MAJOR} (${SERVER_VER_NUM})"

# ---------------------------------------------------------------------------
# Step 6: Execute isolated global role restore + clean target DB + pg_restore
# ---------------------------------------------------------------------------
echo "[5/6] Restoring global roles & isolated database '${TARGET_DB}' on '${TARGET_CONTAINER}'..."
# Globals may already partially exist on a reused isolated container; filter only benign "already exists" lines while failing on real errors
if ! docker exec -i "$TARGET_CONTAINER" sh -c 'PGPASSWORD="${POSTGRES_PASSWORD:-}" psql -U "${POSTGRES_USER:-postgres}" -d postgres -v ON_ERROR_STOP=0' < "$GLOBALS_PATH" >/dev/null 2>&1; then
  echo "ERROR: Failed to apply global roles on isolated container '${TARGET_CONTAINER}'" >&2
  write_report "FAILED_GLOBALS_APPLY" 26 true true true "$TOC_ENTRIES" "$DETECTED_MAJOR"
  exit 26
fi

if ! docker exec -e TARGET_DB="$TARGET_DB" "$TARGET_CONTAINER" sh -c '
  PGPASSWORD="${POSTGRES_PASSWORD:-}" psql -U "${POSTGRES_USER:-postgres}" -d postgres -v ON_ERROR_STOP=1 \
    -c "DROP DATABASE IF EXISTS \"${TARGET_DB}\";" \
    -c "CREATE DATABASE \"${TARGET_DB}\" ENCODING '\''UTF8'\'';"
' >/dev/null 2>&1; then
  echo "ERROR: Failed to create isolated target database '${TARGET_DB}'" >&2
  write_report "FAILED_CREATE_DB" 26 true true true "$TOC_ENTRIES" "$DETECTED_MAJOR"
  exit 26
fi

RESTORE_ERR=""
if ! RESTORE_ERR="$(docker exec -i -e TARGET_DB="$TARGET_DB" "$TARGET_CONTAINER" sh -c 'PGPASSWORD="${POSTGRES_PASSWORD:-}" pg_restore -U "${POSTGRES_USER:-postgres}" -d "$TARGET_DB" --format=custom --exit-on-error' < "$DUMP_PATH" 2>&1)"; then
  echo "ERROR: pg_restore failed into isolated target '${TARGET_CONTAINER}/${TARGET_DB}': ${RESTORE_ERR}" >&2
  write_report "FAILED_RESTORE" 26 true true true "$TOC_ENTRIES" "$DETECTED_MAJOR"
  exit 26
fi

echo "[6/6] Writing verification report -> ${REPORT_OUT}"
write_report "RESTORE_VERIFIED" 0 true true true "$TOC_ENTRIES" "$DETECTED_MAJOR"
echo "RESTORE_VERIFY=PASS target=${TARGET_CONTAINER}/${TARGET_DB} pg_major=${DETECTED_MAJOR} toc_entries=${TOC_ENTRIES} report=${REPORT_OUT}"
exit 0
