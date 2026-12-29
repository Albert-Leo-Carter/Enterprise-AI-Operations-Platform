#!/usr/bin/env bash
# EAOP Phase 3.5 C3-02 (QSR-W5 Hardened: C3-01 & C3-02) — PostgreSQL 16 Backup Verification & Isolated Restore Script
#
# HARD SAFETY GUARANTEES:
#   - Production containers (eaop-iam-postgres, reconcilex-postgres, etc.) are ALWAYS REFUSED.
#   - Production database names (eaop_iam, eaop_ai, reconcilex, postgres) as restore targets are ALWAYS REFUSED.
#   - Only explicitly isolated containers (`eaop-c3-*` / `eaop-restore-*` / `eaop-w5-*`) and isolated DB names
#     (`eaop_c3_*` / `*_restore_*` / `*_verify_*`) are permitted for restore execution.
#
# Exit codes:
#   0  = Verification / isolated restore succeeded
#   2  = Invalid CLI arguments (including multi-DB restore without --source-db)
#   13 = Target PostgreSQL container unreachable / not ready
#   19 = Backup directory, SHA256SUMS, target dump file, or matching globals_<inst>.sql not found
#   20 = SHA256 checksum verification mismatch
#   21 = Invalid dump format (non-PGDMP) or pg_restore --list failed or invalid globals SQL
#   22 = Target PostgreSQL major version incompatible
#   23 = Production restore target REFUSED (hard safety block)
#   24 = Insecure backup file/directory permissions
#   25 = Unsafe path (path traversal or protected system directory)
#   26 = pg_restore, global roles restore, or post-restore in-DB SQL assertion failed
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
MIN_TABLES=1
MIN_FORCE_RLS=0
MIN_TRIGGERS=0

usage() {
  cat <<'EOF'
Usage: pg16_restore_verify.sh [OPTIONS]
  --backup-dir <path>               Backup directory produced by pg16_backup.sh (REQUIRED)
  --verify-only                     Verify files, permissions, SHA256, PGDMP format, matching globals, and pg_restore --list
  --verify-image <image>            Offline PG client image for --verify-only when host pg_restore is absent (default: postgres:16-bookworm)
  --target-container <name>         Isolated target PG16 container (MUST match eaop-c3-*, eaop-restore-*, or eaop-w5-*)
  --target-db <name>                Isolated target DB name (MUST match eaop_c3_*, *_restore_*, or *_verify_*)
  --source-db <name>                Source DB name inside backup dir (REQUIRED when >1 .dump exists for restore)
  --expected-pg-major <int>         Expected PG major version (default: 16)
  --min-tables <int>                Minimum public tables required after restore (default: 1)
  --min-force-rls <int>             Minimum FORCE RLS tables required after restore (default: 0)
  --min-triggers <int>              Minimum user triggers required after restore (default: 0)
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
    --min-tables) MIN_TABLES="$2"; shift 2 ;;
    --min-force-rls) MIN_FORCE_RLS="$2"; shift 2 ;;
    --min-triggers) MIN_TRIGGERS="$2"; shift 2 ;;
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

if ! [[ "$EXPECTED_PG_MAJOR" =~ ^[0-9]+$ ]] || ! [[ "$MIN_TABLES" =~ ^[0-9]+$ ]] || ! [[ "$MIN_FORCE_RLS" =~ ^[0-9]+$ ]] || ! [[ "$MIN_TRIGGERS" =~ ^[0-9]+$ ]]; then
  echo "ERROR: --expected-pg-major, --min-tables, --min-force-rls, and --min-triggers must be non-negative integers" >&2
  exit 2
fi

if ! [[ "$VERIFY_IMAGE" =~ ^[a-zA-Z0-9._:/@-]+$ ]]; then
  echo "ERROR: Invalid --verify-image identifier: $VERIFY_IMAGE" >&2
  exit 2
fi

# ---------------------------------------------------------------------------
# Guard 1: Path traversal & protected system directory check (with realpath -m)
# ---------------------------------------------------------------------------
_check_protected_path() {
  local p="$1"
  case "$p" in
    /|/etc|/etc/*|/bin|/bin/*|/sbin|/sbin/*|/usr|/usr/*|/boot|/boot/*|/dev|/dev/*|/proc|/proc/*|/sys|/sys/*|/var/lib/docker|/var/lib/docker/*|/root|/root/*)
      echo "ERROR: Protected system path rejected: $p" >&2
      exit 25
      ;;
  esac
}

validate_safe_path() {
  local raw="$1"
  if [[ "$raw" == *".."* ]] || [[ "$raw" =~ [[:space:]\;\&\|\$\`] ]]; then
    echo "ERROR: Unsafe path rejected (traversal or metacharacters): $raw" >&2
    exit 25
  fi
  _check_protected_path "$raw"
  if command -v realpath >/dev/null 2>&1; then
    local resolved
    resolved="$(realpath -m -- "$raw" 2>/dev/null || echo "$raw")"
    _check_protected_path "$resolved"
  fi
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
  if ! [[ "$TARGET_CONTAINER" =~ ^(eaop-c3-|eaop-restore-|eaop-w5-)[a-zA-Z0-9_-]+$ ]]; then
    echo "ERROR: Target container '$TARGET_CONTAINER' must be an isolated test container (eaop-c3-*, eaop-restore-*, or eaop-w5-*)" >&2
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
  if ! [[ "$TARGET_DB" =~ ^(eaop_c3_[a-zA-Z0-9_]+|eaop_w5_[a-zA-Z0-9_]+|[a-z0-9_]+_(restore|verify)_[a-z0-9_]+|[a-z0-9_]+_(restore|verify))$ ]]; then
    echo "ERROR: Restore target database '$TARGET_DB' must use isolated naming (eaop_c3_*, eaop_w5_*, *_restore_*, or *_verify_*)" >&2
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

# Resolve exact globals_<inst>.sql for a given <inst>__<db>.dump (fixes C3-01)
resolve_matching_globals() {
  local dump_path="$1"
  local dump_base
  dump_base="$(basename "$dump_path")"
  if [[ "$dump_base" != *"__"* ]]; then
    echo "ERROR: Dump filename '${dump_base}' does not follow '<instance>__<db>.dump' convention" >&2
    return 1
  fi
  local inst="${dump_base%%__*}"
  local expected_globals="${BACKUP_DIR}/globals_${inst}.sql"
  if [ ! -f "$expected_globals" ]; then
    echo "ERROR: Exact matching global roles file 'globals_${inst}.sql' not found for '${dump_base}'" >&2
    return 1
  fi
  printf '%s' "$expected_globals"
}

# Resolve target dump file(s) (fixes C3-02 multi-DB ambiguity)
declare -a DUMP_LIST=()
if [ -n "$SOURCE_DB" ]; then
  if ! [[ "$SOURCE_DB" =~ ^[a-zA-Z0-9_]+$ ]]; then
    echo "ERROR: Invalid --source-db identifier: $SOURCE_DB" >&2
    exit 2
  fi
  while IFS= read -r f; do
    [ -n "$f" ] && DUMP_LIST+=("$f")
  done < <(find "$BACKUP_DIR" -maxdepth 1 -type f -name "*__${SOURCE_DB}.dump" | sort || true)
  if [ "${#DUMP_LIST[@]}" -eq 0 ]; then
    echo "ERROR: Target .dump backup file not found in '$BACKUP_DIR' (source_db='${SOURCE_DB}')" >&2
    exit 19
  fi
  if [ "${#DUMP_LIST[@]}" -gt 1 ]; then
    echo "ERROR: Ambiguous --source-db '${SOURCE_DB}' matched multiple dumps in '$BACKUP_DIR'" >&2
    exit 2
  fi
else
  while IFS= read -r f; do
    [ -n "$f" ] && DUMP_LIST+=("$f")
  done < <(find "$BACKUP_DIR" -maxdepth 1 -type f -name '*.dump' | sort || true)
  if [ "${#DUMP_LIST[@]}" -eq 0 ]; then
    echo "ERROR: No .dump backup files found in '$BACKUP_DIR'" >&2
    exit 19
  fi
  if [ "${#DUMP_LIST[@]}" -gt 1 ] && [ "$VERIFY_ONLY" != "1" ]; then
    echo "ERROR: Multiple .dump files (${#DUMP_LIST[@]}) found in '$BACKUP_DIR'; --source-db is REQUIRED for restore to prevent restoring the wrong database" >&2
    exit 2
  fi
fi

DUMP_PATH="${DUMP_LIST[0]}"
if ! GLOBALS_PATH="$(resolve_matching_globals "$DUMP_PATH")"; then
  exit 19
fi

REPORT_OUT="${REPORT_FILE:-${BACKUP_DIR}/restore_verify_report.json}"
START_EPOCH="$(date +%s)"

DB_ASSERT_TABLES=0
DB_ASSERT_INVALID_INDEXES=0
DB_ASSERT_FORCE_RLS=0
DB_ASSERT_TRIGGERS=0
DB_ASSERT_ALEMBIC="none"
VERIFIED_DUMPS_COUNT=0

json_escape() {
  local s="$1"
  s="${s//\\/\\\\}"
  s="${s//\"/\\\"}"
  printf '%s' "$s"
}

write_report() {
  local status="$1"
  local exit_code="$2"
  local sha_ok="$3"
  local fmt_ok="$4"
  local globals_ok="$5"
  local toc_count="$6"
  local pg_major="$7"
  local db_assert_ok="${8:-false}"
  local end_epoch dur
  end_epoch="$(date +%s)"
  dur=$((end_epoch - START_EPOCH))
  cat > "$REPORT_OUT" <<EOF
{
  "timestamp_utc": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "status": "${status}",
  "exit_code": ${exit_code},
  "verify_only": $([ "$VERIFY_ONLY" = "1" ] && echo "true" || echo "false"),
  "backup_dir": "$(json_escape "$BACKUP_DIR")",
  "dump_file": "$(json_escape "$(basename "$DUMP_PATH")")",
  "globals_file": "$(json_escape "$(basename "$GLOBALS_PATH")")",
  "verified_dumps_count": ${VERIFIED_DUMPS_COUNT},
  "target_container": "$(json_escape "${TARGET_CONTAINER:-none}")",
  "target_db": "$(json_escape "${TARGET_DB:-none}")",
  "sha256_verified": ${sha_ok},
  "format_verified": ${fmt_ok},
  "globals_verified": ${globals_ok},
  "toc_entries": ${toc_count},
  "pg_major_version": "$(json_escape "$pg_major")",
  "db_assertions_passed": ${db_assert_ok},
  "db_assertions": {
    "table_count": ${DB_ASSERT_TABLES},
    "invalid_indexes": ${DB_ASSERT_INVALID_INDEXES},
    "force_rls_tables": ${DB_ASSERT_FORCE_RLS},
    "trigger_count": ${DB_ASSERT_TRIGGERS},
    "alembic_versions": "$(json_escape "$DB_ASSERT_ALEMBIC")"
  },
  "duration_seconds": ${dur}
}
EOF
  chmod 600 "$REPORT_OUT" 2>/dev/null || true
}

# ---------------------------------------------------------------------------
# Step 1: Backup file & directory permission audit (every dump + exact globals + SHA256SUMS)
# ---------------------------------------------------------------------------
if [ "$STRICT_PERMS" = "1" ]; then
  declare -a FILES_TO_AUDIT=("${BACKUP_DIR}/SHA256SUMS")
  for d in "${DUMP_LIST[@]}"; do
    FILES_TO_AUDIT+=("$d")
    if ! g="$(resolve_matching_globals "$d")"; then
      exit 19
    fi
    FILES_TO_AUDIT+=("$g")
  done
  for f in "${FILES_TO_AUDIT[@]}"; do
    fmode="$(stat -c '%a' "$f" 2>/dev/null || echo '')"
    if [ -n "$fmode" ] && [[ ! "$fmode" =~ ^(600|400)$ ]]; then
      echo "ERROR: Insecure backup file permissions '$fmode' on '$(basename "$f")' (expected 600 or 400)" >&2
      write_report "FAILED_PERMISSIONS" 24 false false false 0 "unknown" false
      exit 24
    fi
  done
fi

# ---------------------------------------------------------------------------
# Step 2: SHA256 checksum verification
# ---------------------------------------------------------------------------
echo "[1/7] Verifying SHA256SUMS integrity..."
if ! (cd "$BACKUP_DIR" && sha256sum -c SHA256SUMS >/dev/null 2>&1); then
  echo "ERROR: SHA256 checksum mismatch detected in '$BACKUP_DIR'!" >&2
  write_report "FAILED_SHA256" 20 false false false 0 "unknown" false
  exit 20
fi

# ---------------------------------------------------------------------------
# Step 3 & 4: Verify PGDMP format, exact matching globals SQL, TOC & PG major for all target dumps
# ---------------------------------------------------------------------------
echo "[2/7] Verifying PostgreSQL custom-format header (PGDMP) & exact matching globals SQL..."
echo "[3/7] Verifying backup TOC readability via pg_restore --list..."

TOTAL_TOC_ENTRIES=0
DUMP_PG_MAJOR=""

for cur_dump in "${DUMP_LIST[@]}"; do
  DUMP_PATH="$cur_dump"
  if ! GLOBALS_PATH="$(resolve_matching_globals "$cur_dump")"; then
    write_report "FAILED_GLOBALS" 19 true false false 0 "unknown" false
    exit 19
  fi

  MAGIC="$(head -c 5 "$cur_dump" 2>/dev/null || true)"
  if [ "$MAGIC" != "PGDMP" ]; then
    echo "ERROR: Invalid backup file format on '$(basename "$cur_dump")' (missing PGDMP header)" >&2
    write_report "FAILED_FORMAT" 21 true false false 0 "unknown" false
    exit 21
  fi

  if ! grep -Eq '^(CREATE ROLE|ALTER ROLE)' "$GLOBALS_PATH"; then
    echo "ERROR: Global roles file '$(basename "$GLOBALS_PATH")' missing CREATE/ALTER ROLE statements" >&2
    write_report "FAILED_GLOBALS" 21 true true false 0 "unknown" false
    exit 21
  fi

  TOC_OUTPUT=""
  if [ "$VERIFY_ONLY" = "1" ] && [ "${EAOP_DISABLE_HOST_PG_RESTORE:-0}" != "1" ] && command -v pg_restore >/dev/null 2>&1; then
    if ! TOC_OUTPUT="$(pg_restore --list "$cur_dump" 2>&1)"; then
      echo "ERROR: pg_restore --list failed on '$(basename "$cur_dump")': $TOC_OUTPUT" >&2
      write_report "FAILED_TOC" 21 true true true 0 "unknown" false
      exit 21
    fi
  elif [ -n "$TARGET_CONTAINER" ] && command -v docker >/dev/null 2>&1; then
    if ! TOC_OUTPUT="$(docker exec -i "$TARGET_CONTAINER" pg_restore --list < "$cur_dump" 2>&1)"; then
      echo "ERROR: pg_restore --list via container '$TARGET_CONTAINER' failed: $TOC_OUTPUT" >&2
      write_report "FAILED_TOC" 21 true true true 0 "unknown" false
      exit 21
    fi
  elif [ "$VERIFY_ONLY" = "1" ] && command -v docker >/dev/null 2>&1; then
    if ! TOC_OUTPUT="$(docker run --rm -i --network none --tmpfs /var/lib/postgresql/data --entrypoint pg_restore "$VERIFY_IMAGE" --list < "$cur_dump" 2>&1)"; then
      echo "ERROR: Offline pg_restore --list via image '$VERIFY_IMAGE' failed: $TOC_OUTPUT" >&2
      write_report "FAILED_TOC" 21 true true true 0 "unknown" false
      exit 21
    fi
  else
    echo "ERROR: pg_restore CLI not found and no Docker/isolated --target-container available for TOC listing" >&2
    write_report "FAILED_TOC" 21 true true true 0 "unknown" false
    exit 21
  fi

  cur_toc="$(printf '%s\n' "$TOC_OUTPUT" | grep -Ev '^[[:space:]]*(;|$)' | wc -l | tr -d ' ')"
  if [ "${cur_toc:-0}" -lt 1 ]; then
    echo "ERROR: pg_restore --list returned 0 TOC entries for '$(basename "$cur_dump")'" >&2
    write_report "FAILED_TOC" 21 true true true 0 "unknown" false
    exit 21
  fi
  TOTAL_TOC_ENTRIES=$((TOTAL_TOC_ENTRIES + cur_toc))

  cur_major="$(printf '%s\n' "$TOC_OUTPUT" | sed -n 's/^;[[:space:]]*Dumped from database version:[[:space:]]*\([0-9][0-9]*\).*/\1/p' | head -n 1 || true)"
  if [ -n "$cur_major" ] && [ "$cur_major" != "$EXPECTED_PG_MAJOR" ]; then
    echo "ERROR: Backup dump PostgreSQL major version mismatch on '$(basename "$cur_dump")': dump=${cur_major}, expected=${EXPECTED_PG_MAJOR}" >&2
    write_report "FAILED_VERSION" 22 true true true "$TOTAL_TOC_ENTRIES" "$cur_major" false
    exit 22
  fi
  [ -n "$cur_major" ] && DUMP_PG_MAJOR="$cur_major"
  VERIFIED_DUMPS_COUNT=$((VERIFIED_DUMPS_COUNT + 1))
  echo "  Verified dump '$(basename "$cur_dump")' (globals='$(basename "$GLOBALS_PATH")', toc_entries=${cur_toc}, pg_major=${cur_major:-n/a})"
done

TOC_ENTRIES="$TOTAL_TOC_ENTRIES"

if [ "$VERIFY_ONLY" = "1" ]; then
  write_report "VERIFIED_ONLY" 0 true true true "$TOC_ENTRIES" "${DUMP_PG_MAJOR:-n/a}" false
  echo "RESTORE_VERIFY_ONLY=PASS dumps=${VERIFIED_DUMPS_COUNT} toc_entries=${TOC_ENTRIES} dump_pg_major=${DUMP_PG_MAJOR:-n/a} report=${REPORT_OUT}"
  exit 0
fi

# ---------------------------------------------------------------------------
# Step 5: Verify isolated target container readiness & PG major compatibility
# ---------------------------------------------------------------------------
echo "[4/7] Checking isolated target container '${TARGET_CONTAINER}' readiness & PG${EXPECTED_PG_MAJOR} compatibility..."
command -v docker >/dev/null 2>&1 || { echo "ERROR: docker CLI not found" >&2; write_report "FAILED_CONNECT" 13 true true true "$TOC_ENTRIES" "unknown" false; exit 13; }

if ! docker exec "$TARGET_CONTAINER" sh -c 'pg_isready -U "${POSTGRES_USER:-postgres}"' >/dev/null 2>&1; then
  echo "ERROR: Isolated target container '${TARGET_CONTAINER}' is unreachable or not ready" >&2
  write_report "FAILED_CONNECT" 13 true true true "$TOC_ENTRIES" "unknown" false
  exit 13
fi

SERVER_VER_NUM="$(docker exec "$TARGET_CONTAINER" sh -c 'PGPASSWORD="${POSTGRES_PASSWORD:-}" psql -U "${POSTGRES_USER:-postgres}" -d postgres -Atc "SHOW server_version_num;"' 2>/dev/null | tr -d '[:space:]' || true)"
if ! [[ "$SERVER_VER_NUM" =~ ^[0-9]{5,7}$ ]]; then
  echo "ERROR: Unable to read server_version_num from '${TARGET_CONTAINER}'" >&2
  write_report "FAILED_VERSION" 22 true true true "$TOC_ENTRIES" "unknown" false
  exit 22
fi
DETECTED_MAJOR=$((SERVER_VER_NUM / 10000))
if [ "$DETECTED_MAJOR" != "$EXPECTED_PG_MAJOR" ]; then
  echo "ERROR: PostgreSQL major version mismatch: target=${DETECTED_MAJOR}, expected=${EXPECTED_PG_MAJOR}" >&2
  write_report "FAILED_VERSION" 22 true true true "$TOC_ENTRIES" "$DETECTED_MAJOR" false
  exit 22
fi
echo "  Verified target PostgreSQL major version: ${DETECTED_MAJOR} (${SERVER_VER_NUM})"

# ---------------------------------------------------------------------------
# Step 6: Execute isolated global role restore (capturing stderr; ONLY allow 'already exists') + pg_restore
# ---------------------------------------------------------------------------
echo "[5/7] Restoring global roles ('$(basename "$GLOBALS_PATH")') & isolated database '${TARGET_DB}' on '${TARGET_CONTAINER}'..."
GLOBALS_RC=0
GLOBALS_OUT="$(docker exec -i "$TARGET_CONTAINER" sh -c 'PGPASSWORD="${POSTGRES_PASSWORD:-}" psql -U "${POSTGRES_USER:-postgres}" -d postgres -v ON_ERROR_STOP=0' < "$GLOBALS_PATH" 2>&1)" || GLOBALS_RC=$?

UNEXPECTED_GLOBALS_ERR="$(printf '%s\n' "$GLOBALS_OUT" | grep -E '^(ERROR|FATAL|PANIC):' | grep -viE 'already exists' || true)"
if [ -n "$UNEXPECTED_GLOBALS_ERR" ] || { [ "$GLOBALS_RC" -ne 0 ] && ! printf '%s\n' "$GLOBALS_OUT" | grep -qiE 'already exists'; }; then
  echo "ERROR: Global roles restore failed on '${TARGET_CONTAINER}' (rc=${GLOBALS_RC}): ${UNEXPECTED_GLOBALS_ERR:-$GLOBALS_OUT}" >&2
  write_report "FAILED_GLOBALS_APPLY" 26 true true true "$TOC_ENTRIES" "$DETECTED_MAJOR" false
  exit 26
fi

if ! docker exec -e TARGET_DB="$TARGET_DB" "$TARGET_CONTAINER" sh -c '
  PGPASSWORD="${POSTGRES_PASSWORD:-}" psql -U "${POSTGRES_USER:-postgres}" -d postgres -v ON_ERROR_STOP=1 \
    -c "DROP DATABASE IF EXISTS \"${TARGET_DB}\";" \
    -c "CREATE DATABASE \"${TARGET_DB}\" ENCODING '\''UTF8'\'';"
' >/dev/null 2>&1; then
  echo "ERROR: Failed to create isolated target database '${TARGET_DB}'" >&2
  write_report "FAILED_CREATE_DB" 26 true true true "$TOC_ENTRIES" "$DETECTED_MAJOR" false
  exit 26
fi

RESTORE_ERR=""
if ! RESTORE_ERR="$(docker exec -i -e TARGET_DB="$TARGET_DB" "$TARGET_CONTAINER" sh -c 'PGPASSWORD="${POSTGRES_PASSWORD:-}" pg_restore -U "${POSTGRES_USER:-postgres}" -d "$TARGET_DB" --format=custom --exit-on-error' < "$DUMP_PATH" 2>&1)"; then
  echo "ERROR: pg_restore failed into isolated target '${TARGET_CONTAINER}/${TARGET_DB}': ${RESTORE_ERR}" >&2
  write_report "FAILED_RESTORE" 26 true true true "$TOC_ENTRIES" "$DETECTED_MAJOR" false
  exit 26
fi

# ---------------------------------------------------------------------------
# Step 7: Built-in post-restore in-DB read-only SQL assertions (fixes C3-02 / COR-05)
# ---------------------------------------------------------------------------
echo "[6/7] Running built-in read-only SQL assertions (tables, invalid indexes, FORCE RLS, triggers, alembic_version)..."
ASSERT_SQL="SELECT (SELECT count(*) FROM pg_tables WHERE schemaname = 'public') || '|' || (SELECT count(*) FROM pg_index WHERE NOT indisvalid) || '|' || (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relforcerowsecurity) || '|' || (SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND NOT t.tgisinternal);"

ASSERT_ROW=""
if ! ASSERT_ROW="$(docker exec -e TARGET_DB="$TARGET_DB" -e ASSERT_SQL="$ASSERT_SQL" "$TARGET_CONTAINER" sh -c 'PGPASSWORD="${POSTGRES_PASSWORD:-}" psql -U "${POSTGRES_USER:-postgres}" -d "$TARGET_DB" -v ON_ERROR_STOP=1 -Atc "$ASSERT_SQL"' 2>&1)"; then
  echo "ERROR: Post-restore SQL assertion query failed on '${TARGET_CONTAINER}/${TARGET_DB}': ${ASSERT_ROW}" >&2
  write_report "FAILED_DB_ASSERTIONS" 26 true true true "$TOC_ENTRIES" "$DETECTED_MAJOR" false
  exit 26
fi

ASSERT_ROW="$(printf '%s\n' "$ASSERT_ROW" | tail -n 1 | tr -d '\r\n')"
if ! [[ "$ASSERT_ROW" =~ ^[0-9]+\|[0-9]+\|[0-9]+\|[0-9]+$ ]]; then
  echo "ERROR: Unexpected SQL assertion output from '${TARGET_CONTAINER}/${TARGET_DB}': '${ASSERT_ROW}'" >&2
  write_report "FAILED_DB_ASSERTIONS" 26 true true true "$TOC_ENTRIES" "$DETECTED_MAJOR" false
  exit 26
fi

IFS='|' read -r DB_ASSERT_TABLES DB_ASSERT_INVALID_INDEXES DB_ASSERT_FORCE_RLS DB_ASSERT_TRIGGERS <<< "$ASSERT_ROW"

# Collect Alembic version(s) if any alembic_version* table exists in public schema
ALEMBIC_TABLES="$(docker exec -e TARGET_DB="$TARGET_DB" "$TARGET_CONTAINER" sh -c 'PGPASSWORD="${POSTGRES_PASSWORD:-}" psql -U "${POSTGRES_USER:-postgres}" -d "$TARGET_DB" -Atc "SELECT tablename FROM pg_tables WHERE schemaname = '\''public'\'' AND tablename LIKE '\''alembic_version%'\'' ORDER BY tablename;"' 2>/dev/null | tr -d '\r' || true)"
ALEMBIC_LIST=""
while IFS= read -r atbl; do
  [ -z "$atbl" ] && continue
  if [[ "$atbl" =~ ^[a-zA-Z0-9_]+$ ]]; then
    aver="$(docker exec -e TARGET_DB="$TARGET_DB" -e ATBL="$atbl" "$TARGET_CONTAINER" sh -c 'PGPASSWORD="${POSTGRES_PASSWORD:-}" psql -U "${POSTGRES_USER:-postgres}" -d "$TARGET_DB" -Atc "SELECT string_agg(version_num, '\'','\'') FROM public.\"${ATBL}\";"' 2>/dev/null | tr -d '\r\n' || true)"
    [ -n "$aver" ] && ALEMBIC_LIST="${ALEMBIC_LIST:+${ALEMBIC_LIST};}${atbl}=${aver}"
  fi
done <<< "$ALEMBIC_TABLES"
DB_ASSERT_ALEMBIC="${ALEMBIC_LIST:-none}"

echo "  In-DB assertions: tables=${DB_ASSERT_TABLES} invalid_indexes=${DB_ASSERT_INVALID_INDEXES} force_rls=${DB_ASSERT_FORCE_RLS} triggers=${DB_ASSERT_TRIGGERS} alembic=${DB_ASSERT_ALEMBIC}"

if [ "$DB_ASSERT_TABLES" -lt "$MIN_TABLES" ]; then
  echo "ERROR: Restored DB table count (${DB_ASSERT_TABLES}) < minimum required (${MIN_TABLES})" >&2
  write_report "FAILED_DB_ASSERTIONS" 26 true true true "$TOC_ENTRIES" "$DETECTED_MAJOR" false
  exit 26
fi
if [ "$DB_ASSERT_INVALID_INDEXES" -ne 0 ]; then
  echo "ERROR: Restored DB contains ${DB_ASSERT_INVALID_INDEXES} invalid index(es) (expected 0)" >&2
  write_report "FAILED_DB_ASSERTIONS" 26 true true true "$TOC_ENTRIES" "$DETECTED_MAJOR" false
  exit 26
fi
if [ "$DB_ASSERT_FORCE_RLS" -lt "$MIN_FORCE_RLS" ]; then
  echo "ERROR: Restored DB FORCE RLS count (${DB_ASSERT_FORCE_RLS}) < minimum required (${MIN_FORCE_RLS})" >&2
  write_report "FAILED_DB_ASSERTIONS" 26 true true true "$TOC_ENTRIES" "$DETECTED_MAJOR" false
  exit 26
fi
if [ "$DB_ASSERT_TRIGGERS" -lt "$MIN_TRIGGERS" ]; then
  echo "ERROR: Restored DB trigger count (${DB_ASSERT_TRIGGERS}) < minimum required (${MIN_TRIGGERS})" >&2
  write_report "FAILED_DB_ASSERTIONS" 26 true true true "$TOC_ENTRIES" "$DETECTED_MAJOR" false
  exit 26
fi

echo "[7/7] Writing verification report -> ${REPORT_OUT}"
write_report "RESTORE_VERIFIED" 0 true true true "$TOC_ENTRIES" "$DETECTED_MAJOR" true
echo "RESTORE_VERIFY=PASS target=${TARGET_CONTAINER}/${TARGET_DB} pg_major=${DETECTED_MAJOR} toc_entries=${TOC_ENTRIES} tables=${DB_ASSERT_TABLES} invalid_indexes=${DB_ASSERT_INVALID_INDEXES} force_rls=${DB_ASSERT_FORCE_RLS} triggers=${DB_ASSERT_TRIGGERS} alembic=${DB_ASSERT_ALEMBIC} report=${REPORT_OUT}"
exit 0
