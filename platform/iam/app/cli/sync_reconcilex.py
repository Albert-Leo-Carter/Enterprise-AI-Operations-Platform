"""Idempotent, tenant-scoped migration CLI syncing ReconcileX identities into EAOP IAM.

Security & Data Governance Guarantees:
1. Requires explicit `--tenant-code` filter(s); NEVER blindly merges all historical tenants.
2. Uses `(tenant_id, user_id)` as the canonical source identity key.
3. Fail-closed duplicate-email guard: refuses to merge users across different tenants by email.
4. Preserves exact UUIDv7 tenant/user IDs and existing Argon2id password_hash (ZERO password resets).
5. Emits a non-secret structured JSON mapping report (never prints password hashes).

Usage:
    python -m app.cli.sync_reconcilex \
        --reconcilex-db-url postgresql+psycopg://... \
        --tenant-code prod_v11_1797759816 \
        --hq-tenant-code group_hq \
        --backfill-reconcilex-mapping
"""

from __future__ import annotations

import argparse
import asyncio
import json
from uuid import UUID

from sqlalchemy import create_engine, select, text

from app.core.rls import apply_async_rls_context
from app.db.session import AsyncSessionLocal
from app.domains.tenant_service import _seed_tenant_roles_and_sod, ensure_canonical_catalog
from app.models.org import IAMOrgUnit, IAMTenantMembership, IAMUserOrgUnit
from app.models.platform import IAMTenant, IAMTenantApplication, IAMUser
from app.models.rbac import IAMUserRole


async def sync_from_reconcilex(
    *,
    reconcilex_db_url: str,
    tenant_codes: list[str],
    hq_tenant_code: str | None = None,
    backfill_reconcilex_mapping: bool = False,
) -> dict:
    clean_codes = sorted({c.strip() for c in tenant_codes if c and c.strip()})
    if not clean_codes:
        raise ValueError("At least one explicit --tenant-code is required to prevent accidental cross-tenant merge")

    rx_engine = create_engine(reconcilex_db_url, future=True)
    try:
        return await _sync_from_reconcilex_with_engine(
            rx_engine=rx_engine,
            clean_codes=clean_codes,
            hq_tenant_code=hq_tenant_code,
            backfill_reconcilex_mapping=backfill_reconcilex_mapping,
        )
    finally:
        rx_engine.dispose()


async def _sync_from_reconcilex_with_engine(
    *,
    rx_engine,
    clean_codes: list[str],
    hq_tenant_code: str | None,
    backfill_reconcilex_mapping: bool,
) -> dict:
    with rx_engine.connect() as rx_conn:
        rx_tenants = rx_conn.execute(
            text("SELECT id, tenant_code, name, status FROM tenants WHERE tenant_code = ANY(:codes)")
            if rx_engine.dialect.name == "postgresql"
            else text(
                "SELECT id, tenant_code, name, status FROM tenants WHERE tenant_code IN ("
                + ",".join(f":c{i}" for i in range(len(clean_codes)))
                + ")"
            ),
            {"codes": clean_codes}
            if rx_engine.dialect.name == "postgresql"
            else {f"c{i}": c for i, c in enumerate(clean_codes)},
        ).fetchall()

        found_codes = {str(r[1]) for r in rx_tenants}
        missing_codes = sorted(set(clean_codes) - found_codes)
        if missing_codes:
            raise RuntimeError(f"Requested ReconcileX tenant_code(s) not found: {', '.join(missing_codes)}")

        tenant_ids = [UUID(str(r[0])) for r in rx_tenants]
        tid_params = {f"t{i}": str(t) for i, t in enumerate(tenant_ids)}
        tid_in = ",".join(f":t{i}" for i in range(len(tenant_ids)))

        rx_users = rx_conn.execute(
            text(
                f"SELECT id, tenant_id, email, full_name, password_hash, is_active "
                f"FROM users WHERE tenant_id IN ({tid_in}) ORDER BY created_at ASC"
            ),
            tid_params,
        ).fetchall()

        rx_user_roles = rx_conn.execute(
            text(
                f"SELECT ur.tenant_id, ur.user_id, r.code "
                f"FROM user_roles ur JOIN roles r ON r.id = ur.role_id "
                f"WHERE ur.tenant_id IN ({tid_in})"
            ),
            tid_params,
        ).fetchall()

    synced_tenants = 0
    synced_users = 0
    synced_bindings = 0
    skipped_non_argon2 = 0
    report_tenants: list[dict] = []
    report_users: list[dict] = []

    async with AsyncSessionLocal() as session:
        apps_map, perms_map = await ensure_canonical_catalog(session)
        hq_tenant = None
        if hq_tenant_code:
            hq_tenant = await session.scalar(
                select(IAMTenant).where(
                    IAMTenant.tenant_code == hq_tenant_code.strip(),
                    IAMTenant.tenant_type == "GROUP_HQ",
                    IAMTenant.status == "ACTIVE",
                )
            )
            if not hq_tenant:
                raise RuntimeError(f"Supervising GROUP_HQ tenant '{hq_tenant_code}' not found or inactive")

        tenant_roles_cache: dict[UUID, dict] = {}
        tenant_root_org_cache: dict[UUID, UUID] = {}

        for tid_raw, tcode, tname, tstatus in rx_tenants:
            tid = UUID(str(tid_raw))
            tenant = await session.scalar(select(IAMTenant).where(IAMTenant.id == tid))
            if not tenant:
                existing_code = await session.scalar(select(IAMTenant).where(IAMTenant.tenant_code == str(tcode)))
                if existing_code and existing_code.id != tid:
                    raise RuntimeError(
                        f"Tenant code '{tcode}' already exists in IAM with a different UUID ({existing_code.id} != {tid})"
                    )
                tenant = IAMTenant(
                    id=tid,
                    tenant_code=str(tcode),
                    name=str(tname),
                    tenant_type="SUBSIDIARY",
                    parent_tenant_id=hq_tenant.id if hq_tenant else None,
                    status=str(tstatus)
                    if str(tstatus) in ("PENDING_REVIEW", "ACTIVE", "SUSPENDED", "ARCHIVED")
                    else "ACTIVE",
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
            elif hq_tenant and tenant.parent_tenant_id is None and tenant.tenant_type == "SUBSIDIARY":
                tenant.parent_tenant_id = hq_tenant.id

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
            report_tenants.append(
                {
                    "tenant_id": str(tenant.id),
                    "tenant_code": tenant.tenant_code,
                    "tenant_type": tenant.tenant_type,
                    "parent_tenant_id": str(tenant.parent_tenant_id) if tenant.parent_tenant_id else None,
                }
            )

        roles_by_source_key: dict[tuple[UUID, UUID], list[str]] = {}
        for tid_raw, uid_raw, role_code in rx_user_roles:
            roles_by_source_key.setdefault((UUID(str(tid_raw)), UUID(str(uid_raw))), []).append(str(role_code))

        # Source identity strictly keyed by (tenant_id, user_id); NEVER merge different tenants' duplicate emails
        synced_user_pairs: list[tuple[UUID, UUID]] = []
        for uid_raw, tid_raw, email, full_name, pwd_hash, is_active in rx_users:
            uid = UUID(str(uid_raw))
            tid = UUID(str(tid_raw))
            email_norm = str(email).strip().lower()
            pwd_hash_str = str(pwd_hash)
            if not pwd_hash_str.startswith("$argon2id$"):
                skipped_non_argon2 += 1
                continue

            user_by_id = await session.scalar(select(IAMUser).where(IAMUser.id == uid))
            user_by_email = await session.scalar(select(IAMUser).where(IAMUser.email == email_norm))
            if user_by_email and user_by_email.id != uid:
                raise RuntimeError(
                    f"Duplicate email conflict detected for '{email_norm}': IAM user {user_by_email.id} "
                    f"(home_tenant={user_by_email.home_tenant_id}) != ReconcileX source ({tid}, {uid}). "
                    "Refusing to merge accounts across tenants."
                )

            if not user_by_id:
                user = IAMUser(
                    id=uid,
                    email=email_norm,
                    display_name=str(full_name).strip(),
                    password_hash=pwd_hash_str,  # Exact Argon2id hash preserved: ZERO password resets!
                    identity_type="HUMAN",
                    home_tenant_id=tid,
                    status="ACTIVE" if is_active else "DISABLED",
                )
                session.add(user)
                await session.flush()
                synced_users += 1
            else:
                user = user_by_id
                if user.home_tenant_id != tid:
                    raise RuntimeError(
                        f"User UUID {uid} belongs to different home_tenant_id ({user.home_tenant_id} != {tid})"
                    )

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

            src_roles = sorted(set(roles_by_source_key.get((tid, uid), [])))
            for role_code in src_roles:
                role = tenant_roles_cache[tid].get(role_code)
                if not role:
                    continue
                exists = await session.scalar(
                    select(IAMUserRole).where(
                        IAMUserRole.tenant_id == tid,
                        IAMUserRole.user_id == user.id,
                        IAMUserRole.role_id == role.id,
                        IAMUserRole.org_scope_key == "*",
                    )
                )
                if not exists:
                    session.add(
                        IAMUserRole(
                            tenant_id=tid,
                            user_id=user.id,
                            role_id=role.id,
                            org_unit_id=None,
                            org_scope_key="*",
                            data_scope="ALL_TENANT",
                        )
                    )
                    synced_bindings += 1

            synced_user_pairs.append((tid, uid))
            report_users.append(
                {
                    "tenant_id": str(tid),
                    "user_id": str(uid),
                    "iam_user_id": str(user.id),
                    "email": email_norm,
                    "uuid_preserved": str(user.id) == str(uid),
                    "argon2id_preserved": user.password_hash == pwd_hash_str,
                    "roles": src_roles,
                }
            )

        await session.commit()

    # Optional safe backfill of nullable iam_tenant_id / iam_user_id on ReconcileX (NEVER alters id or password_hash!)
    backfilled_tenants = 0
    backfilled_users = 0
    if backfill_reconcilex_mapping:
        with rx_engine.begin() as rx_conn:
            for t in report_tenants:
                res = rx_conn.execute(
                    text("UPDATE tenants SET iam_tenant_id = :tid WHERE id = :tid AND iam_tenant_id IS NULL"),
                    {"tid": t["tenant_id"]},
                )
                backfilled_tenants += res.rowcount or 0
            for tid, uid in synced_user_pairs:
                if rx_engine.dialect.name == "postgresql":
                    rx_conn.execute(
                        text("SELECT set_config('app.current_tenant_id', :tid, true)"),
                        {"tid": str(tid)},
                    )
                res = rx_conn.execute(
                    text(
                        "UPDATE users SET iam_user_id = :uid "
                        "WHERE tenant_id = :tid AND id = :uid AND iam_user_id IS NULL"
                    ),
                    {"tid": str(tid), "uid": str(uid)},
                )
                backfilled_users += res.rowcount or 0

    return {
        "synced_tenants": synced_tenants,
        "synced_users": synced_users,
        "synced_role_bindings": synced_bindings,
        "skipped_non_argon2": skipped_non_argon2,
        "backfilled_reconcilex_tenants": backfilled_tenants,
        "backfilled_reconcilex_users": backfilled_users,
        "tenants": report_tenants,
        "users": report_users,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Tenant-scoped ReconcileX -> EAOP IAM identity sync CLI.")
    parser.add_argument("--reconcilex-db-url", required=True)
    parser.add_argument(
        "--tenant-code",
        action="append",
        required=True,
        dest="tenant_codes",
        help="Explicit ReconcileX tenant_code to sync (repeatable; prevents accidental multi-tenant email merges)",
    )
    parser.add_argument("--hq-tenant-code", default=None)
    parser.add_argument("--backfill-reconcilex-mapping", action="store_true")
    args = parser.parse_args()
    report = asyncio.run(
        sync_from_reconcilex(
            reconcilex_db_url=args.reconcilex_db_url,
            tenant_codes=args.tenant_codes,
            hq_tenant_code=args.hq_tenant_code,
            backfill_reconcilex_mapping=args.backfill_reconcilex_mapping,
        )
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
