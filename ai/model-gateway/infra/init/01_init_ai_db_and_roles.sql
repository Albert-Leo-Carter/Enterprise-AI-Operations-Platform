-- =============================================================================
-- EAOP Phase 3 M3: Dedicated PG16 Logic Database `eaop_ai` & Least-Privilege Roles
-- Runs against existing `eaop-iam-postgres` instance ONLY after separate approval.
-- NEVER modifies existing `eaop_iam` database or ReconcileX database.
-- =============================================================================

-- 1. Create non-superuser NOBYPASSRLS roles (replace placeholder passwords securely)
-- CREATE ROLE eaop_ai_owner LOGIN PASSWORD '<STRONG_OWNER_PWD>' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
-- CREATE ROLE eaop_ai_app   LOGIN PASSWORD '<STRONG_APP_PWD>'   NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;

-- 2. Create isolated logical database owned by `eaop_ai_owner`
-- CREATE DATABASE eaop_ai OWNER eaop_ai_owner;

-- 3. Connect to `eaop_ai` and configure schema privileges:
-- \c eaop_ai
-- REVOKE CREATE ON SCHEMA public FROM PUBLIC;
-- ALTER SCHEMA public OWNER TO eaop_ai_owner;
-- GRANT USAGE ON SCHEMA public TO eaop_ai_app;
-- ALTER DEFAULT PRIVILEGES FOR ROLE eaop_ai_owner IN SCHEMA public
--   GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO eaop_ai_app;

-- =============================================================================
-- Dedicated Redis 7 ACL User for Model Gateway (key prefix `eaop:ai:gateway:*`):
-- Blocks FLUSHDB / FLUSHALL and isolates keys completely from IAM DB 0 (`eaop:iam:*`).
-- =============================================================================
-- ACL SETUSER eaop_ai_gateway on >STRONG_REDIS_ACL_PWD ~eaop:ai:gateway:* +@read +@write +@sortedset +@string +expire +pexpire +del +ping +select -flushdb -flushall -config
