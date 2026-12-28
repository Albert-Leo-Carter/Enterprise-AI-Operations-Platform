#!/usr/bin/env bash
# EAOP Phase 3.5 C3-06 — PostgreSQL 16 Continuous WAL Archiving & PITR Verification Guard
#
# Subcommands:
#   check-wal-dir    --wal-dir <DIR> [--no-require-sha256] [--json-out <FILE>]
#   check-archiver   --instance <CONTAINER> --user <USER> [--max-failed <N>]
#   guard-pitr-target --instance <CONTAINER> [--target-dir <DIR>]
#
# Exit Codes:
#   0  : PASS
#   10 : Invalid arguments
#   11 : Unsafe path / path traversal blocked
#   12 : Production target hard-blocked
#   21 : No WAL segments found
#   22 : Missing .sha256 sidecar
#   23 : WAL SHA256 checksum mismatch (corruption detected)
#   24 : WAL sequence discontinuity (gap detected)
#   25 : Archiver unhealthy or archive_mode != on

set -euo pipefail

json_escape() {
  local s="$1"
  s="${s//\\/\\\\}"
  s="${s//\"/\\\"}"
  printf '%s' "$s"
}

validate_safe_dir() {
  local dir="$1"
  if [[ -z "$dir" ]]; then
    echo "ERROR: directory path cannot be empty" >&2
    exit 11
  fi
  if [[ "$dir" == *".."* ]]; then
    echo "ERROR: path traversal ('..') is forbidden: $dir" >&2
    exit 11
  fi
  case "$dir" in
    /|/etc|/etc/*|/root|/root/*|/var/lib/docker|/var/lib/docker/*|/usr|/usr/*|/bin|/bin/*)
      echo "ERROR: system directory is forbidden: $dir" >&2
      exit 11
      ;;
  esac
}

cmd_guard_pitr_target() {
  local instance=""
  local target_dir=""
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --instance) instance="${2:-}"; shift 2 ;;
      --target-dir) target_dir="${2:-}"; shift 2 ;;
      *) echo "ERROR: unknown option for guard-pitr-target: $1" >&2; exit 10 ;;
    esac
  done

  if [[ -z "$instance" ]]; then
    echo "ERROR: --instance is required" >&2
    exit 10
  fi

  # Hard-block live production PostgreSQL instances and non-isolated containers
  case "$instance" in
    eaop-iam-postgres|reconcilex-postgres|*prod*|*production*|*live*)
      echo "HARD_BLOCK: PITR write/recovery target '$instance' is a protected production instance" >&2
      exit 12
      ;;
  esac
  if [[ ! "$instance" =~ ^eaop-c3-pg-[a-z0-9-]+$ ]]; then
    echo "HARD_BLOCK: PITR recovery target '$instance' must match isolated prefix '^eaop-c3-pg-[a-z0-9-]+$'" >&2
    exit 12
  fi

  if [[ -n "$target_dir" ]]; then
    validate_safe_dir "$target_dir"
    case "$target_dir" in
      *eaop_iam_pg_data*|*reconcilex_pg_data*|*eaop-iam-postgres*|*reconcilex-postgres*)
        echo "HARD_BLOCK: target path '$target_dir' references a protected production volume" >&2
        exit 12
        ;;
    esac
  fi

  printf '{"status":"PASS","instance":"%s","guard":"isolated_pitr_target_approved"}\n' "$(json_escape "$instance")"
  exit 0
}

cmd_check_wal_dir() {
  local wal_dir=""
  local require_sha256="1"
  local json_out=""

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --wal-dir) wal_dir="${2:-}"; shift 2 ;;
      --no-require-sha256) require_sha256="0"; shift 1 ;;
      --json-out) json_out="${2:-}"; shift 2 ;;
      *) echo "ERROR: unknown option for check-wal-dir: $1" >&2; exit 10 ;;
    esac
  done

  validate_safe_dir "$wal_dir"
  if [[ ! -d "$wal_dir" ]]; then
    echo "ERROR: WAL directory does not exist: $wal_dir" >&2
    exit 21
  fi

  mapfile -t wal_files < <(find "$wal_dir" -maxdepth 1 -type f -printf '%f\n' 2>/dev/null | grep -E '^[0-9A-F]{24}$' | sort || true)
  local wal_count="${#wal_files[@]}"
  if [[ "$wal_count" -eq 0 ]]; then
    local empty_json='{"status":"FAIL","reason":"no_wal_segments","wal_count":0,"gaps":[],"missing_sha256":[],"corrupted_files":[]}'
    echo "$empty_json"
    [[ -n "$json_out" ]] && printf '%s\n' "$empty_json" > "$json_out"
    exit 21
  fi

  local missing_sha=()
  local corrupted=()
  local gaps=()
  local prev_tl=""
  local prev_idx=-1
  local timelines=()

  for f in "${wal_files[@]}"; do
    local tl="${f:0:8}"
    local log_hex="${f:8:8}"
    local seg_hex="${f:16:8}"
    local log_dec=$((16#${log_hex}))
    local seg_dec=$((16#${seg_hex}))
    local cur_idx=$((log_dec * 256 + seg_dec))

    if [[ "$tl" != "$prev_tl" ]]; then
      timelines+=("$tl")
      prev_tl="$tl"
      prev_idx="$cur_idx"
    else
      if [[ "$cur_idx" -ne $((prev_idx + 1)) ]]; then
        local miss_idx=$((prev_idx + 1))
        local miss_log=$((miss_idx / 256))
        local miss_seg=$((miss_idx % 256))
        local miss_name
        miss_name="$(printf '%s%08X%08X' "$tl" "$miss_log" "$miss_seg")"
        gaps+=("${miss_name} (between previous and ${f})")
      fi
      prev_idx="$cur_idx"
    fi

    if [[ "$require_sha256" -eq 1 ]]; then
      if [[ ! -f "${wal_dir}/${f}.sha256" ]]; then
        missing_sha+=("$f")
      else
        if ! (cd "$wal_dir" && sha256sum -c "${f}.sha256" >/dev/null 2>&1); then
          corrupted+=("$f")
        fi
      fi
    fi
  done

  to_json_array() {
    local arr=("$@")
    local out="["
    local first=1
    for item in "${arr[@]}"; do
      [[ -z "$item" ]] && continue
      if [[ "$first" -eq 0 ]]; then out+=","; fi
      out+="\"$(json_escape "$item")\""
      first=0
    done
    out+="]"
    printf '%s' "$out"
  }

  local status="PASS"
  local rc=0
  if [[ "${#corrupted[@]}" -gt 0 ]]; then
    status="FAIL"; rc=23
  elif [[ "${#missing_sha[@]}" -gt 0 ]]; then
    status="FAIL"; rc=22
  elif [[ "${#gaps[@]}" -gt 0 ]]; then
    status="FAIL"; rc=24
  fi

  local tl_json gaps_json miss_json corr_json
  tl_json="$(to_json_array "${timelines[@]+"${timelines[@]}"}")"
  gaps_json="$(to_json_array "${gaps[@]+"${gaps[@]}"}")"
  miss_json="$(to_json_array "${missing_sha[@]+"${missing_sha[@]}"}")"
  corr_json="$(to_json_array "${corrupted[@]+"${corrupted[@]}"}")"

  local report
  report="$(printf '{"status":"%s","wal_count":%d,"first_wal":"%s","last_wal":"%s","timelines":%s,"gaps":%s,"missing_sha256":%s,"corrupted_files":%s}\n' \
    "$status" "$wal_count" "${wal_files[0]}" "${wal_files[$((wal_count - 1))]}" \
    "$tl_json" "$gaps_json" "$miss_json" "$corr_json")"

  echo "$report"
  if [[ -n "$json_out" ]]; then
    printf '%s\n' "$report" > "$json_out"
  fi
  exit "$rc"
}

cmd_check_archiver() {
  local instance=""
  local pg_user=""
  local max_failed="0"

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --instance) instance="${2:-}"; shift 2 ;;
      --user) pg_user="${2:-}"; shift 2 ;;
      --max-failed) max_failed="${2:-0}"; shift 2 ;;
      *) echo "ERROR: unknown option for check-archiver: $1" >&2; exit 10 ;;
    esac
  done

  if [[ -z "$instance" || -z "$pg_user" ]]; then
    echo "ERROR: --instance and --user are required" >&2
    exit 10
  fi

  local sql="SELECT current_setting('archive_mode') || '|' || current_setting('archive_timeout') || '|' || current_setting('wal_level') || '|' || archived_count || '|' || COALESCE(last_archived_wal,'') || '|' || COALESCE(to_char(last_archived_time AT TIME ZONE 'UTC','YYYY-MM-DD\"T\"HH24:MI:SS\"Z\"'),'') || '|' || failed_count || '|' || COALESCE(last_failed_wal,'') FROM pg_stat_archiver;"
  local row
  if [[ -n "${PGPASSWORD:-}" ]]; then
    row="$(docker exec -e PGPASSWORD="${PGPASSWORD}" "$instance" psql -U "$pg_user" -d postgres -Atc "$sql")"
  else
    row="$(docker exec "$instance" psql -U "$pg_user" -d postgres -Atc "$sql")"
  fi

  IFS='|' read -r arch_mode arch_timeout wal_level arch_cnt last_wal last_time fail_cnt last_fail <<< "$row"
  local status="PASS"
  local rc=0
  if [[ "$arch_mode" != "on" || "$wal_level" != "replica" && "$wal_level" != "logical" ]]; then
    status="FAIL"; rc=25
  fi
  if [[ "${fail_cnt:-0}" -gt "$max_failed" ]]; then
    status="FAIL"; rc=25
  fi

  printf '{"status":"%s","instance":"%s","archive_mode":"%s","archive_timeout":"%s","wal_level":"%s","archived_count":%d,"last_archived_wal":"%s","last_archived_time_utc":"%s","failed_count":%d,"last_failed_wal":"%s"}\n' \
    "$status" "$(json_escape "$instance")" "$(json_escape "$arch_mode")" "$(json_escape "$arch_timeout")" \
    "$(json_escape "$wal_level")" "${arch_cnt:-0}" "$(json_escape "$last_wal")" "$(json_escape "$last_time")" \
    "${fail_cnt:-0}" "$(json_escape "$last_fail")"
  exit "$rc"
}

main() {
  if [[ $# -lt 1 ]]; then
    echo "Usage: $0 <check-wal-dir|check-archiver|guard-pitr-target> [options]" >&2
    exit 10
  fi
  local subcmd="$1"
  shift
  case "$subcmd" in
    check-wal-dir) cmd_check_wal_dir "$@" ;;
    check-archiver) cmd_check_archiver "$@" ;;
    guard-pitr-target) cmd_guard_pitr_target "$@" ;;
    *) echo "ERROR: unknown subcommand: $subcmd" >&2; exit 10 ;;
  esac
}

main "$@"
