"""Idempotent, tenant-scoped migration CLI syncing ReconcileX identities into EAOP IAM.

Security & Data Governance Guarantees (QSR W2 — IAM-CLI-01 / IAM-CLI-02 / IAM-CLI-03):
1. Requires explicit `--tenant-code` filter(s) and enforces optional allowlist (`--allowed-tenant-code`
   or `EAOP_SYNC_ALLOWED_TENANTS`); refuses reserved `platform` or unauthorized tenant codes.
2. Reads source ReconcileX PostgreSQL 16 tables per tenant inside an independent transaction with
   `eaop_platform_core.rls.apply_sync_rls_context(rx_tx, tid)` — ZERO superuser, ZERO BYPASSRLS,
   ZERO disabling of FORCE ROW LEVEL SECURITY.
3. Fail-closed zero-user guard: aborts with full rollback if a requested tenant returns 0 valid users
   (prevents silent creation of empty tenants under RLS misconfiguration).
4. Uses `(tenant_id, user_id)` as the canonical identity key; refuses to merge duplicate emails
   across distinct tenants or UUIDs.
5. Preserves exact UUIDv7 tenant/user IDs and Argon2id password_hash (ZERO forced password resets).
6. Reuses IAM domain validation (`is_human_assignable`, tenant-tier scope, and static SoD policies).
7. Re-runs remain strictly idempotent while synchronizing user deactivation/reactivation, Argon2id
   password hash updates, and role additions/removals with immediate token_version bump, session
   revocation, AuthZ cache invalidation, and immutable IAM audit logging.
8. Supports `--dry-run` preflight validation (runs full RLS read & conflict/SoD checks without commit)
   and `--reconcilex-db-url-env` to avoid exposing database credentials in process command lines.

Usage:
    export RECONCILEX_SYNC_DB_URL="postgresql+psycopg://reconcilex_app:***@..."
    python -m app.cli.sync_reconcilex \
        --reconcilex-db-url-env RECONCILEX_SYNC_DB_URL \
        --tenant-code prod_v11_1797759816 \
        --hq-tenant-code group_hq \
        --dry-run
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from typing import Any
from uuid import UUID

from sqlalchemy import create_engine, delete, select, text


def _ensure_platform_core_importable() -> None:
    try:
        import eaop_platform_core.rls  # noqa: F401
        return
    except ModuleNotFoundError:
        repo_root = Path(__file__).resolve().parents[4]
        candidate = repo_root / "shared" / "platform_core"
        if candidate.is_dir() and str(candidate) not in sys.path:
            sys.path.insert(0, str(candidate))


_ensure_platform_core_importable()

from eaop_platform_core.rls import apply_sync_rls_context as apply_source_sync_rls_context  # noqa: E402

from app.core.exceptions import ForbiddenError, SodViolationError, ValidationError  # noqa: E402
from app.core.redis_store import (  # noqa: E402
    invalidate_tenant_authz_cache,
    publish_user_token_version,
    revoke_session_id,
)
from app.core.rls import apply_async_rls_context  # noqa: E402
from app.db.session import AsyncSessionLocal  # noqa: E402
from app.domains.audit_service import record_audit_log  # noqa: E402
from app.domains.catalog import PLATFORM_TENANT_CODE  # noqa: E402
from app.domains.rbac_service import enforce_static_sod  # noqa: E402
from app.domains.tenant_service import _seed_tenant_roles_and_sod, ensure_canonical_catalog  # noqa: E402
from app.models.org import IAMOrgUnit, IAMTenantMembership, IAMUserOrgUnit  # noqa: E402
from app.models.platform import IAMPermission, IAMTenant, IAMTenantApplication, IAMUser  # noqa: E402
from app.models.rbac import IAMRole, IAMRolePermission, IAMUserRole  # noqa: E402
from app.models.session import IAMRefreshSession  # noqa: E402

RECONCILEX_GRANT_SOURCE = "RECONCILEX_SYNC"


def _resolve_allowed_tenants(allowed_tenant_codes: list[str] | None) -> set[str] | None:
    if allowed_tenant_codes is not None:
        cleaned = {c.strip() for c in allowed_tenant_codes if c and c.strip()}
        return cleaned
    raw_env = os.getenv("EAOP_SYNC_ALLOWED_TENANTS", "").strip()
    if not raw_env:
        return None
    return {c.strip() for c in raw_env.split(",") if c.strip()}


def _validate_requested_tenant_codes(
    tenant_codes: list[str], *, allowed_tenant_codes: list[str] | None = None
) -> list[str]:
    clean_codes = sorted({c.strip() for c in tenant_codes if c and c.strip()})
    if not clean_codes:
        raise ValueError("At least one explicit --tenant-code is required to prevent accidental cross-tenant merge")
    if PLATFORM_TENANT_CODE in {c.lower() for c in clean_codes}:
        raise PermissionError(f"Reserved system tenant '{PLATFORM_TENANT_CODE}' cannot be synced from ReconcileX")

    allowlist = _resolve_allowed_tenants(allowed_tenant_codes)
    if allowlist is not None:
        unauthorized = sorted(set(clean_codes) - allowlist)
        if unauthorized:
            raise PermissionError(
                f"Unauthorized tenant_code(s) rejected by sync allowlist: {', '.join(unauthorized)}"
            )
    return clean_codes


def _read_reconcilex_tenants_and_identities(
    rx_engine: Any,
    *,
    clean_codes: list[str],
    allow_empty_tenant: bool = False,
) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    """Read source ReconcileX tenants and per-tenant users/roles under PG16 FORCE RLS.

    Each tenant's `users` and `user_roles` are queried inside an independent transaction that
    explicitly binds `app.current_tenant_id` via `eaop_platform_core.rls.apply_sync_rls_context`.
    """
    with rx_engine.connect() as rx_conn:
        if rx_engine.dialect.name == "postgresql":
            rx_tenants = list(
                rx_conn.execute(
                    text("SELECT id, tenant_code, name, status FROM tenants WHERE tenant_code = ANY(:codes)"),
                    {"codes": clean_codes},
                ).fetchall()
            )
        else:
            in_clause = ",".join(f":c{i}" for i in range(len(clean_codes)))
            rx_tenants = list(
                rx_conn.execute(
                    text(f"SELECT id, tenant_code, name, status FROM tenants WHERE tenant_code IN ({in_clause})"),
                    {f"c{i}": c for i, c in enumerate(clean_codes)},
                ).fetchall()
            )

    found_codes = {str(r[1]) for r in rx_tenants}
    missing_codes = sorted(set(clean_codes) - found_codes)
    if missing_codes:
        raise RuntimeError(f"Requested ReconcileX tenant_code(s) not found: {', '.join(missing_codes)}")

    rx_users: list[tuple[Any, ...]] = []
    rx_user_roles: list[tuple[Any, ...]] = []

    for tid_raw, tcode, _tname, tstatus in rx_tenants:
        tid = UUID(str(tid_raw))
        if str(tstatus).upper() in ("ARCHIVED", "DELETED"):
            raise PermissionError(f"Refusing to sync archived/deleted ReconcileX tenant '{tcode}' (status={tstatus})")

        is_pg_src = rx_engine.dialect.name == "postgresql"
        tid_param: Any = tid if is_pg_src else str(tid)
        # Independent transaction per tenant so transaction-local `set_config(..., true)` is strictly scoped
        with rx_engine.begin() as rx_tx:
            apply_source_sync_rls_context(rx_tx, tid)
            tenant_users = list(
                rx_tx.execute(
                    text(
                        "SELECT id, tenant_id, email, full_name, password_hash, is_active "
                        "FROM users WHERE tenant_id = :tid ORDER BY created_at ASC"
                    ),
                    {"tid": tid_param},
                ).fetchall()
            )
            tenant_roles = list(
                rx_tx.execute(
                    text(
                        "SELECT ur.tenant_id, ur.user_id, r.code "
                        "FROM user_roles ur JOIN roles r ON r.id = ur.role_id "
                        "WHERE ur.tenant_id = :tid"
                    ),
                    {"tid": tid_param},
                ).fetchall()
            )

        # Defense-in-depth scope check: never accept rows belonging to another tenant
        for row in tenant_users:
            if UUID(str(row[1])) != tid:
                raise RuntimeError(
                    f"Source RLS scope violation: expected tenant {tid} for '{tcode}', got row tenant {row[1]}"
                )
        for row in tenant_roles:
            if UUID(str(row[0])) != tid:
                raise RuntimeError(
                    f"Source RLS scope violation on user_roles: expected tenant {tid}, got {row[0]}"
                )

        if not tenant_users and not allow_empty_tenant:
            raise RuntimeError(
                f"Fail-closed abort: 0 users readable for ReconcileX tenant '{tcode}' ({tid}). "
                "Refusing to create an empty tenant (check source tenant data or PG16 FORCE RLS context)."
            )

        rx_users.extend(tenant_users)
        rx_user_roles.extend(tenant_roles)

    return rx_tenants, rx_users, rx_user_roles


async def _validate_sync_roles_for_user(
    session: Any,
    *,
    tenant_id: UUID,
    tenant_type: str,
    role_codes: list[str],
    tenant_roles_map: dict[str, IAMRole],
) -> list[IAMRole]:
    """Enforce IAM domain-layer role validity, is_human_assignable, scope, and static SoD."""
    cleaned = sorted({c.strip().upper() for c in role_codes if c and c.strip()})
    if not cleaned:
        return []

    resolved: list[IAMRole] = []
    missing: list[str] = []
    for code in cleaned:
        role = tenant_roles_map.get(code)
        if role is None or role.status != "ACTIVE":
            missing.append(code)
            continue
        if not role.is_human_assignable:
            raise ForbiddenError(f"Role '{role.code}' is not human-assignable and cannot be synced")
        if tenant_type != "PLATFORM" and role.role_scope == "PLATFORM":
            raise ForbiddenError(f"Platform role '{role.code}' cannot be synced into non-platform tenant")
        resolved.append(role)

    if missing:
        raise ValidationError(f"Unknown or inactive ReconcileX role code(s) for IAM sync: {', '.join(missing)}")

    perm_rows = (
        await session.execute(
            select(IAMPermission.code)
            .join(IAMRolePermission, IAMRolePermission.permission_id == IAMPermission.id)
            .where(
                IAMRolePermission.tenant_id == tenant_id,
                IAMRolePermission.role_id.in_([r.id for r in resolved]),
                IAMPermission.status == "ACTIVE",
            )
        )
    ).scalars().all()
    await enforce_static_sod(
        session,
        tenant_id=tenant_id,
        candidate_role_codes=set(cleaned),
        candidate_perm_codes=set(perm_rows),
    )
    return resolved


async def sync_from_reconcilex(
    *,
    reconcilex_db_url: str | None = None,
    tenant_codes: list[str],
    hq_tenant_code: str | None = None,
    backfill_reconcilex_mapping: bool = False,
    dry_run: bool = False,
    allowed_tenant_codes: list[str] | None = None,
    allow_empty_tenant: bool = False,
    rx_engine: Any = None,
    iam_session_factory: Any = None,
) -> dict[str, Any]:
    clean_codes = _validate_requested_tenant_codes(tenant_codes, allowed_tenant_codes=allowed_tenant_codes)

    owns_engine = rx_engine is None
    if owns_engine:
        if not reconcilex_db_url or not reconcilex_db_url.strip():
            raise ValueError("A ReconcileX database URL (via --reconcilex-db-url-env) or rx_engine is required")
        rx_engine = create_engine(reconcilex_db_url.strip(), future=True)

    try:
        return await _sync_from_reconcilex_with_engine(
            rx_engine=rx_engine,
            clean_codes=clean_codes,
            hq_tenant_code=hq_tenant_code,
            backfill_reconcilex_mapping=backfill_reconcilex_mapping,
            dry_run=dry_run,
            allow_empty_tenant=allow_empty_tenant,
            iam_session_factory=iam_session_factory or AsyncSessionLocal,
        )
    finally:
        if owns_engine:
            rx_engine.dispose()


async def _sync_from_reconcilex_with_engine(
    *,
    rx_engine: Any,
    clean_codes: list[str],
    hq_tenant_code: str | None,
    backfill_reconcilex_mapping: bool,
    dry_run: bool,
    allow_empty_tenant: bool,
    iam_session_factory: Any,
) -> dict[str, Any]:
    rx_tenants, rx_users, rx_user_roles = _read_reconcilex_tenants_and_identities(
        rx_engine,
        clean_codes=clean_codes,
        allow_empty_tenant=allow_empty_tenant,
    )

    # Pre-check intra-batch duplicate email across different tenants/UUIDs before any IAM write
    batch_email_owner: dict[str, tuple[UUID, UUID]] = {}
    valid_users_per_tenant: dict[UUID, int] = {UUID(str(r[0])): 0 for r in rx_tenants}
    for uid_raw, tid_raw, email, _full_name, pwd_hash, _is_active in rx_users:
        uid = UUID(str(uid_raw))
        tid = UUID(str(tid_raw))
        email_norm = str(email).strip().lower()
        if str(pwd_hash).startswith("$argon2id$"):
            valid_users_per_tenant[tid] = valid_users_per_tenant.get(tid, 0) + 1
        prev = batch_email_owner.get(email_norm)
        if prev is not None and prev != (tid, uid):
            raise RuntimeError(
                f"Duplicate email conflict detected in sync batch for '{email_norm}': "
                f"({prev[0]}, {prev[1]}) != ({tid}, {uid}). Refusing to merge accounts across tenants."
            )
        batch_email_owner[email_norm] = (tid, uid)

    if not allow_empty_tenant:
        for tid_raw, tcode, _tname, _tstatus in rx_tenants:
            tid = UUID(str(tid_raw))
            if valid_users_per_tenant.get(tid, 0) == 0:
                raise RuntimeError(
                    f"Fail-closed abort: 0 valid Argon2id users found for ReconcileX tenant '{tcode}' ({tid}). "
                    "Refusing to create an empty tenant."
                )

    synced_tenants = 0
    synced_users = 0
    updated_users = 0
    deactivated_users = 0
    synced_bindings = 0
    revoked_bindings = 0
    skipped_non_argon2 = 0
    report_tenants: list[dict[str, Any]] = []
    report_users: list[dict[str, Any]] = []
    synced_user_pairs: list[tuple[UUID, UUID]] = []

    post_commit_token_versions: list[tuple[UUID, int]] = []
    post_commit_revoked_sids: list[UUID] = []
    post_commit_invalidations: set[tuple[UUID, UUID]] = set()
    tenant_metrics: dict[UUID, dict[str, int]] = {}

    async with iam_session_factory() as session:
        try:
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

            tenant_roles_cache: dict[UUID, dict[str, IAMRole]] = {}
            tenant_root_org_cache: dict[UUID, UUID] = {}
            tenant_type_cache: dict[UUID, str] = {}

            for tid_raw, tcode, tname, tstatus in rx_tenants:
                tid = UUID(str(tid_raw))
                tenant_metrics[tid] = {
                    "synced_users": 0,
                    "updated_users": 0,
                    "deactivated_users": 0,
                    "synced_role_bindings": 0,
                    "revoked_role_bindings": 0,
                }
                tenant = await session.scalar(select(IAMTenant).where(IAMTenant.id == tid))
                if not tenant:
                    existing_code = await session.scalar(
                        select(IAMTenant).where(IAMTenant.tenant_code == str(tcode))
                    )
                    if existing_code and existing_code.id != tid:
                        raise RuntimeError(
                            f"Tenant code '{tcode}' already exists in IAM with a different UUID "
                            f"({existing_code.id} != {tid})"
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

                tenant_type_cache[tenant.id] = tenant.tenant_type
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

            now = datetime.now(timezone.utc)
            for uid_raw, tid_raw, email, full_name, pwd_hash, is_active in rx_users:
                uid = UUID(str(uid_raw))
                tid = UUID(str(tid_raw))
                email_norm = str(email).strip().lower()
                display_norm = str(full_name).strip()
                pwd_hash_str = str(pwd_hash)
                active_bool = bool(is_active)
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

                await apply_async_rls_context(session, tid, allow_switch=True)

                # Enforce domain-layer role validation (is_human_assignable + tenant scope + static SoD)
                src_roles = sorted({c.strip().upper() for c in roles_by_source_key.get((tid, uid), []) if c.strip()})
                validated_roles = await _validate_sync_roles_for_user(
                    session,
                    tenant_id=tid,
                    tenant_type=tenant_type_cache[tid],
                    role_codes=src_roles,
                    tenant_roles_map=tenant_roles_cache[tid],
                )

                user_mutated = False
                user_deactivated = False
                if not user_by_id:
                    user = IAMUser(
                        id=uid,
                        email=email_norm,
                        display_name=display_norm,
                        password_hash=pwd_hash_str,
                        identity_type="HUMAN",
                        home_tenant_id=tid,
                        status="ACTIVE" if active_bool else "DISABLED",
                    )
                    session.add(user)
                    await session.flush()
                    synced_users += 1
                    tenant_metrics[tid]["synced_users"] += 1
                else:
                    user = user_by_id
                    if user.home_tenant_id != tid:
                        raise RuntimeError(
                            f"User UUID {uid} belongs to different home_tenant_id ({user.home_tenant_id} != {tid})"
                        )
                    if user.display_name != display_norm:
                        user.display_name = display_norm
                        user_mutated = True
                    if user.password_hash != pwd_hash_str:
                        user.password_hash = pwd_hash_str
                        user.password_changed_at = now
                        user.token_version += 1
                        post_commit_token_versions.append((user.id, user.token_version))
                        user_mutated = True
                    desired_user_status = "ACTIVE" if active_bool else "DISABLED"
                    if user.status != desired_user_status:
                        user.status = desired_user_status
                        user_mutated = True
                        if not active_bool:
                            user_deactivated = True
                            user.token_version += 1
                            post_commit_token_versions.append((user.id, user.token_version))

                mem = await session.scalar(
                    select(IAMTenantMembership).where(
                        IAMTenantMembership.tenant_id == tid, IAMTenantMembership.user_id == user.id
                    )
                )
                desired_mem_status = "ACTIVE" if active_bool else "SUSPENDED"
                if not mem:
                    mem = IAMTenantMembership(
                        tenant_id=tid,
                        user_id=user.id,
                        status=desired_mem_status,
                    )
                    session.add(mem)
                    await session.flush()
                elif mem.status != desired_mem_status:
                    mem.status = desired_mem_status
                    mem.authz_version += 1
                    user_mutated = True
                    post_commit_invalidations.add((tid, user.id))
                    if not active_bool:
                        user_deactivated = True

                if not active_bool:
                    active_sessions = (
                        await session.execute(
                            select(IAMRefreshSession).where(
                                IAMRefreshSession.tenant_id == tid,
                                IAMRefreshSession.user_id == user.id,
                                IAMRefreshSession.status == "ACTIVE",
                            )
                        )
                    ).scalars().all()
                    for sess_row in active_sessions:
                        sess_row.status = "REVOKED"
                        sess_row.revoked_at = now
                        sess_row.revoke_reason = "RECONCILEX_SYNC_DEACTIVATED"
                        post_commit_revoked_sids.append(sess_row.id)
                    if active_sessions or user_deactivated:
                        post_commit_invalidations.add((tid, user.id))
                        if not any(u == user.id for u, _ in post_commit_token_versions):
                            user.token_version += 1
                            post_commit_token_versions.append((user.id, user.token_version))

                if user_mutated:
                    updated_users += 1
                    tenant_metrics[tid]["updated_users"] += 1
                if user_deactivated:
                    deactivated_users += 1
                    tenant_metrics[tid]["deactivated_users"] += 1
                    await record_audit_log(
                        session,
                        tenant_id=tid,
                        actor_type="SYSTEM",
                        actor_id="cli:sync_reconcilex",
                        action="RECONCILEX_SYNC_USER_DEACTIVATED",
                        resource_type="user",
                        resource_id=user.id,
                        after_state={
                            "user_status": user.status,
                            "membership_status": mem.status,
                            "token_version": user.token_version,
                        },
                        trace_id="cli:sync_reconcilex",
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

                # Synchronize tenant-wide role bindings (`org_scope_key == "*"`) idempotently:
                # IAM03: Track grant_source so re-runs ONLY revoke bindings previously granted by RECONCILEX_SYNC,
                # preserving independent MANUAL / PERSONNEL_CHANGE role assignments in IAM.
                existing_star_bindings = (
                    await session.execute(
                        select(IAMUserRole).where(
                            IAMUserRole.tenant_id == tid,
                            IAMUserRole.user_id == user.id,
                            IAMUserRole.org_scope_key == "*",
                        )
                    )
                ).scalars().all()
                existing_by_role_id = {b.role_id: b for b in existing_star_bindings}
                desired_role_ids = {r.id for r in validated_roles}

                bindings_changed = False
                for role in validated_roles:
                    if role.id not in existing_by_role_id:
                        session.add(
                            IAMUserRole(
                                tenant_id=tid,
                                user_id=user.id,
                                role_id=role.id,
                                org_unit_id=None,
                                org_scope_key="*",
                                data_scope="ALL_TENANT",
                                grant_source=RECONCILEX_GRANT_SOURCE,
                            )
                        )
                        synced_bindings += 1
                        tenant_metrics[tid]["synced_role_bindings"] += 1
                        bindings_changed = True

                removed_role_ids = [
                    rid
                    for rid, binding in existing_by_role_id.items()
                    if rid not in desired_role_ids and binding.grant_source == RECONCILEX_GRANT_SOURCE
                ]
                if removed_role_ids:
                    await session.execute(
                        delete(IAMUserRole).where(
                            IAMUserRole.tenant_id == tid,
                            IAMUserRole.user_id == user.id,
                            IAMUserRole.org_scope_key == "*",
                            IAMUserRole.grant_source == RECONCILEX_GRANT_SOURCE,
                            IAMUserRole.role_id.in_(removed_role_ids),
                        )
                    )
                    revoked_bindings += len(removed_role_ids)
                    tenant_metrics[tid]["revoked_role_bindings"] += len(removed_role_ids)
                    bindings_changed = True

                    # IAM04: Immediately bump token_version and revoke active refresh sessions on role revocation
                    # so pre-revocation Access & Refresh tokens are rejected consistently with sync guarantees.
                    if not any(u == user.id for u, _ in post_commit_token_versions):
                        user.token_version += 1
                        post_commit_token_versions.append((user.id, user.token_version))
                    revoke_sessions = (
                        await session.execute(
                            select(IAMRefreshSession).where(
                                IAMRefreshSession.tenant_id == tid,
                                IAMRefreshSession.user_id == user.id,
                                IAMRefreshSession.status == "ACTIVE",
                            )
                        )
                    ).scalars().all()
                    for sess_row in revoke_sessions:
                        sess_row.status = "REVOKED"
                        sess_row.revoked_at = now
                        sess_row.revoke_reason = "RECONCILEX_SYNC_ROLES_REVOKED"
                        post_commit_revoked_sids.append(sess_row.id)
                    await record_audit_log(
                        session,
                        tenant_id=tid,
                        actor_type="SYSTEM",
                        actor_id="cli:sync_reconcilex",
                        action="RECONCILEX_SYNC_ROLES_REVOKED",
                        resource_type="user",
                        resource_id=user.id,
                        after_state={
                            "revoked_role_count": len(removed_role_ids),
                            "revoked_sessions": len(revoke_sessions),
                            "token_version": user.token_version,
                        },
                        trace_id="cli:sync_reconcilex",
                    )

                if bindings_changed:
                    mem.authz_version += 1
                    post_commit_invalidations.add((tid, user.id))

                synced_user_pairs.append((tid, uid))
                report_users.append(
                    {
                        "tenant_id": str(tid),
                        "user_id": str(uid),
                        "iam_user_id": str(user.id),
                        "email": email_norm,
                        "status": user.status,
                        "membership_status": mem.status,
                        "uuid_preserved": str(user.id) == str(uid),
                        "argon2id_preserved": user.password_hash == pwd_hash_str,
                        "roles": src_roles,
                    }
                )

            if dry_run:
                await session.rollback()
            else:
                for t in report_tenants:
                    tid = UUID(t["tenant_id"])
                    await apply_async_rls_context(session, tid, allow_switch=True)
                    await record_audit_log(
                        session,
                        tenant_id=tid,
                        actor_type="SYSTEM",
                        actor_id="cli:sync_reconcilex",
                        action="RECONCILEX_IDENTITY_SYNC",
                        resource_type="tenant",
                        resource_id=tid,
                        after_state={
                            "tenant_code": t["tenant_code"],
                            "metrics": tenant_metrics.get(tid, {}),
                            "backfill_requested": backfill_reconcilex_mapping,
                        },
                        trace_id="cli:sync_reconcilex",
                    )
                await session.commit()
        except Exception:
            await session.rollback()
            raise

    # Publish Redis security invalidations strictly AFTER durable DB commit (never on dry-run)
    if not dry_run:
        for uid, ver in post_commit_token_versions:
            publish_user_token_version(uid, ver)
        for sid in post_commit_revoked_sids:
            revoke_session_id(sid)
        for tid, uid in post_commit_invalidations:
            invalidate_tenant_authz_cache(tid, uid)

    # Optional safe backfill of nullable iam_tenant_id / iam_user_id on ReconcileX (NEVER runs on dry-run!)
    backfilled_tenants = 0
    backfilled_users = 0
    if backfill_reconcilex_mapping and not dry_run:
        is_pg_src = rx_engine.dialect.name == "postgresql"
        for t in report_tenants:
            tid = UUID(t["tenant_id"])
            tid_param: Any = tid if is_pg_src else str(tid)
            with rx_engine.begin() as rx_tx:
                res = rx_tx.execute(
                    text("UPDATE tenants SET iam_tenant_id = :tid WHERE id = :tid AND iam_tenant_id IS NULL"),
                    {"tid": tid_param},
                )
                backfilled_tenants += res.rowcount or 0
                apply_source_sync_rls_context(rx_tx, tid)
                for pair_tid, uid in synced_user_pairs:
                    if pair_tid != tid:
                        continue
                    uid_param: Any = uid if is_pg_src else str(uid)
                    res_u = rx_tx.execute(
                        text(
                            "UPDATE users SET iam_user_id = :uid "
                            "WHERE tenant_id = :tid AND id = :uid AND iam_user_id IS NULL"
                        ),
                        {"tid": tid_param, "uid": uid_param},
                    )
                    backfilled_users += res_u.rowcount or 0

    return {
        "dry_run": dry_run,
        "synced_tenants": synced_tenants,
        "synced_users": synced_users,
        "updated_users": updated_users,
        "deactivated_users": deactivated_users,
        "synced_role_bindings": synced_bindings,
        "revoked_role_bindings": revoked_bindings,
        "skipped_non_argon2": skipped_non_argon2,
        "backfilled_reconcilex_tenants": backfilled_tenants,
        "backfilled_reconcilex_users": backfilled_users,
        "tenants": report_tenants,
        "users": report_users,
    }


def _resolve_cli_reconcilex_db_url(args: argparse.Namespace) -> str:
    if args.reconcilex_db_url_env:
        env_name = args.reconcilex_db_url_env.strip()
        val = os.getenv(env_name, "").strip()
        if not val:
            raise ValueError(f"Environment variable '{env_name}' is unset or empty")
        return val
    if args.reconcilex_db_url:
        print(
            "WARNING: --reconcilex-db-url exposes credentials in process args; "
            "prefer --reconcilex-db-url-env <ENV_VAR> in production.",
            file=sys.stderr,
        )
        return str(args.reconcilex_db_url).strip()
    raise ValueError("Specify --reconcilex-db-url-env <ENV_VAR> (recommended) to supply ReconcileX DB URL")


def main() -> None:
    parser = argparse.ArgumentParser(description="Tenant-scoped ReconcileX -> EAOP IAM identity sync CLI.")
    dsn_group = parser.add_mutually_exclusive_group(required=True)
    dsn_group.add_argument(
        "--reconcilex-db-url-env",
        default=None,
        help="Environment variable name holding the ReconcileX SQLAlchemy DB URL (recommended; avoids ps exposure)",
    )
    dsn_group.add_argument(
        "--reconcilex-db-url",
        default=None,
        help="Deprecated: inline ReconcileX DB URL (avoid in production; use --reconcilex-db-url-env)",
    )
    parser.add_argument(
        "--tenant-code",
        action="append",
        required=True,
        dest="tenant_codes",
        help="Explicit ReconcileX tenant_code to sync (repeatable; prevents accidental multi-tenant email merges)",
    )
    parser.add_argument(
        "--allowed-tenant-code",
        action="append",
        default=None,
        dest="allowed_tenant_codes",
        help="Optional explicit allowlist of authorized tenant_codes (also configurable via EAOP_SYNC_ALLOWED_TENANTS)",
    )
    parser.add_argument("--hq-tenant-code", default=None)
    parser.add_argument("--backfill-reconcilex-mapping", action="store_true")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Execute source PG16 RLS reads, duplicate-email & SoD validations without committing writes",
    )
    args = parser.parse_args()
    db_url = _resolve_cli_reconcilex_db_url(args)
    report = asyncio.run(
        sync_from_reconcilex(
            reconcilex_db_url=db_url,
            tenant_codes=args.tenant_codes,
            hq_tenant_code=args.hq_tenant_code,
            backfill_reconcilex_mapping=args.backfill_reconcilex_mapping,
            dry_run=args.dry_run,
            allowed_tenant_codes=args.allowed_tenant_codes,
        )
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
