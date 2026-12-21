"""High-throughput dialect-aware bulk insert helpers (PG16 RLS-safe TEMP+COPY+INSERT SELECT + Core fallback).

Invariants:
- Runs strictly inside the caller's existing SQLAlchemy Session transaction so PostgreSQL
  `SET LOCAL app.current_tenant_id` (FORCE RLS) and transactional atomicity remain 100% intact.
- PostgreSQL 16 forbids direct `COPY target FROM STDIN` on tables with Row-Level Security enabled;
  therefore we stream into a session-local `TEMP TABLE (LIKE target) ON COMMIT DROP` via native
  psycopg3 `COPY FROM STDIN`, then execute a single set-based `INSERT INTO target SELECT ...`
  which enforces 100% of FORCE RLS WITH CHECK policies, FK/UNIQUE constraints, and triggers at
  full C-executor speed.
- Validates all column names against SQLAlchemy Table metadata before constructing SQL.
- Preserves exact Python Decimal values (NUMERIC(18, 4)) without float conversion.
"""

from __future__ import annotations

import itertools
import json
from collections.abc import Iterable
from typing import Any
from uuid import uuid4

from sqlalchemy import Table, insert
from sqlalchemy.orm import Session


def bulk_insert_rows(
    session: Session,
    table: Table,
    columns: tuple[str, ...],
    rows: Iterable[tuple[Any, ...]],
    *,
    json_columns: frozenset[str] = frozenset(),
    chunk_size: int = 10_000,
) -> int:
    """Insert rows via RLS-safe TEMP+COPY+INSERT SELECT on PostgreSQL or chunked Core INSERT elsewhere."""
    if not columns:
        raise ValueError("columns must not be empty")

    valid_cols = set(table.c.keys())
    unknown = [c for c in columns if c not in valid_cols]
    if unknown:
        raise ValueError(f"Unknown columns for table {table.name!r}: {unknown}")

    row_iter = iter(rows)
    first_row = next(row_iter, None)
    if first_row is None:
        return 0
    chained_rows = itertools.chain((first_row,), row_iter)

    # Flush any pending ORM parent rows / deletes in this transaction before raw bulk writes
    session.flush()

    bind = session.get_bind()
    dialect_name = bind.dialect.name if bind is not None else ""

    if dialect_name == "postgresql":
        sa_conn = session.connection()
        dbapi_conn = sa_conn.connection
        raw_conn = (
            getattr(dbapi_conn, "driver_connection", None)
            or getattr(dbapi_conn, "dbapi_connection", None)
            or dbapi_conn
        )
        with raw_conn.cursor() as cur:
            if hasattr(cur, "copy"):
                return _copy_via_temp_stage_psycopg3(
                    cur,
                    table_name=table.name,
                    columns=columns,
                    rows=chained_rows,
                    json_columns=json_columns,
                )

    return _chunked_core_insert(
        session,
        table=table,
        columns=columns,
        rows=chained_rows,
        chunk_size=chunk_size,
    )


def _copy_via_temp_stage_psycopg3(
    cursor: Any,
    *,
    table_name: str,
    columns: tuple[str, ...],
    rows: Iterable[tuple[Any, ...]],
    json_columns: frozenset[str],
) -> int:
    stage_name = f"_rx_stage_{uuid4().hex[:12]}"
    col_sql = ", ".join(f'"{c}"' for c in columns)
    json_indices = tuple(idx for idx, col in enumerate(columns) if col in json_columns)
    dumps = json.dumps
    written = 0

    cursor.execute(f'CREATE TEMP TABLE "{stage_name}" (LIKE "{table_name}") ON COMMIT DROP')

    copy_sql = f'COPY "{stage_name}" ({col_sql}) FROM STDIN'
    with cursor.copy(copy_sql) as copy:
        if not json_indices:
            for row in rows:
                copy.write_row(row)
                written += 1
        elif len(json_indices) == 1:
            ji = json_indices[0]
            for row in rows:
                val = row[ji]
                if val is not None and not isinstance(val, str):
                    lst = list(row)
                    lst[ji] = dumps(val, ensure_ascii=False, separators=(",", ":"))
                    copy.write_row(lst)
                else:
                    copy.write_row(row)
                written += 1
        else:
            for row in rows:
                lst = list(row)
                for ji in json_indices:
                    val = lst[ji]
                    if val is not None and not isinstance(val, str):
                        lst[ji] = dumps(val, ensure_ascii=False, separators=(",", ":"))
                copy.write_row(lst)
                written += 1

    if written > 0:
        cursor.execute(
            f'INSERT INTO "{table_name}" ({col_sql}) SELECT {col_sql} FROM "{stage_name}"'
        )
    cursor.execute(f'DROP TABLE "{stage_name}"')
    return written


def _chunked_core_insert(
    session: Session,
    *,
    table: Table,
    columns: tuple[str, ...],
    rows: Iterable[tuple[Any, ...]],
    chunk_size: int,
) -> int:
    # Stay safely under SQLite's 32,766 SQL variable limit per statement
    max_rows_per_stmt = max(1, min(chunk_size, 30_000 // max(len(columns), 1)))
    stmt = insert(table)
    batch: list[dict[str, Any]] = []
    written = 0

    for row in rows:
        batch.append(dict(zip(columns, row)))
        if len(batch) >= max_rows_per_stmt:
            session.execute(stmt, batch)
            written += len(batch)
            batch.clear()

    if batch:
        session.execute(stmt, batch)
        written += len(batch)
        batch.clear()

    return written
