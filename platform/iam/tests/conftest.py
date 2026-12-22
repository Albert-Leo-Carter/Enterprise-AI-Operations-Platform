"""Pytest fixtures for EAOP Platform IAM automated test suite."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile

_tmp_dir = tempfile.mkdtemp(prefix="eaop_iam_pytest_")
_db_path = Path(_tmp_dir) / "test_iam.db"
os.environ["APP_ENV"] = "development"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_db_path.as_posix()}"
os.environ["SYNC_DATABASE_URL"] = f"sqlite:///{_db_path.as_posix()}"
os.environ["REDIS_URL"] = ""
os.environ["INTERNAL_SERVICE_KEYS"] = "reconcilex:test-reconcilex-internal-secret-key-0123456789"

from httpx import ASGITransport, AsyncClient
import pytest
import pytest_asyncio

from app.core.redis_store import clear_all_security_state
from app.db.base import Base
from app.db.session import AsyncSessionLocal, async_engine
from app.domains.tenant_service import bootstrap_platform_admin
from app.main import app


@pytest_asyncio.fixture(autouse=True)
async def reset_db_and_security():
    clear_all_security_state()
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as session:
        await bootstrap_platform_admin(
            session,
            admin_email="superadmin@eaop.test",
            admin_name="Platform Super Admin",
            admin_password="SuperPassword123!",
            actor_id="pytest:bootstrap",
        )
    yield
    clear_all_security_state()


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac


async def login_and_get_tokens(
    client: AsyncClient, *, tenant_code: str, identifier: str, password: str, app_code: str | None = None
) -> dict:
    body: dict = {"tenant_code": tenant_code, "identifier": identifier, "password": password}
    if app_code:
        body["app_code"] = app_code
    resp = await client.post("/api/v1/auth/login", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def setup_group_hierarchy(client: AsyncClient) -> dict:
    """Create platform admin session, 1 GROUP_HQ tenant, and 2 child SUBSIDIARY tenants (sub_a, sub_b)."""
    plat = await login_and_get_tokens(
        client, tenant_code="platform", identifier="superadmin@eaop.test", password="SuperPassword123!"
    )
    plat_hdrs = auth_headers(plat["access_token"])

    r_hq = await client.post(
        "/api/v1/tenants",
        headers=plat_hdrs,
        json={
            "tenant_code": "group_hq",
            "tenant_name": "EAOP 控股集团总部",
            "tenant_type": "GROUP_HQ",
            "admin_email": "hq_admin@eaop.test",
            "admin_name": "集团管理员",
            "admin_password": "HqPassword123!",
            "enabled_app_codes": ["eaop_iam", "reconcilex"],
        },
    )
    assert r_hq.status_code == 200, r_hq.text
    hq = r_hq.json()["data"]

    r_sub_a = await client.post(
        "/api/v1/tenants",
        headers=plat_hdrs,
        json={
            "tenant_code": "sub_a",
            "tenant_name": "华东电商子公司",
            "tenant_type": "SUBSIDIARY",
            "parent_tenant_id": hq["id"],
            "admin_email": "admin_a@sub-a.test",
            "admin_name": "子公司A管理员",
            "admin_password": "SubAPassword123!",
            "enabled_app_codes": ["eaop_iam", "reconcilex"],
        },
    )
    assert r_sub_a.status_code == 200, r_sub_a.text
    sub_a = r_sub_a.json()["data"]

    r_sub_b = await client.post(
        "/api/v1/tenants",
        headers=plat_hdrs,
        json={
            "tenant_code": "sub_b",
            "tenant_name": "华南供应链子公司",
            "tenant_type": "SUBSIDIARY",
            "parent_tenant_id": hq["id"],
            "admin_email": "admin_b@sub-b.test",
            "admin_name": "子公司B管理员",
            "admin_password": "SubBPassword123!",
            "enabled_app_codes": ["eaop_iam", "reconcilex"],
        },
    )
    assert r_sub_b.status_code == 200, r_sub_b.text
    sub_b = r_sub_b.json()["data"]

    return {"platform": plat, "hq": hq, "sub_a": sub_a, "sub_b": sub_b}
