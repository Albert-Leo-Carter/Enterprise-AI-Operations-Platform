from __future__ import annotations

import os
from pathlib import Path
import tempfile

import pytest
from httpx import ASGITransport, AsyncClient

# Configure isolated test DB and storage BEFORE importing app modules
_TEST_TMPDIR = Path(tempfile.mkdtemp(prefix="reconcilex_test_"))
os.environ["APP_ENV"] = "development"
os.environ["DEBUG"] = "true"
os.environ["ALLOW_DEV_TENANT_BOOTSTRAP"] = "true"
os.environ["ALLOW_SELF_SERVICE_TENANT_REGISTRATION"] = "false"
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{(_TEST_TMPDIR / 'test.db').as_posix()}"
os.environ["SYNC_DATABASE_URL"] = f"sqlite:///{(_TEST_TMPDIR / 'test.db').as_posix()}"
os.environ["STORAGE_ROOT"] = str(_TEST_TMPDIR / "storage")
os.environ["CELERY_TASK_ALWAYS_EAGER"] = "true"
os.environ["SECRET_KEY"] = "test-secret-key-at-least-32-bytes-long-for-jwt"

from app.db.base import Base  # noqa: E402
from app.db.session import AsyncSessionLocal, async_engine  # noqa: E402
from app.main import app  # noqa: E402
from app.services.auth_service import ensure_canonical_roles  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
async def prepare_test_database():
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as session:
        await ensure_canonical_roles(session)
        await session.commit()
    yield
    await async_engine.dispose()


@pytest.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
