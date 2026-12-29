#!/bin/sh
# EAOP C2R-08 — Zero-Credential-Exposure Redis 7 Healthcheck Script
# Security guarantees:
#   - ZERO password in `docker inspect Config.Healthcheck.Test`
#   - ZERO password in `docker events` exec_create stream
#   - ZERO password in `/proc/<pid>/cmdline` (`ps aux`, avoids `redis-cli -a <pwd>`)
#   - Uses dedicated least-privilege ACL user `eaop_healthcheck` (`resetkeys resetchannels -@all +ping`)
#   - Supports Unix socket (`/run/redis/redis.sock`, mode 600) OR protected secret file (`/run/secrets/redis_healthcheck_pass`)
set -eu

SOCK="${EAOP_REDIS_HEALTH_SOCKET:-/run/redis/redis.sock}"
PASS_FILE="${EAOP_REDIS_HEALTH_PASS_FILE:-/run/secrets/redis_healthcheck_pass}"
ACL_USER="${EAOP_REDIS_HEALTH_USER:-eaop_healthcheck}"

if [ -r "$PASS_FILE" ]; then
  REDISCLI_AUTH="$(tr -d '\r\n' < "$PASS_FILE")"
  export REDISCLI_AUTH
  if [ -S "$SOCK" ]; then
    OUT="$(redis-cli -s "$SOCK" --user "$ACL_USER" --no-auth-warning ping 2>/dev/null || true)"
  else
    OUT="$(redis-cli -h 127.0.0.1 -p 6379 --user "$ACL_USER" --no-auth-warning ping 2>/dev/null || true)"
  fi
  unset REDISCLI_AUTH
else
  # Fallback strictly for non-auth Unix socket check only if pass file absent
  if [ -S "$SOCK" ]; then
    OUT="$(redis-cli -s "$SOCK" --no-auth-warning ping 2>/dev/null || true)"
  else
    echo "ERROR: Redis healthcheck credential file not readable" >&2
    exit 1
  fi
fi

[ "$OUT" = "PONG" ] || exit 1
