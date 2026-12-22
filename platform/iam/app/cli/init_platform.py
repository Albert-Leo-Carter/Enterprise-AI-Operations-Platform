"""Production-safe CLI bootstrap for EAOP Platform Super Admin and initial Group HQ tenant.

Usage:
    python -m app.cli.init_platform \
        --admin-email superadmin@eaop.example.com \
        --admin-name "EAOP Platform Admin" \
        --admin-password-env IAM_BOOTSTRAP_PASSWORD
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

from app.db.session import AsyncSessionLocal
from app.domains.tenant_service import bootstrap_platform_admin


async def _run(args: argparse.Namespace) -> None:
    password = os.getenv(args.admin_password_env, "").strip()
    if not password:
        print(f"ERROR: Environment variable '{args.admin_password_env}' must be set.", file=sys.stderr)
        sys.exit(1)

    async with AsyncSessionLocal() as session:
        tenant, user = await bootstrap_platform_admin(
            session,
            admin_email=args.admin_email,
            admin_name=args.admin_name,
            admin_password=password,
            actor_id="cli:init_platform",
        )
        print(
            f"OK: Platform tenant '{tenant.tenant_code}' (id={tenant.id}) ready with "
            f"PLATFORM_SUPER_ADMIN '{user.email}' (id={user.id})."
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize EAOP Platform IAM super administrator.")
    parser.add_argument("--admin-email", required=True)
    parser.add_argument("--admin-name", required=True)
    parser.add_argument("--admin-password-env", default="IAM_BOOTSTRAP_PASSWORD")
    args = parser.parse_args()
    asyncio.run(_run(args))


if __name__ == "__main__":
    main()
