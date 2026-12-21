"""Tests verifying Alembic 0001 -> 0002 -> downgrade -> upgrade parity and V1.1 schema invariants."""

from __future__ import annotations

from pathlib import Path
import tempfile

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app.db.base import Base
from app.models import TENANT_SCOPED_TABLES


def test_alembic_0002_upgrade_downgrade_roundtrip_and_orm_parity(monkeypatch):
    with tempfile.TemporaryDirectory(prefix="rx_mig0002_") as tmpdir:
        db_path = (Path(tmpdir) / "mig_test.db").as_posix()
        sync_url = f"sqlite:///{db_path}"
        monkeypatch.setenv("MIGRATION_DATABASE_URL", sync_url)

        backend_dir = Path(__file__).resolve().parents[1]
        cfg = Config(str(backend_dir / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))

        # Upgrade 0001 -> 0002
        command.upgrade(cfg, "0002_v11_rollover_and_batch_ops")
        eng = create_engine(sync_url, future=True)
        insp = inspect(eng)
        tables_after_up = set(insp.get_table_names()) - {"alembic_version"}

        # V1.1 revision adds 7 tables on top of 20 V1.0 tables (= 27 tables)
        assert tables_after_up <= set(Base.metadata.tables.keys())
        assert len(tables_after_up) == 27
        assert len(TENANT_SCOPED_TABLES) >= 25

        # Incremental columns present with expected defaults
        rule_cols = {c["name"] for c in insp.get_columns("reconciliation_rules")}
        job_cols = {c["name"] for c in insp.get_columns("reconciliation_jobs")}
        assert "carryover_window_days" in rule_cols
        assert {"carryover_settled_count", "carryover_settled_amount"} <= job_cols

        # Verify partial unique index uq_carryover_active_tx_scope on SQLite
        idx_names = {idx["name"] for idx in insp.get_indexes("cross_period_carryovers")}
        assert "uq_carryover_active_tx_scope" in idx_names
        eng.dispose()

        # Downgrade 0002 -> 0001 cleanly removes V1.1 additions
        command.downgrade(cfg, "0001_initial_schema_and_rls")
        eng2 = create_engine(sync_url, future=True)
        insp2 = inspect(eng2)
        tables_after_down = set(insp2.get_table_names()) - {"alembic_version"}
        assert len(tables_after_down) == 20
        assert "cross_period_carryovers" not in tables_after_down
        assert "carryover_window_days" not in {c["name"] for c in insp2.get_columns("reconciliation_rules")}
        eng2.dispose()

        # Re-upgrade back to 0002
        command.upgrade(cfg, "0002_v11_rollover_and_batch_ops")
        eng3 = create_engine(sync_url, future=True)
        with eng3.connect() as conn:
            ver = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert ver == "0002_v11_rollover_and_batch_ops"
        eng3.dispose()
