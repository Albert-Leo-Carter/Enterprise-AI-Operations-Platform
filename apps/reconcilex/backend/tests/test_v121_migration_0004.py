"""Tests verifying Alembic 0004 upgrade -> downgrade -> upgrade parity and V1.2.1 indexes/table."""

from __future__ import annotations

from pathlib import Path
import tempfile

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app.db.base import Base
from app.models import TENANT_SCOPED_TABLES


def test_alembic_0004_upgrade_downgrade_roundtrip_and_orm_parity(monkeypatch):
    with tempfile.TemporaryDirectory(prefix="rx_mig0004_") as tmpdir:
        db_path = (Path(tmpdir) / "mig0004.db").as_posix()
        sync_url = f"sqlite:///{db_path}"
        monkeypatch.setenv("MIGRATION_DATABASE_URL", sync_url)

        backend_dir = Path(__file__).resolve().parents[1]
        cfg = Config(str(backend_dir / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))

        # Upgrade 0001 -> 0004
        command.upgrade(cfg, "0004_v121_ops_idx_archive")
        eng = create_engine(sync_url, future=True)
        insp = inspect(eng)
        tables_after_up = set(insp.get_table_names()) - {"alembic_version"}

        # Parity with ORM Base.metadata: 31 tables total, 29 tenant-scoped RLS tables
        assert tables_after_up == set(Base.metadata.tables.keys())
        assert len(tables_after_up) == 31
        assert len(TENANT_SCOPED_TABLES) == 29
        assert "cold_archive_records" in tables_after_up
        assert "cold_archive_records" in set(TENANT_SCOPED_TABLES)

        migrated_cols = {c["name"] for c in insp.get_columns("cold_archive_records")}
        orm_cols = set(Base.metadata.tables["cold_archive_records"].columns.keys())
        assert migrated_cols == orm_cols

        # Verify all 4 new high-concurrency & archive scan indexes exist
        assert "ix_recon_match_items_match_id" in {
            idx["name"] for idx in insp.get_indexes("reconciliation_match_items")
        }
        assert "ix_recon_exceptions_match_id" in {
            idx["name"] for idx in insp.get_indexes("reconciliation_exceptions")
        }
        assert "ix_carryovers_settled_match_id" in {
            idx["name"] for idx in insp.get_indexes("cross_period_carryovers")
        }
        assert "ix_import_batches_archive_scan" in {
            idx["name"] for idx in insp.get_indexes("import_batches")
        }
        eng.dispose()

        # Downgrade 0004 -> 0003 cleanly drops cold_archive_records & all 4 indexes
        command.downgrade(cfg, "0003_v12_automated_connectors")
        eng2 = create_engine(sync_url, future=True)
        insp2 = inspect(eng2)
        tables_after_down = set(insp2.get_table_names()) - {"alembic_version"}
        assert len(tables_after_down) == 30
        assert "cold_archive_records" not in tables_after_down
        assert "ix_recon_match_items_match_id" not in {
            idx["name"] for idx in insp2.get_indexes("reconciliation_match_items")
        }
        assert "ix_recon_exceptions_match_id" not in {
            idx["name"] for idx in insp2.get_indexes("reconciliation_exceptions")
        }
        assert "ix_carryovers_settled_match_id" not in {
            idx["name"] for idx in insp2.get_indexes("cross_period_carryovers")
        }
        assert "ix_import_batches_archive_scan" not in {
            idx["name"] for idx in insp2.get_indexes("import_batches")
        }
        eng2.dispose()

        # Re-upgrade back to 0004
        command.upgrade(cfg, "0004_v121_ops_idx_archive")
        eng3 = create_engine(sync_url, future=True)
        with eng3.connect() as conn:
            ver = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            assert ver == "0004_v121_ops_idx_archive"
        eng3.dispose()
