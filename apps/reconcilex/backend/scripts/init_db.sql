-- Manual reference SQL template for least-privilege PostgreSQL roles (ReconcileX H3 security model).
-- NOTE: Docker Compose uses the canonical env-driven script `infra/vm-infra/init/01_init_roles.sh`.
-- If executing manually on an external PostgreSQL 16 instance, replace <REPLACE_WITH_STRONG_*> before running.
-- 1. reconcilex_owner: schema migration owner only (NO SUPERUSER / NO BYPASSRLS).
-- 2. reconcilex_app: runtime API & Celery worker role (NO DDL, NO SUPERUSER, NO BYPASSRLS,
--    append-only tables have UPDATE/DELETE revoked in Alembic 0001).
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'reconcilex_owner') THEN
        CREATE ROLE reconcilex_owner LOGIN PASSWORD '<REPLACE_WITH_STRONG_OWNER_PASSWORD>' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'reconcilex_app') THEN
        CREATE ROLE reconcilex_app LOGIN PASSWORD '<REPLACE_WITH_STRONG_APP_PASSWORD>' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    END IF;
END
$$;

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE reconcilex TO reconcilex_owner;
GRANT USAGE, CREATE ON SCHEMA public TO reconcilex_owner;

GRANT CONNECT ON DATABASE reconcilex TO reconcilex_app;
GRANT USAGE ON SCHEMA public TO reconcilex_app;

ALTER DEFAULT PRIVILEGES FOR ROLE reconcilex_owner IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO reconcilex_app;
ALTER DEFAULT PRIVILEGES FOR ROLE reconcilex_owner IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO reconcilex_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO reconcilex_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO reconcilex_app;
