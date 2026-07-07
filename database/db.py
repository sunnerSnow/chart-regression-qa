"""
db.py — SQLite storage for regression comparison history.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Optional

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from config import config
from logger import get_logger

log = get_logger("database")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS comparisons (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    indicator   TEXT NOT NULL,
    stock_code  TEXT NOT NULL,
    similarity  REAL,
    severity    TEXT,
    status      TEXT,
    diff_pixels INTEGER,
    total_pixels INTEGER,
    error       TEXT,
    created_at  DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_indicator ON comparisons(indicator);
CREATE INDEX IF NOT EXISTS idx_stock_code ON comparisons(stock_code);
CREATE INDEX IF NOT EXISTS idx_created_at ON comparisons(created_at);
"""


class RegressionDB:
    """Simple SQLite wrapper for regression history."""

    def __init__(self, db_path: str | Path | None = None):
        self.db_path = Path(db_path or config.paths.db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self):
        self.conn.executescript(_SCHEMA)
        self.conn.commit()

    def save_result(
        self,
        indicator: str,
        stock_code: str,
        similarity: float,
        status: str,
        diff_pixels: int = 0,
        total_pixels: int = 0,
        severity: str = "",
        error: Optional[str] = None,
    ) -> int:
        """Insert a comparison result. Returns the row ID."""
        cur = self.conn.execute(
            """INSERT INTO comparisons
               (indicator, stock_code, similarity, severity, status,
                diff_pixels, total_pixels, error)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (indicator, stock_code, similarity, severity, status,
             diff_pixels, total_pixels, error),
        )
        self.conn.commit()
        return cur.lastrowid

    def save_batch(self, records: list[dict]) -> int:
        """Insert multiple records. Returns count inserted."""
        cur = self.conn.executemany(
            """INSERT INTO comparisons
               (indicator, stock_code, similarity, severity, status,
                diff_pixels, total_pixels, error)
               VALUES (:indicator, :stock_code, :similarity, :severity, :status,
                :diff_pixels, :total_pixels, :error)""",
            records,
        )
        self.conn.commit()
        return cur.rowcount

    def get_report(self, report_id: int) -> Optional[dict]:
        """Get a single comparison by ID."""
        row = self.conn.execute(
            "SELECT * FROM comparisons WHERE id = ?", (report_id,)
        ).fetchone()
        return dict(row) if row else None

    def list_reports(
        self,
        indicator: Optional[str] = None,
        limit: int = 100,
    ) -> list[dict]:
        """List recent comparisons, optionally filtered by indicator."""
        if indicator:
            rows = self.conn.execute(
                "SELECT * FROM comparisons WHERE indicator = ? ORDER BY created_at DESC LIMIT ?",
                (indicator, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM comparisons ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def list_indicators(self) -> list[str]:
        """Get distinct indicator names."""
        rows = self.conn.execute(
            "SELECT DISTINCT indicator FROM comparisons ORDER BY indicator"
        ).fetchall()
        return [r["indicator"] for r in rows]

    def close(self):
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        return False
