"""Idempotent demo seed script populating ReconcileX with sample 3-way commerce data.

Strictly restricted to `APP_ENV in ("development", "testing")` to prevent accidental
demo-account provisioning in staging or production environments.

Creates tenant `demo_shop` with 4 role accounts (password from DEMO_SEED_PASSWORD,
defaulting to a local dev-only password):
- admin@demo.com      (TENANT_ADMIN)
- operator@demo.com   (RECON_OPERATOR)
- approver@demo.com   (FINANCE_APPROVER)
- director@demo.com   (SENIOR_APPROVER)

Imports apps/reconcilex/samples/*.csv, configures ORDER_PAYMENT / PAYMENT_ERP / THREE_WAY rules,
and executes an initial reconciliation job so the local dev UI opens with live data.
"""

from __future__ import annotations

import asyncio
from datetime import date
import os
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

from app.core.tenant import apply_async_rls_context
from app.db.base import Base
from app.db.session import AsyncSessionLocal, async_engine
from app.core.config import get_settings
import app.models  # noqa: F401
from app.models.tenant import Tenant, User
from app.schemas.auth import BootstrapTenantRequest, CreateUserRequest
from app.schemas.data_source import DataSourceCreate
from app.schemas.mapping import MappingTemplateCreate
from app.schemas.reconciliation import ReconciliationJobCreate, ReconciliationRuleCreate
from app.services import auth_service, data_source_service, import_service, recon_service

SAMPLES_DIR = Path(__file__).resolve().parents[3] / "samples"
DEMO_TENANT_CODE = "demo_shop"
DEMO_PASSWORD = os.getenv("DEMO_SEED_PASSWORD", "DemoPass123!")


async def seed_demo() -> None:
    settings = get_settings()
    if settings.APP_ENV.lower() not in ("development", "testing"):
        raise RuntimeError(
            f"seed_demo is strictly forbidden outside development/testing (APP_ENV={settings.APP_ENV!r}). "
            "Use `python -m app.cli.init_tenant` to provision production tenants safely."
        )
    if settings.DATABASE_URL.startswith("sqlite"):
        async with async_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as session:
        await auth_service.ensure_canonical_roles(session)
        await session.commit()

        existing = await session.scalar(select(Tenant).where(Tenant.tenant_code == DEMO_TENANT_CODE))
        if existing:
            print(f"Demo tenant '{DEMO_TENANT_CODE}' already exists (id={existing.id}). Skipping seed.")
            return

        admin_profile = await auth_service.bootstrap_tenant_via_cli(
            session,
            BootstrapTenantRequest(
                tenant_code=DEMO_TENANT_CODE,
                tenant_name="示例电商企业（ReconcileX Demo）",
                admin_email="admin@demo.com",
                admin_name="张管理",
                admin_password=DEMO_PASSWORD,
            ),
        )
        tid = admin_profile.tenant_id
        await apply_async_rls_context(session, tid)

        # Create role accounts
        for email, name, role in (
            ("operator@demo.com", "李专员", "RECON_OPERATOR"),
            ("approver@demo.com", "王主管", "FINANCE_APPROVER"),
            ("director@demo.com", "陈总监", "SENIOR_APPROVER"),
        ):
            await auth_service.create_tenant_user(
                session,
                tenant_id=tid,
                payload=CreateUserRequest(
                    email=email, full_name=name, password=DEMO_PASSWORD, role_codes=[role]
                ),
            )

        op_user = await session.scalar(
            select(User).where(User.tenant_id == tid, User.email == "operator@demo.com")
        )
        op_id = op_user.id

        # Create OMS / Payment / ERP data sources
        oms = await data_source_service.create_data_source(
            session,
            tenant_id=tid,
            payload=DataSourceCreate(code="OMS_MAIN", name="主商城订单系统", system_type="ORDER"),
        )
        pay = await data_source_service.create_data_source(
            session,
            tenant_id=tid,
            payload=DataSourceCreate(code="PAY_ALIPAY", name="支付宝清结算", system_type="PAYMENT"),
        )
        erp = await data_source_service.create_data_source(
            session,
            tenant_id=tid,
            payload=DataSourceCreate(code="ERP_KINGDEE", name="金蝶 ERP 出库", system_type="ERP"),
        )

        # Create mapping templates
        oms_tpl = await data_source_service.create_mapping_template(
            session,
            tenant_id=tid,
            payload=MappingTemplateCreate(
                data_source_id=oms.id,
                name="主商城订单 CSV 模板",
                file_format="CSV",
                header_row_index=0,
                column_mappings={
                    "business_key": "order_no",
                    "external_ref_key": "pay_trade_no",
                    "trans_type": "trans_type",
                    "gross_amount": "amount",
                    "fee_amount": "fee",
                    "raw_status": "status",
                    "biz_time": "paid_at",
                    "counterparty_id": "shop_id",
                },
                status_mappings={"PAID": "PAID", "CANCELLED": "CANCELLED", "REFUNDED": "REFUNDED"},
            ),
        )
        pay_tpl = await data_source_service.create_mapping_template(
            session,
            tenant_id=tid,
            payload=MappingTemplateCreate(
                data_source_id=pay.id,
                name="支付宝账单 CSV 模板",
                file_format="CSV",
                header_row_index=0,
                column_mappings={
                    "business_key": "pay_trade_no",
                    "parent_business_key": "order_no",
                    "trans_type": "trans_type",
                    "gross_amount": "amount",
                    "fee_amount": "fee",
                    "raw_status": "status",
                    "biz_time": "settled_at",
                    "counterparty_id": "merchant_id",
                },
                status_mappings={"SUCCESS": "PAID", "REFUNDED": "REFUNDED"},
            ),
        )
        erp_tpl = await data_source_service.create_mapping_template(
            session,
            tenant_id=tid,
            payload=MappingTemplateCreate(
                data_source_id=erp.id,
                name="金蝶 ERP 出库 CSV 模板",
                file_format="CSV",
                header_row_index=0,
                column_mappings={
                    "business_key": "erp_doc_no",
                    "parent_business_key": "order_no",
                    "external_ref_key": "pay_trade_no",
                    "trans_type": "trans_type",
                    "gross_amount": "amount",
                    "raw_status": "status",
                    "biz_time": "posted_at",
                    "counterparty_id": "warehouse_id",
                },
                status_mappings={"SHIPPED": "SHIPPED"},
            ),
        )

        # Import sample CSVs
        b_oms = await import_service.upload_and_import_batch(
            session,
            tenant_id=tid,
            user_id=op_id,
            data_source_id=oms.id,
            mapping_template_id=oms_tpl.id,
            business_date_start=date(2026, 12, 15),
            business_date_end=date(2026, 12, 15),
            file_name="orders_20261215.csv",
            file_bytes=(SAMPLES_DIR / "orders_20261215.csv").read_bytes(),
            idempotency_key=f"seed-oms-{uuid4().hex[:8]}",
        )
        b_pay = await import_service.upload_and_import_batch(
            session,
            tenant_id=tid,
            user_id=op_id,
            data_source_id=pay.id,
            mapping_template_id=pay_tpl.id,
            business_date_start=date(2026, 12, 15),
            business_date_end=date(2026, 12, 15),
            file_name="payments_20261215.csv",
            file_bytes=(SAMPLES_DIR / "payments_20261215.csv").read_bytes(),
            idempotency_key=f"seed-pay-{uuid4().hex[:8]}",
        )
        b_erp = await import_service.upload_and_import_batch(
            session,
            tenant_id=tid,
            user_id=op_id,
            data_source_id=erp.id,
            mapping_template_id=erp_tpl.id,
            business_date_start=date(2026, 12, 15),
            business_date_end=date(2026, 12, 15),
            file_name="erp_20261215.csv",
            file_bytes=(SAMPLES_DIR / "erp_20261215.csv").read_bytes(),
            idempotency_key=f"seed-erp-{uuid4().hex[:8]}",
        )

        # Create rules: ORDER_PAYMENT, PAYMENT_ERP, THREE_WAY
        await recon_service.create_rule(
            session,
            tenant_id=tid,
            payload=ReconciliationRuleCreate(
                name="订单 vs 支付（两方主核对）",
                recon_scope="ORDER_PAYMENT",
                left_source_id=oms.id,
                right_source_id=pay.id,
                amount_tolerance="0.0100",
            ),
        )
        await recon_service.create_rule(
            session,
            tenant_id=tid,
            payload=ReconciliationRuleCreate(
                name="支付 vs ERP（资金入账核销）",
                recon_scope="PAYMENT_ERP",
                left_source_id=pay.id,
                right_source_id=erp.id,
                match_key_config={"s1_left_key": "business_key", "s1_right_key": "external_ref_key"},
            ),
        )
        tw_rule = await recon_service.create_rule(
            session,
            tenant_id=tid,
            payload=ReconciliationRuleCreate(
                name="订单 ↔ 支付 ↔ ERP（三方联合核对）",
                recon_scope="THREE_WAY",
                left_source_id=oms.id,
                right_source_id=pay.id,
                third_source_id=erp.id,
                amount_tolerance="0.0100",
            ),
        )

        job = await recon_service.create_and_run_job(
            session,
            tenant_id=tid,
            user_id=op_id,
            payload=ReconciliationJobCreate(
                rule_id=tw_rule.id,
                biz_date_start=date(2026, 12, 15),
                biz_date_end=date(2026, 12, 15),
                input_batch_ids={"left": [b_oms.id], "right": [b_pay.id], "third": [b_erp.id]},
            ),
            idempotency_key=f"seed-job-{uuid4().hex[:8]}",
        )
        print(
            f"Seeded '{DEMO_TENANT_CODE}': job={job.id} status={job.status} "
            f"matched={job.matched_count} exceptions={job.exception_count}"
        )


def main() -> None:
    asyncio.run(seed_demo())


if __name__ == "__main__":
    main()
