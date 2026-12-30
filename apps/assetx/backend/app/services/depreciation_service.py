"""Domain 2: Deterministic Depreciation Engine & Multi-Currency Ledger (`/api/v1/assetx/depreciation`).

Accounting guarantees:
- Strict deterministic `Decimal(18, 6)` with `ROUND_HALF_EVEN` (Banker's rounding).
- Supports `STRAIGHT_LINE` and `DOUBLE_DECLINING` balance methods, never depreciating below `salvage_value`.
- Multi-currency totals strictly grouped by ISO currency via `Money` / `sum_money_by_currency` (cross-currency addition raises 400 `ASSETX_CURRENCY_MISMATCH`).
- Idempotent monthly accrual via `Idempotency-Key`:
  - Same key + identical canonical payload SHA-256 -> HTTP 200 replay (`idempotent_replay: true`), zero duplicate ledger entries.
  - Same key + different payload -> HTTP 409 `ASSETX_IDEMPOTENCY_CONFLICT`.
- Entries written to append-only `assetx_depreciation_entries` (PG16 `BEFORE UPDATE OR DELETE` trigger).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AssetXErrorCode, BadRequestError, ConflictError
from app.core.iam_auth import AssetXIdentity
from app.core.ids import canonical_sha256, utcnow
from app.core.money import ZERO6, Money, sum_money_by_currency, to_decimal6
from app.core.rls import bind_rls_context
from app.models.assetx_models import DepreciationEntry, DepreciationRun, EnterpriseAsset
from app.schemas.depreciation import DepreciationRunRequest
from app.services.asset_service import ensure_asset_not_disposed
from app.services.audit_service import record_audit_event
from app.telemetry.metrics import ASSETX_DEPRECIATION_RUNS_TOTAL


def compute_monthly_depreciation(
    *,
    acquisition_cost: Decimal,
    salvage_value: Decimal,
    opening_nbv: Decimal,
    useful_life_months: int,
    method: str,
) -> Decimal:
    """Deterministic monthly depreciation in exact Decimal(18, 6) with ROUND_HALF_EVEN."""
    cost = to_decimal6(acquisition_cost)
    salvage = to_decimal6(salvage_value)
    nbv = to_decimal6(opening_nbv)
    if useful_life_months <= 0:
        raise BadRequestError("useful_life_months must be > 0")

    max_depreciable = to_decimal6(nbv - salvage)
    if max_depreciable <= ZERO6:
        return ZERO6

    m = (method or "STRAIGHT_LINE").strip().upper()
    if m == "STRAIGHT_LINE":
        depreciable_base = to_decimal6(cost - salvage)
        if depreciable_base <= ZERO6:
            return ZERO6
        raw_monthly = to_decimal6(depreciable_base / Decimal(useful_life_months))
    elif m == "DOUBLE_DECLINING":
        # Monthly rate = 2 / useful_life_months
        monthly_rate = Decimal(2) / Decimal(useful_life_months)
        raw_monthly = to_decimal6(nbv * monthly_rate)
    else:
        raise BadRequestError(f"Unsupported depreciation method: '{method}'")

    return min(raw_monthly, max_depreciable)


def serialize_depreciation_entry(e: DepreciationEntry) -> dict[str, Any]:
    return {
        "id": str(e.id),
        "tenant_id": str(e.tenant_id),
        "run_id": str(e.run_id),
        "asset_id": str(e.asset_id),
        "asset_code": e.asset_code,
        "fiscal_period": e.fiscal_period,
        "depreciation_method": e.depreciation_method,
        "currency": e.currency,
        "opening_nbv": f"{to_decimal6(e.opening_nbv):.6f}",
        "depreciation_amount": f"{to_decimal6(e.depreciation_amount):.6f}",
        "accumulated_depreciation": f"{to_decimal6(e.accumulated_depreciation):.6f}",
        "closing_nbv": f"{to_decimal6(e.closing_nbv):.6f}",
        "idempotency_key": e.idempotency_key,
        "created_by": str(e.created_by),
        "trace_id": e.trace_id,
        "created_at": e.created_at.isoformat(),
    }


def serialize_depreciation_run(
    run: DepreciationRun,
    entries: list[DepreciationEntry],
    *,
    idempotent_replay: bool = False,
) -> dict[str, Any]:
    return {
        "id": str(run.id),
        "tenant_id": str(run.tenant_id),
        "fiscal_period": run.fiscal_period,
        "idempotency_key": run.idempotency_key,
        "payload_sha256": run.payload_sha256,
        "method_filter": run.method_filter,
        "assets_processed": run.assets_processed,
        "totals_by_currency": run.currency_totals_json,
        "status": run.status,
        "idempotent_replay": idempotent_replay,
        "entries": [serialize_depreciation_entry(e) for e in entries],
        "created_by": str(run.created_by),
        "trace_id": run.trace_id,
        "created_at": run.created_at.isoformat(),
    }


async def run_monthly_depreciation(
    session: AsyncSession,
    identity: AssetXIdentity,
    payload: DepreciationRunRequest,
    *,
    header_idempotency_key: str | None = None,
) -> tuple[int, dict[str, Any]]:
    """Run idempotent monthly depreciation accrual.

    Returns `(http_status_code, serialized_run)`:
    - `201` on fresh accrual run
    - `200` on exact same-key same-payload idempotent replay
    - Raises `409 ASSETX_IDEMPOTENCY_CONFLICT` on same-key different-payload
    """
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    idem_key = (header_idempotency_key or payload.idempotency_key or "").strip()
    if len(idem_key) < 4:
        raise BadRequestError("Idempotency-Key header (or body.idempotency_key) of length >= 4 is required")

    canonical_payload = {
        "fiscal_period": payload.fiscal_period,
        "method_filter": payload.method_filter,
        "asset_ids": sorted(str(aid) for aid in payload.asset_ids) if payload.asset_ids else None,
    }
    payload_sha = canonical_sha256(canonical_payload)

    existing_run = (
        await session.execute(
            select(DepreciationRun).where(
                DepreciationRun.tenant_id == identity.tenant_id,
                DepreciationRun.idempotency_key == idem_key,
            )
        )
    ).scalar_one_or_none()

    if existing_run is not None:
        if existing_run.payload_sha256 != payload_sha:
            raise ConflictError(
                f"Idempotency-Key '{idem_key}' already used with a different depreciation payload",
                code=AssetXErrorCode.IDEMPOTENCY_CONFLICT,
                details={
                    "idempotency_key": idem_key,
                    "existing_sha256": existing_run.payload_sha256,
                    "incoming_sha256": payload_sha,
                },
            )
        existing_entries = (
            await session.execute(
                select(DepreciationEntry)
                .where(
                    DepreciationEntry.tenant_id == identity.tenant_id,
                    DepreciationEntry.run_id == existing_run.id,
                )
                .order_by(DepreciationEntry.asset_code.asc())
            )
        ).scalars().all()
        ASSETX_DEPRECIATION_RUNS_TOTAL.labels(
            method=existing_run.method_filter or "ALL", idempotent_replay="true"
        ).inc()
        return 200, serialize_depreciation_run(existing_run, list(existing_entries), idempotent_replay=True)

    # Query candidate assets
    stmt = select(EnterpriseAsset).where(EnterpriseAsset.tenant_id == identity.tenant_id)
    if payload.asset_ids:
        stmt = stmt.where(EnterpriseAsset.id.in_(payload.asset_ids))
    else:
        stmt = stmt.where(EnterpriseAsset.status != "DISPOSED")
    if payload.method_filter:
        stmt = stmt.where(EnterpriseAsset.depreciation_method == payload.method_filter)

    assets = (await session.execute(stmt.order_by(EnterpriseAsset.asset_code.asc()))).scalars().all()

    # If caller explicitly targeted a DISPOSED asset, block with 409 ASSETX_ASSET_DISPOSED
    if payload.asset_ids:
        for a in assets:
            ensure_asset_not_disposed(a, action="be depreciated")

    # Skip assets already depreciated for this fiscal_period
    already_dep_ids = set(
        (
            await session.execute(
                select(DepreciationEntry.asset_id).where(
                    DepreciationEntry.tenant_id == identity.tenant_id,
                    DepreciationEntry.fiscal_period == payload.fiscal_period,
                )
            )
        )
        .scalars()
        .all()
    )

    now = utcnow()
    run = DepreciationRun(
        tenant_id=identity.tenant_id,
        fiscal_period=payload.fiscal_period,
        idempotency_key=idem_key,
        payload_sha256=payload_sha,
        method_filter=payload.method_filter,
        assets_processed=0,
        currency_totals_json={},
        status="COMPLETED",
        created_by=identity.user_id,
        trace_id=identity.trace_id,
        created_at=now,
    )
    session.add(run)
    await session.flush()

    money_items: list[Money] = []
    created_entries: list[DepreciationEntry] = []

    for asset in assets:
        if asset.id in already_dep_ids or asset.status == "DISPOSED":
            continue
        opening_nbv = to_decimal6(asset.net_book_value)
        dep_amount = compute_monthly_depreciation(
            acquisition_cost=asset.acquisition_cost,
            salvage_value=asset.salvage_value,
            opening_nbv=opening_nbv,
            useful_life_months=asset.useful_life_months,
            method=asset.depreciation_method,
        )
        new_accum = to_decimal6(to_decimal6(asset.accumulated_depreciation) + dep_amount)
        closing_nbv = to_decimal6(opening_nbv - dep_amount)

        asset.accumulated_depreciation = new_accum
        asset.net_book_value = closing_nbv
        asset.version += 1
        asset.updated_by = identity.user_id
        asset.updated_at = now

        entry = DepreciationEntry(
            tenant_id=identity.tenant_id,
            run_id=run.id,
            asset_id=asset.id,
            asset_code=asset.asset_code,
            fiscal_period=payload.fiscal_period,
            depreciation_method=asset.depreciation_method,
            currency=asset.currency,
            opening_nbv=opening_nbv,
            depreciation_amount=dep_amount,
            accumulated_depreciation=new_accum,
            closing_nbv=closing_nbv,
            idempotency_key=idem_key,
            created_by=identity.user_id,
            trace_id=identity.trace_id,
            created_at=now,
        )
        session.add(entry)
        created_entries.append(entry)
        money_items.append(Money(dep_amount, asset.currency))

    totals_by_ccy = sum_money_by_currency(money_items)
    run.assets_processed = len(created_entries)
    run.currency_totals_json = {ccy: f"{amt:.6f}" for ccy, amt in totals_by_ccy.items()}

    record_audit_event(
        session,
        identity,
        event_type="DEPRECIATION_RUN_COMPLETED",
        resource_type="depreciation_run",
        resource_id=str(run.id),
        decision="COMPLETED",
        details={
            "fiscal_period": payload.fiscal_period,
            "idempotency_key": idem_key,
            "assets_processed": run.assets_processed,
            "totals_by_currency": run.currency_totals_json,
        },
    )
    ASSETX_DEPRECIATION_RUNS_TOTAL.labels(method=payload.method_filter or "ALL", idempotent_replay="false").inc()
    await session.commit()
    await session.refresh(run)
    for e in created_entries:
        await session.refresh(e)

    return 201, serialize_depreciation_run(run, created_entries, idempotent_replay=False)


async def list_depreciation_entries(
    session: AsyncSession,
    identity: AssetXIdentity,
    *,
    fiscal_period: str | None = None,
    currency: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(DepreciationEntry)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(DepreciationEntry.tenant_id == identity.tenant_id)
    if fiscal_period:
        stmt = stmt.where(DepreciationEntry.fiscal_period == fiscal_period.strip())
    if currency:
        stmt = stmt.where(DepreciationEntry.currency == currency.strip().upper())
    rows = (
        await session.execute(stmt.order_by(DepreciationEntry.created_at.desc()).limit(min(max(1, limit), 500)))
    ).scalars().all()
    return [serialize_depreciation_entry(r) for r in rows]
