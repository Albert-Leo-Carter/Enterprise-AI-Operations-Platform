# EAOP Phase 3.5 — C2-REMEDIATION Candidate Production Artifacts

> **Production Protection Notice**: Every Compose file, Nginx config, Redis ACL template, and operational script in this directory is a **candidate production blueprint** validated in an isolated environment (`eaop-c2r-test`). Do NOT apply to the live CentOS VM without explicit maintenance-window approval.

## Directory Layout

- `compose/`: Hardened Compose blueprints covering all 16 resident EAOP containers across 4 projects:
  - `docker-compose.phase3.c2r.yml` (`eaop-ai-api`, `eaop-agent-api`, `eaop-console`)
  - `docker-compose.iam.c2r.yml` (`eaop-iam-postgres`, `eaop-iam-redis`, `eaop-iam-api`)
  - `docker-compose.iam-admin.c2r.yml` (`eaop-iam-admin`)
  - `docker-compose.reconcilex.c2r.yml` (`reconcilex-postgres`, `reconcilex-redis`, `reconcilex-api`, `reconcilex-nginx`, 4× `reconcilex-worker-*`, `reconcilex-celery-beat`)
- `nginx/`: Candidate dynamic-DNS Nginx configs (`resolver 127.0.0.11 valid=10s ipv6=off`) — NEVER overwrites original `apps/*/nginx.conf`:
  - `reconcilex.nginx.hardened.conf`
  - `iam-admin.nginx.hardened.conf`
- `redis/`: Zero-credential-exposure Redis 7 healthcheck & persistent ACL templates (`eaop_healthcheck` with `resetkeys resetchannels -@all +ping`):
  - `eaop_redis_healthcheck.sh`
  - `redis-iam.c2r.conf`, `redis-reconcilex.c2r.conf`
  - `users.iam.acl.template`, `users.reconcilex.acl.template`
- `scripts/`: Governance, maintenance-window applicator, and non-destructive rollback scripts (ALL default to `DRY_RUN=1`):
  - `build_release_reconcilex.sh`
  - `apply_c2_remediation.sh`
  - `rollback_c2_remediation.sh`
