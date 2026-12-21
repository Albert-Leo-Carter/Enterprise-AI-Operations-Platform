from decimal import Decimal
from uuid import uuid4

import pytest

from app.core.exceptions import SodViolationError
from app.core.security import ROLE_PERMISSIONS, enforce_sod, evaluate_approval_requirements
from app.db.base import Base
from app.models import TENANT_SCOPED_TABLES


def test_confirmed_approval_thresholds_10000_and_50000():
    # <= 10,000 -> LOW, L1, no mandatory voucher
    r_low = evaluate_approval_requirements(
        action_type="WRITE_OFF_FEE", abs_diff_amount=Decimal("10000.0000")
    )
    assert r_low.risk_level == "LOW"
    assert r_low.required_approval_levels == 1
    assert r_low.requires_voucher is False

    # 10,000.0001 ~ 50,000.0000 -> MEDIUM, L1 + mandatory voucher
    r_med_min = evaluate_approval_requirements(
        action_type="MANUAL_ADJUSTMENT", abs_diff_amount=Decimal("10000.0001")
    )
    assert r_med_min.risk_level == "MEDIUM"
    assert r_med_min.required_approval_levels == 1
    assert r_med_min.requires_voucher is True

    r_med_max = evaluate_approval_requirements(
        action_type="MANUAL_ADJUSTMENT", abs_diff_amount=Decimal("50000.0000")
    )
    assert r_med_max.risk_level == "MEDIUM"
    assert r_med_max.required_approval_levels == 1
    assert r_med_max.requires_voucher is True

    # > 50,000.0000 -> HIGH, L1 + L2 dual approval
    r_high = evaluate_approval_requirements(
        action_type="MANUAL_ADJUSTMENT", abs_diff_amount=Decimal("50000.0001")
    )
    assert r_high.risk_level == "HIGH"
    assert r_high.required_approval_levels == 2
    assert r_high.requires_voucher is True

    # High-risk action always demands dual approval regardless of small amount
    r_action = evaluate_approval_requirements(
        action_type="TRIGGER_ERP_SYNC", abs_diff_amount=Decimal("1.0000")
    )
    assert r_action.risk_level == "HIGH"
    assert r_action.required_approval_levels == 2


def test_sod_prevents_self_approval_and_duplicate_approver():
    proposer = uuid4()
    approver1 = uuid4()
    approver2 = uuid4()

    with pytest.raises(SodViolationError):
        enforce_sod(proposer_id=proposer, approver_id=proposer)

    # First approval by distinct approver succeeds
    enforce_sod(proposer_id=proposer, approver_id=approver1)

    # Same approver attempting second level must fail
    with pytest.raises(SodViolationError):
        enforce_sod(proposer_id=proposer, approver_id=approver1, existing_approver_ids=[approver1])

    # Distinct second approver succeeds
    enforce_sod(proposer_id=proposer, approver_id=approver2, existing_approver_ids=[approver1])


def test_ai_agent_has_zero_approval_or_write_ledger_permissions():
    ai_perms = set(ROLE_PERMISSIONS["SYSTEM_AI_AGENT"])
    assert "approval:approve_l1" not in ai_perms
    assert "approval:approve_l2" not in ai_perms
    assert "resolution:propose" not in ai_perms
    assert "import:execute" not in ai_perms


def test_all_tenant_id_tables_covered_by_rls_declaration():
    """Guardrail: every ORM table carrying tenant_id MUST be registered in TENANT_SCOPED_TABLES."""
    tables_with_tenant_id = {
        table_name
        for table_name, table in Base.metadata.tables.items()
        if "tenant_id" in table.columns
    }
    assert tables_with_tenant_id == set(TENANT_SCOPED_TABLES)
