# EAOP Redis 7 Reliability & Persistent ACL Package (Phase 3.5 C1)

- `redis.conf`: Hardened Redis 7 configuration (`appendonly yes`, `appendfsync everysec`, `maxmemory 256mb`, `maxmemory-policy noeviction`, `aclfile /usr/local/etc/redis/users.acl`).
- `users.acl.template`: Pure Redis 7 `aclfile` syntax (**IMPORTANT**: Redis 7 `aclfile` parser rejects `#` comment lines; every non-empty line MUST start with `user <name>`). Replace each `REPLACE_WITH_SHA256_*` placeholder with the lowercase SHA-256 hex digest of a strong secret (`printf '%s' "$SECRET" | sha256sum | awk '{print $1}'`), store inside a `chmod 700` host directory, and mount read-only (`:ro`).
- `docker-compose.test.yml`: Isolated Redis 7 test container (`eaop-redis-c1-test`, `127.0.0.1:6391`, isolated network & volume) for non-destructive verification.
- `verify_redis_c1.py`: Automated 10-stage verification suite covering ACL persistence, restart recovery, DB 0/1/2 & prefix isolation, dangerous command refusal, M3 sliding-window reconnect recovery, M4 Lua safe release, TTL expiry, monotonic Fencing Token, and 12-worker concurrency race protection.
