"""CLI to initialize a platform/seed tenant without exposing HTTP bootstrap endpoints.

Usage:
    python -m app.cli.init_tenant --tenant-code acme --tenant-name "Acme Corp" \
        --admin-email admin@acme.com --admin-name "Admin" --admin-password "..."
"""

from __future__ import annotations

import argparse
import asyncio

from app.db.session import AsyncSessionLocal
from app.schemas.auth import BootstrapTenantRequest
from app.services.auth_service import bootstrap_tenant_via_cli


async def _run(args: argparse.Namespace) -> None:
    payload = BootstrapTenantRequest(
        tenant_code=args.tenant_code,
        tenant_name=args.tenant_name,
        admin_email=args.admin_email,
        admin_name=args.admin_name,
        admin_password=args.admin_password,
    )
    async with AsyncSessionLocal() as session:
        profile = await bootstrap_tenant_via_cli(session, payload)
        print(
            f"Initialized tenant '{profile.tenant_code}' ({profile.tenant_id}) "
            f"with admin '{profile.email}'."
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="ReconcileX initial tenant CLI")
    parser.add_argument("--tenant-code", required=True)
    parser.add_argument("--tenant-name", required=True)
    parser.add_argument("--admin-email", required=True)
    parser.add_argument("--admin-name", required=True)
    parser.add_argument("--admin-password", required=True)
    args = parser.parse_args()
    asyncio.run(_run(args))


if __name__ == "__main__":
    main()
