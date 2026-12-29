"""Initialize EAOP M6 Knowledge Base, RAG, 5-Layer Memory & Tool Registry schema in `eaop_ai`.

Revision ID: 0001_init_rag_memory
Revises:
Create Date: 2026-12-29
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_init_rag_memory"
down_revision = None
branch_labels = None
depends_on = None

TENANT_RLS_TABLES = (
    "ai_knowledge_bases",
    "ai_kb_documents",
    "ai_kb_chunks",
    "ai_memories",
    "ai_tool_registry",
    "ai_tool_tenant_grants",
    "ai_rag_query_audits",
    "ai_memory_audits",
    "ai_tool_invoke_audits",
)

APPEND_ONLY_TABLES = (
    "ai_rag_query_audits",
    "ai_memory_audits",
    "ai_tool_invoke_audits",
)


def upgrade() -> None:
    op.create_table(
        "ai_knowledge_bases",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("visibility_scope", sa.String(24), nullable=False, server_default="TENANT_ALL"),
        sa.Column("allowed_org_ids", sa.JSON(), nullable=False),
        sa.Column("allowed_role_codes", sa.JSON(), nullable=False),
        sa.Column("embedding_model_code", sa.String(96), nullable=False, server_default="text-embedding-3-small"),
        sa.Column("vector_backend", sa.String(24), nullable=False, server_default="pg_hybrid"),
        sa.Column("chunk_size", sa.Integer(), nullable=False, server_default="600"),
        sa.Column("chunk_overlap", sa.Integer(), nullable=False, server_default="80"),
        sa.Column("status", sa.String(24), nullable=False, server_default="ACTIVE"),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "code", name="uq_ai_kb_tenant_code"),
    )
    op.create_index("ix_ai_kb_tenant_status", "ai_knowledge_bases", ["tenant_id", "status"])

    op.create_table(
        "ai_kb_documents",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("kb_id", sa.Uuid(as_uuid=True), sa.ForeignKey("ai_knowledge_bases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("file_type", sa.String(24), nullable=False, server_default="txt"),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sha256_hash", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="UPLOADED"),
        sa.Column("chunk_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.String(512), nullable=True),
        sa.Column("visibility_override", sa.JSON(), nullable=True),
        sa.Column("uploaded_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "kb_id", "sha256_hash", name="uq_ai_kb_doc_sha256"),
    )
    op.create_index("ix_ai_kb_docs_tenant_kb", "ai_kb_documents", ["tenant_id", "kb_id", "status"])

    op.create_table(
        "ai_kb_chunks",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("kb_id", sa.Uuid(as_uuid=True), sa.ForeignKey("ai_knowledge_bases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_id", sa.Uuid(as_uuid=True), sa.ForeignKey("ai_kb_documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("section_title", sa.String(128), nullable=False, server_default=""),
        sa.Column("page_anchor", sa.String(64), nullable=False, server_default=""),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("embedding_json", sa.JSON(), nullable=False),
        sa.Column("vector_external_id", sa.String(128), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "document_id", "chunk_index", name="uq_ai_kb_chunk_doc_idx"),
    )
    op.create_index("ix_ai_kb_chunks_tenant_kb", "ai_kb_chunks", ["tenant_id", "kb_id"])

    op.create_table(
        "ai_memories",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("memory_type", sa.String(32), nullable=False),
        sa.Column("category", sa.String(24), nullable=False, server_default="SEMANTIC"),
        sa.Column("owner_user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("agent_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("run_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("app_code", sa.String(64), nullable=True),
        sa.Column("business_key", sa.String(128), nullable=True),
        sa.Column("entity_key", sa.String(128), nullable=True),
        sa.Column("content_redacted", sa.Text(), nullable=False),
        sa.Column("embedding_json", sa.JSON(), nullable=False),
        sa.Column("source_type", sa.String(32), nullable=False, server_default="USER_EXPLICIT"),
        sa.Column("source_run_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("importance_score", sa.Float(), nullable=False, server_default="0.5"),
        sa.Column("metadata_redacted", sa.JSON(), nullable=False),
        sa.Column("approved_by", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ai_memories_tenant_type_owner", "ai_memories", ["tenant_id", "memory_type", "owner_user_id"])
    op.create_index("ix_ai_memories_expires_at", "ai_memories", ["expires_at"])

    op.create_table(
        "ai_tool_registry",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("tool_code", sa.String(96), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("protocol", sa.String(24), nullable=False, server_default="REST"),
        sa.Column("endpoint_url", sa.String(512), nullable=False),
        sa.Column("http_method", sa.String(12), nullable=False, server_default="POST"),
        sa.Column("contract_schema", sa.JSON(), nullable=False),
        sa.Column("input_schema", sa.JSON(), nullable=False),
        sa.Column("output_schema", sa.JSON(), nullable=False),
        sa.Column("required_permissions", sa.JSON(), nullable=False),
        sa.Column("allowed_roles", sa.JSON(), nullable=False),
        sa.Column("allowed_app_codes", sa.JSON(), nullable=False),
        sa.Column("risk_level", sa.String(16), nullable=False, server_default="LOW"),
        sa.Column("rate_limit_rpm", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("timeout_seconds", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "tool_code", name="uq_ai_tool_reg_tenant_code"),
    )
    op.create_index("ix_ai_tool_reg_tenant_enabled", "ai_tool_registry", ["tenant_id", "enabled"])

    op.create_table(
        "ai_tool_tenant_grants",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("tool_id", sa.Uuid(as_uuid=True), sa.ForeignKey("ai_tool_registry.id", ondelete="CASCADE"), nullable=False),
        sa.Column("grantee_type", sa.String(16), nullable=False),
        sa.Column("grantee_id", sa.String(128), nullable=False),
        sa.Column("max_rpm_override", sa.Integer(), nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("granted_by", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "tool_id", "grantee_type", "grantee_id", name="uq_ai_tool_grant"),
    )
    op.create_index("ix_ai_tool_grants_tenant_tool", "ai_tool_tenant_grants", ["tenant_id", "tool_id"])

    op.create_table(
        "ai_rag_query_audits",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("query_hash", sa.String(64), nullable=False),
        sa.Column("query_redacted", sa.String(512), nullable=False),
        sa.Column("authorized_kb_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("result_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("vector_backend", sa.String(24), nullable=False, server_default="pg_hybrid"),
        sa.Column("rerank_used", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ai_rag_audits_tenant_created", "ai_rag_query_audits", ["tenant_id", "created_at"])
    op.create_index("ix_ai_rag_audits_trace", "ai_rag_query_audits", ["trace_id"])

    op.create_table(
        "ai_memory_audits",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("target_user_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("memory_type", sa.String(32), nullable=False, server_default="ALL"),
        sa.Column("affected_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("details_redacted", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ai_mem_audits_tenant_created", "ai_memory_audits", ["tenant_id", "created_at"])
    op.create_index("ix_ai_mem_audits_trace", "ai_memory_audits", ["trace_id"])

    op.create_table(
        "ai_tool_invoke_audits",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("tool_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("tool_code", sa.String(96), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trace_id", sa.String(64), nullable=False),
        sa.Column("protocol", sa.String(24), nullable=False, server_default="REST"),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("request_summary_redacted", sa.JSON(), nullable=False),
        sa.Column("error_message_redacted", sa.String(512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ai_tool_audits_tenant_created", "ai_tool_invoke_audits", ["tenant_id", "created_at"])
    op.create_index("ix_ai_tool_audits_trace", "ai_tool_invoke_audits", ["trace_id"])

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(
            "CREATE INDEX ix_ai_kb_chunks_content_fts ON ai_kb_chunks USING GIN (to_tsvector('simple', content));"
        )
        op.execute(
            """
            CREATE OR REPLACE FUNCTION eaop_m6_prevent_audit_mutation()
            RETURNS TRIGGER AS $$
            BEGIN
                RAISE EXCEPTION 'Table % is strictly append-only; UPDATE and DELETE are forbidden', TG_TABLE_NAME;
            END;
            $$ LANGUAGE plpgsql;
            """
        )
        for tbl in TENANT_RLS_TABLES:
            op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")
            op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;")
            op.execute(
                f"""
                CREATE POLICY rls_{tbl}_tenant_isolation ON {tbl}
                USING (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid)
                WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid);
                """
            )
        for tbl in APPEND_ONLY_TABLES:
            op.execute(
                f"""
                CREATE TRIGGER trg_{tbl}_append_only
                BEFORE UPDATE OR DELETE ON {tbl}
                FOR EACH ROW EXECUTE FUNCTION eaop_m6_prevent_audit_mutation();
                """
            )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for tbl in APPEND_ONLY_TABLES:
            op.execute(f"DROP TRIGGER IF EXISTS trg_{tbl}_append_only ON {tbl};")
        op.execute("DROP FUNCTION IF EXISTS eaop_m6_prevent_audit_mutation();")
        op.execute("DROP INDEX IF EXISTS ix_ai_kb_chunks_content_fts;")

    for tbl in reversed(TENANT_RLS_TABLES):
        op.drop_table(tbl)
