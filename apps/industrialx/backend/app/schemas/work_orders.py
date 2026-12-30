"""Pydantic schemas for Domain 3: Predictive Maintenance Work Orders & Group Approval."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

MaintenanceType = Literal["PREVENTIVE", "PREDICTIVE", "CORRECTIVE", "EMERGENCY"]
WorkOrderPriority = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
CostCategory = Literal["SPARE_PART", "LABOR", "CONTRACTOR", "CALIBRATION"]


class SparePartItemRequest(BaseModel):
    part_code: str = Field(..., min_length=1, max_length=64)
    part_name: str = Field(..., min_length=1, max_length=160)
    cost_category: CostCategory = "SPARE_PART"
    quantity: Decimal = Field(..., gt=Decimal("0"))
    unit_cost: Decimal = Field(..., ge=Decimal("0"))
    currency: str = Field(..., min_length=3, max_length=8)


class WorkOrderCreateRequest(BaseModel):
    equipment_id: UUID
    alert_id: UUID | None = None
    title: str = Field(..., min_length=2, max_length=200)
    description: str = Field(default="", max_length=4000)
    maintenance_type: MaintenanceType = "PREDICTIVE"
    priority: WorkOrderPriority = "MEDIUM"
    requires_line_stoppage: bool = False
    estimated_cost: Decimal = Field(default=Decimal("0.000000"), ge=Decimal("0"))
    estimated_currency: str = Field(default="CNY", min_length=3, max_length=8)
    spare_parts: list[SparePartItemRequest] = Field(default_factory=list)


class WorkOrderApprovalDecisionRequest(BaseModel):
    decision: Literal["APPROVE", "REJECT"]
    expected_snapshot_sha256: str = Field(..., min_length=64, max_length=64)
    notes: str = Field(default="", max_length=512)


class CompletionReceiptAttachRequest(BaseModel):
    receipt_ref: str = Field(..., min_length=3, max_length=128)
    receipt_sha256: str = Field(..., min_length=64, max_length=64)
    inspector_notes: str = Field(default="", max_length=512)


class WorkOrderCloseRequest(BaseModel):
    closure_notes: str = Field(default="", max_length=2000)
