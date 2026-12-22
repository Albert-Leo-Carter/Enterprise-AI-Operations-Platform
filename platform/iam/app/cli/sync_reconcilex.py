"""Idempotent migration CLI syncing existing ReconcileX tenants/users/roles into EAOP IAM.

Preserves exact UUIDv7 IDs and existing Argon2id password_hash values so ReconcileX users
migrate seamlessly with ZERO password resets and full ForeignKey continuity.

Usage:
    python -m app.cli.sync_reconcilex \
        --reconcilex-db-url postgresql+psycopg://... \
        --hq-tenant-code group_hq
"""

from __future__ import annotations

import argparse
import asyncio
from uuid import UUID

from sqlalchemy import create_engine, select, text

from app.core.rls import apply_async_rls_context
from app.db.session import AsyncSessionLocal
from app.domains.tenant_service import _seed_tenant_roles_and_sod, ensure_canonical_catalog
from app.models.org import IAMOrgUnit, IAMTenantMembership, IAMUserOrgUnit
from app.models.platform import IAMTenant, IAMTenantApplication, IAMUser
from app.models.rbac import IAMUserRole


async def sync_from_reconcilex(*, reconcilex_db_url: str, hq_tenant_code: str | None = None) -> dict[str, int]:
    rx_engine = create_engine(reconcilex_db_url, future=True)
    synced_tenants = 0
    synced_users = 0
    synced_bindings = 0

    with rx_engine.connect() as rx_conn:
        rx_tenants = rx_conn.execute(
            text("SELECT id, tenant_code, name, status FROM tenants")
        ).fetchall()
        rx_users = rx_conn.execute(
            text("SELECT id, tenant_id, email, full_name, password_hash, is_active FROM users")
        ).fetchall()
        rx_user_roles = rx_conn.execute(
            text(
                "SELECT ur.tenant_id, ur.user_id, r.code "
                "FROM user_roles ur JOIN roles r ON r.id = ur.role_id"
            )
        ).fetchall()

    async with AsyncSessionLocal() as session:
        apps_map, perms_map = await ensure_canonical_catalog(session)
        hq_tenant = None
        if hq_tenant_code:
            hq_tenant = await session.scalar(
                select(IAMTenant).where(
                    IAMTenant.tenant_code == hq_tenant_code.strip(),
                    IAMTenant.tenant_type == "GROUP_HQ",
                )
            )

        tenant_roles_cache: dict[UUID, dict] = {}
        tenant_root_org_cache: dict[UUID, UUID] = {}

        for tid_raw, tcode, tname, tstatus in rx_tenants:
            tid = UUID(str(tid_raw))
            tenant = await session.scalar(select(IAMTenant).where(IAMTenant.tenant_code == tcode))
            if not tenant:
                tenant = IAMTenant(
                    id=tid,
                    tenant_code=tcode,
                    name=tname,
                    tenant_type="SUBSIDIARY",
                    parent_tenant_id=hq_tenant.id if hq_tenant else None,
                    status=tstatus if tstatus in ("PENDING_REVIEW", "ACTIVE", "SUSPENDED", "ARCHIVED") else "ACTIVE",
                    is_system_tenant=False,
                )
                session.add(tenant)
                await session.flush()
                for app_code in ("eaop_iam", "reconcilex"):
                    session.add(
                        IAMTenantApplication(
                            tenant_id=tenant.id,
                            app_id=apps_map[app_code].id,
                            status="ACTIVE",
                        )
                    )
                synced_tenants += 1

            await apply_async_rls_context(session, tenant.id, allow_switch=True)
            roles_map = await _seed_tenant_roles_and_sod(
                session, tenant_id=tenant.id, perms_map=perms_map, tenant_type=tenant.tenant_type
            )
            tenant_roles_cache[tenant.id] = roles_map

            root_org = await session.scalar(
                select(IAMOrgUnit)
                .where(IAMOrgUnit.tenant_id == tenant.id)
                .order_by(IAMOrgUnit.depth.asc())
            )
            if not root_org:
                root_org = IAMOrgUnit(
                    tenant_id=tenant.id,
                    parent_id=None,
                    org_code="HQ",
                    name=f"{tenant.name}总部",
                    org_type="SUBSIDIARY",
                    org_path="/",
                    depth=0,
                    sort_order=0,
                    status="ACTIVE",
                )
                session.add(root_org)
                await session.flush()
                root_org.org_path = f"/{root_org.id}/"
            tenant_root_org_cache[tenant.id] = root_org.id

        # Map old ReconcileX user_id -> IAM user_id (preserving UUIDv7 where email is unique)
        rx_to_iam_user: dict[UUID, UUID] = {}
        for uid_raw, tid_raw, email, full_name, pwd_hash, is_active in rx_users:
            uid = UUID(str(uid_raw))
            tid = UUID(str(tid_raw))
            email_norm = str(email).strip().lower()
            user = await session.scalar(select(IAMUser).where(IAMUser.email == email_norm))
            if not user:
                user = IAMUser(
                    id=uid,
                    email=email_norm,
                    display_name=str(full_name).strip(),
                    password_hash=str(pwd_hash),  # Preserve Argon2id hash: ZERO password reset!
                    identity_type="HUMAN",
                    home_tenant_id=tid,
                    status="ACTIVE" if is_active else "DISABLED",
                )
                session.add(user)
                await session.flush()
                synced_users += 1
            rx_to_iam_user[uid] = user.id

            await apply_async_rls_context(session, tid, allow_switch=True)
            mem = await session.scalar(
                select(IAMTenantMembership).where(
                    IAMTenantMembership.tenant_id == tid, IAMTenantMembership.user_id == user.id
                )
            )
            if not mem:
                session.add(
                    IAMTenantMembership(
                        tenant_id=tid,
                        user_id=user.id,
                        status="ACTIVE" if is_active else "SUSPENDED",
                    )
                )
            org_link = await session.scalar(
                select(IAMUserOrgUnit).where(
                    IAMUserOrgUnit.tenant_id == tid, IAMUserOrgUnit.user_id == user.id
                )
            )
            if not org_link and tid in tenant_root_org_cache:
                session.add(
                    IAMUserOrgUnit(
                        tenant_id=tid,
                        user_id=user.id,
                        org_unit_id=tenant_root_org_cache[tid],
                        is_primary=True,
                    )
                )

        for tid_raw, uid_raw, role_code in rx_user_roles:
            tid = UUID(str(tid_raw))
            iam_uid = rx_to_iam_user.get(UUID(str(uid_raw)))
            if not iam_uid or tid not in tenant_roles_cache:
                continue
            role = tenant_roles_cache[tid].get(str(role_code))
            if not role:
                continue
            await apply_async_rls_context(session, tid, allow_switch=True)
            exists = await session.scalar(
                select(IAMUserRole).where(
                    IAMUserRole.tenant_id == tid,
                    IAMUserRole.user_id == iam_uid,
                    IAMUserRole.role_id == role.id,
                    IAMUserRole.org_scope_key == "*",
                )
            )
            if not exists:
                session.add(
                    IAMUserRole(
                        tenant_id=tid,
                        user_id=iam_uid,
                        role_id=role.id,
                        org_unit_id=None,
                        org_scope_key="*",
                        data_scope="ALL_TENANT",
                    )
                )
                synced_bindings += 1

        await session.commit()

    return {
        "synced_tenants": synced_tenants,
        "synced_users": synced_users,
        "synced_role_bindings": synced_bindings,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Idempotently migrate ReconcileX identities into EAOP IAM.")
    parser.add_argument("--reconcilex-db-url", required=True)
    parser.add_argument("--hq-tenant-code", default=None)
    args = parser.parse_args()
    res = asyncio.run(
        sync_from_reconcilex(
            reconcilex_db_url=args.reconcilex_db_url,
            hq_tenant_code=args.hq_tenant_code,
        )
    )
    print(f"OK: {res}")


if __name__ == "__main__":
    main()
