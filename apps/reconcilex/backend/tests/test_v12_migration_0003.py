"""Tests verifying Alembic 0003 upgrade -> downgrade -> upgrade parity and V1.2 schema invariants."""

from __future__ import annotations

from pathlib import Path
import tempfile

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app.db.base import Base
from app.models import TENANT_SCOPED_TABLES


def test_alembic_0003_upgrade_downgrade_roundtrip_and_orm_parity(monkeypatch):
    with tempfile.TemporaryDirectory(prefix="rx_mig0003_") as tmpdir:
        db_path = (Path(tmpdir) / "mig0003.db").as_posix()
        sync_url = f"sqlite:///{db_path}"
        monkeypatch.setenv("MIGRATION_DATABASE_URL", sync_url)

        backend_dir = Path(__file__).resolve().parents[1]
        cfg = Config(str(backend_dir / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))

        # Upgrade 0001 -> 0002 -> 0003
        command.upgrade(cfg, "0003_v12_automated_connectors")
        eng = create_engine(sync_url, future=True)
        insp = inspect(eng)
        tables_after_up = set(insp.get_table_names()) - {"alembic_version"}

        # V1.2 adds 3 tables on top of 27 V1.1 tables (= 30 tables; >= 28 tenant-scoped RLS tables)
        assert tables_after_up <= set(Base.metadata.tables.keys())
        assert len(tables_after_up) == 30
        assert len(TENANT_SCOPED_TABLES) >= 28
        assert {"data_connectors", "connector_runs", "connector_checkpoints"} <= tables_after_up
        assert {"data_connectors", "connector_runs", "connector_checkpoints"} <= set(TENANT_SCOPED_TABLES)

        # Verify column parity for each V1.2 table
        for tname in ("data_connectors", "connector_runs", "connector_checkpoints"):
            migrated_cols = {c["name"] for c in insp.get_columns(tname)}
            orm_cols = set(Base.metadata.tables[tname].columns.keys())
            assert migrated_cols == orm_cols, f"Column mismatch on {tname}"
        eng.dispose()

        # Downgrade 0003 -> 0002 cleanly drops V1.2 tables without affecting V1.1
        command.downgrade(cfg, "0002_v11_rollover_and_batch_ops")
        eng2 = create_engine(sync_url, future=True)
        insp2 = inspect(eng2)
        tables_after_down = set(insp2.get_table_names()) - {"alembic_version"}
        assert len(tables_after_down) == 27
        assert "data_connectors" not in tables_after_down
        assert "cross_period_carryovers" in tables_after_down
        eng2.dispose()

        # Re-upgrade back to 0003
        command.upgrade(cfg, "0003_v12_automated_connectors")
        eng3 = create_engine(sync_url, future=True)
        with eng3.connect() as conn:
            ver = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert ver == "0003_v12_automated_connectors"
        eng3.dispose()
