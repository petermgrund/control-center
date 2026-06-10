"""Tiny SQLite store for run history. One table: job_runs.

Recording every run is nearly free and is what later unlocks the "secondary"
features you flagged — monitoring, last-run-at-a-glance, and ntfy failure
alerts — even though the history *UI* is minimal for now. Kept deliberately
small (stdlib sqlite3, no ORM); can graduate to SQLAlchemy if the schema grows.
"""

import json
import os
import sqlite3
import threading
import time

from .config import CONFIG

_SCHEMA = """
CREATE TABLE IF NOT EXISTS job_runs (
    run_id      TEXT PRIMARY KEY,
    job_id      TEXT NOT NULL,
    args        TEXT,
    started_at  REAL,
    finished_at REAL,
    exit_code   INTEGER,
    status      TEXT,            -- running | ok | error | cancelled
    log         TEXT             -- tail of the captured log
);
CREATE INDEX IF NOT EXISTS idx_job_runs_job ON job_runs (job_id, started_at DESC);
"""


class DB:
    def __init__(self, path: str) -> None:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    def start_run(self, run_id: str, job_id: str, args: dict) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO job_runs (run_id, job_id, args, started_at, status) "
                "VALUES (?, ?, ?, ?, 'running')",
                (run_id, job_id, json.dumps(args), time.time()),
            )
            self._conn.commit()

    def finish_run(self, run_id: str, exit_code: int | None, status: str, log: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE job_runs SET finished_at = ?, exit_code = ?, status = ?, log = ? "
                "WHERE run_id = ?",
                (time.time(), exit_code, status, log, run_id),
            )
            self._conn.commit()

    def mark_orphans(self) -> None:
        """Runs still marked 'running' at startup were cut off by a restart."""
        with self._lock:
            self._conn.execute(
                "UPDATE job_runs SET status = 'interrupted', finished_at = ? "
                "WHERE status = 'running'",
                (time.time(),),
            )
            self._conn.commit()

    def last_run(self, job_id: str) -> dict | None:
        with self._lock:
            cur = self._conn.execute(
                "SELECT * FROM job_runs WHERE job_id = ? ORDER BY started_at DESC LIMIT 1",
                (job_id,),
            )
            row = cur.fetchone()
        return dict(row) if row else None

    def recent(self, job_id: str, limit: int = 20) -> list:
        with self._lock:
            cur = self._conn.execute(
                "SELECT run_id, job_id, started_at, finished_at, exit_code, status "
                "FROM job_runs WHERE job_id = ? ORDER BY started_at DESC LIMIT ?",
                (job_id, limit),
            )
            rows = cur.fetchall()
        return [dict(r) for r in rows]


DB_INSTANCE = DB(CONFIG.db_path)
