-- =============================================================================
-- EAOP v4.2.0-ga PostgreSQL 16 全逻辑库与 NOBYPASSRLS 角色一键幂等初始化脚本
-- -----------------------------------------------------------------------------
-- 覆盖范围（全部 11 个独立逻辑库 + 22 个 NOSUPERUSER/NOBYPASSRLS 角色）：
--   [核心实例 eaop-iam-postgres]
--     1. eaop_iam           (eaop_iam_owner / eaop_iam_app)
--     2. eaop_ai            (eaop_ai_owner / eaop_ai_app)          -- M3/M4/M5/M6/M7
--     3. eaop_workflow      (eaop_wf_owner / eaop_wf_app)
--     4. eaop_data          (eaop_data_owner / eaop_data_app)
--     5. eaop_taskflow      (eaop_tf_owner / eaop_tf_app)          -- Go 1.23
--     6. eaop_datasync      (eaop_ds_owner / eaop_ds_app)          -- Go 1.23
--     7. eaop_supplychainx  (eaop_scx_owner / eaop_scx_app)
--     8. eaop_financex      (eaop_finx_owner / eaop_finx_app)
--     9. eaop_industrialx   (eaop_indx_owner / eaop_indx_app)
--    10. eaop_assetx        (eaop_assetx_owner / eaop_assetx_app)
--   [对账独立实例 reconcilex-postgres 或共库测试]
--    11. reconcilex         (reconcilex_owner / reconcilex_app)
--
-- 安全说明：
--   - 严禁在脚本中硬编码任何密码；调用时通过 psql -v 传入环境变量密码。
--   - 所有角色强制 NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS。
--   - 幂等可重复执行：角色已存在时仅更新密码与权限属性；库已存在时跳过 CREATE DATABASE。
--
-- 调用示例（先在宿主机加载 .env.ga，再通过 PGPASSWORD 传入超管密码）：
--   psql -v ON_ERROR_STOP=1 -U postgres -d postgres \
--     -v iam_owner_pwd="$IAM_OWNER_PASSWORD"       -v iam_app_pwd="$IAM_APP_PASSWORD" \
--     -v ai_owner_pwd="$AI_OWNER_PASSWORD"         -v ai_app_pwd="$AI_APP_PASSWORD" \
--     -v wf_owner_pwd="$WF_OWNER_PASSWORD"         -v wf_app_pwd="$WF_APP_PASSWORD" \
--     -v data_owner_pwd="$DATA_OWNER_PASSWORD"     -v data_app_pwd="$DATA_APP_PASSWORD" \
--     -v tf_owner_pwd="$TF_OWNER_PASSWORD"         -v tf_app_pwd="$TF_APP_PASSWORD" \
--     -v ds_owner_pwd="$DS_OWNER_PASSWORD"         -v ds_app_pwd="$DS_APP_PASSWORD" \
--     -v scx_owner_pwd="$SCX_OWNER_PASSWORD"       -v scx_app_pwd="$SCX_APP_PASSWORD" \
--     -v finx_owner_pwd="$FINX_OWNER_PASSWORD"     -v finx_app_pwd="$FINX_APP_PASSWORD" \
--     -v indx_owner_pwd="$INDX_OWNER_PASSWORD"     -v indx_app_pwd="$INDX_APP_PASSWORD" \
--     -v assetx_owner_pwd="$ASSETX_OWNER_PASSWORD" -v assetx_app_pwd="$ASSETX_APP_PASSWORD" \
--     -v rx_owner_pwd="$RX_OWNER_PASSWORD"         -v rx_app_pwd="$RX_APP_PASSWORD" \
--     -f init_all_databases.sql
-- =============================================================================

\set ON_ERROR_STOP on

-- 1. 幂等创建/加固全部 22 个 NOBYPASSRLS 角色
CREATE OR REPLACE FUNCTION pg_temp.eaop_ensure_role(p_role TEXT, p_pwd TEXT)
RETURNS VOID
LANGUAGE plpgsql
AS $$
BEGIN
    IF p_pwd IS NULL OR length(trim(p_pwd)) < 12 OR position('<REPLACE_WITH_' IN p_pwd) > 0 THEN
        RAISE EXCEPTION 'Refusing to initialize role % with empty, short (<12), or placeholder password', p_role;
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = p_role) THEN
        EXECUTE format(
            'CREATE ROLE %I LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION',
            p_role, p_pwd
        );
    ELSE
        EXECUTE format(
            'ALTER ROLE %I WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOREPLICATION',
            p_role, p_pwd
        );
    END IF;
END;
$$;

SELECT pg_temp.eaop_ensure_role('eaop_iam_owner',    :'iam_owner_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_iam_app',      :'iam_app_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_ai_owner',     :'ai_owner_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_ai_app',       :'ai_app_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_wf_owner',     :'wf_owner_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_wf_app',       :'wf_app_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_data_owner',   :'data_owner_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_data_app',     :'data_app_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_tf_owner',     :'tf_owner_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_tf_app',       :'tf_app_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_ds_owner',     :'ds_owner_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_ds_app',       :'ds_app_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_scx_owner',    :'scx_owner_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_scx_app',      :'scx_app_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_finx_owner',   :'finx_owner_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_finx_app',     :'finx_app_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_indx_owner',   :'indx_owner_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_indx_app',     :'indx_app_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_assetx_owner', :'assetx_owner_pwd');
SELECT pg_temp.eaop_ensure_role('eaop_assetx_app',   :'assetx_app_pwd');
SELECT pg_temp.eaop_ensure_role('reconcilex_owner',  :'rx_owner_pwd');
SELECT pg_temp.eaop_ensure_role('reconcilex_app',    :'rx_app_pwd');

-- 2. 幂等创建 11 个独立逻辑库（CREATE DATABASE 不可在事务块中执行，使用 \gexec）
SELECT format('CREATE DATABASE %I OWNER %I ENCODING ''UTF8''', d.db_name, d.owner_role)
FROM (VALUES
    ('eaop_iam',          'eaop_iam_owner'),
    ('eaop_ai',           'eaop_ai_owner'),
    ('eaop_workflow',     'eaop_wf_owner'),
    ('eaop_data',         'eaop_data_owner'),
    ('eaop_taskflow',     'eaop_tf_owner'),
    ('eaop_datasync',     'eaop_ds_owner'),
    ('eaop_supplychainx', 'eaop_scx_owner'),
    ('eaop_financex',     'eaop_finx_owner'),
    ('eaop_industrialx',  'eaop_indx_owner'),
    ('eaop_assetx',       'eaop_assetx_owner'),
    ('reconcilex',        'reconcilex_owner')
) AS d(db_name, owner_role)
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = d.db_name)
\gexec

-- 3. 逐库收紧 public Schema 权限并授予 *_app 最小 DML 默认权限（严禁 PUBLIC 建表）
\c eaop_iam
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO eaop_iam_owner;
GRANT USAGE ON SCHEMA public TO eaop_iam_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_iam_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO eaop_iam_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_iam_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO eaop_iam_app;

\c eaop_ai
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO eaop_ai_owner;
GRANT USAGE ON SCHEMA public TO eaop_ai_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_ai_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO eaop_ai_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_ai_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO eaop_ai_app;

\c eaop_workflow
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO eaop_wf_owner;
GRANT USAGE ON SCHEMA public TO eaop_wf_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_wf_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO eaop_wf_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_wf_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO eaop_wf_app;

\c eaop_data
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO eaop_data_owner;
GRANT USAGE ON SCHEMA public TO eaop_data_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_data_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO eaop_data_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_data_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO eaop_data_app;

\c eaop_taskflow
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO eaop_tf_owner;
GRANT USAGE ON SCHEMA public TO eaop_tf_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_tf_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO eaop_tf_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_tf_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO eaop_tf_app;

\c eaop_datasync
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO eaop_ds_owner;
GRANT USAGE ON SCHEMA public TO eaop_ds_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_ds_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO eaop_ds_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_ds_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO eaop_ds_app;

\c eaop_supplychainx
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO eaop_scx_owner;
GRANT USAGE ON SCHEMA public TO eaop_scx_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_scx_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO eaop_scx_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_scx_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO eaop_scx_app;

\c eaop_financex
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO eaop_finx_owner;
GRANT USAGE ON SCHEMA public TO eaop_finx_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_finx_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO eaop_finx_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_finx_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO eaop_finx_app;

\c eaop_industrialx
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO eaop_indx_owner;
GRANT USAGE ON SCHEMA public TO eaop_indx_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_indx_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO eaop_indx_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_indx_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO eaop_indx_app;

\c eaop_assetx
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO eaop_assetx_owner;
GRANT USAGE ON SCHEMA public TO eaop_assetx_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_assetx_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO eaop_assetx_app;
ALTER DEFAULT PRIVILEGES FOR ROLE eaop_assetx_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO eaop_assetx_app;

\c reconcilex
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO reconcilex_owner;
GRANT USAGE ON SCHEMA public TO reconcilex_app;
ALTER DEFAULT PRIVILEGES FOR ROLE reconcilex_owner IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO reconcilex_app;
ALTER DEFAULT PRIVILEGES FOR ROLE reconcilex_owner IN SCHEMA public
    GRANT USAGE, SELECT ON SEQUENCES TO reconcilex_app;

-- 4. 校验审计：确认所有 22 个角色均严格具备 NOBYPASSRLS & NOSUPERUSER
\c postgres
SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls
FROM pg_roles
WHERE rolname ~ '^(eaop_(iam|ai|wf|data|tf|ds|scx|finx|indx|assetx)|reconcilex)_(owner|app)$'
ORDER BY rolname;
