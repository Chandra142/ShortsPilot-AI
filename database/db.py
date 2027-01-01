"""SQLite database manager with WAL, foreign keys, migrations, and safe concurrency."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional

from core.security import redact_secrets

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
CURRENT_SCHEMA_VERSION = 1


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id(prefix: str = "") -> str:
    token = uuid.uuid4().hex[:12]
    return f"{prefix}_{token}" if prefix else token


class Database:
    """Thread-safe SQLite wrapper using per-thread connections and WAL mode."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._init_lock = threading.Lock()
        self.initialize()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=15.0,
            isolation_level=None,  # explicit transactions via context manager
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA busy_timeout = 10000;")
        try:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA synchronous = NORMAL;")
        except sqlite3.OperationalError:
            pass
        return conn

    def get_conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._connect()
            self._local.conn = conn
        return conn

    def close_thread_conn(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None

    @contextmanager
    def transaction(self, immediate: bool = False) -> Iterator[sqlite3.Connection]:
        conn = self.get_conn()
        begin_sql = "BEGIN IMMEDIATE" if immediate else "BEGIN"
        conn.execute(begin_sql)
        try:
            yield conn
            conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise

    def initialize(self) -> None:
        with self._init_lock:
            schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
            conn = self.get_conn()
            conn.executescript(schema_sql)
            # Re-enable pragmas after executescript resets state in some builds
            conn.execute("PRAGMA foreign_keys = ON;")
            # Idempotent lightweight migrations for existing SQLite databases
            existing_job_cols = {
                r[1] for r in conn.execute("PRAGMA table_info(generation_jobs)").fetchall()
            }
            migrations = [
                ("next_retry_at", "TEXT"),
                ("retry_reason", "TEXT NOT NULL DEFAULT ''"),
                ("checkpoint_stage", "TEXT NOT NULL DEFAULT ''"),
                ("timing_source", "TEXT NOT NULL DEFAULT ''"),
            ]
            for col_name, col_def in migrations:
                if col_name not in existing_job_cols:
                    conn.execute(f"ALTER TABLE generation_jobs ADD COLUMN {col_name} {col_def}")
            # Series (Part 1 / Part 2) columns on scripts and videos
            for tbl in ("scripts", "videos"):
                tcols = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
                for cname, cdef in [
                    ("series_id", "TEXT"),
                    ("part_number", "INTEGER"),
                    ("total_parts", "INTEGER"),
                ]:
                    if cname not in tcols:
                        conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {cname} {cdef}")
            # Extended learning metadata on videos (idempotent)
            vcols = {r[1] for r in conn.execute("PRAGMA table_info(videos)").fetchall()}
            for cname, cdef in [
                ("subtopic", "TEXT NOT NULL DEFAULT ''"),
                ("opening_hook", "TEXT NOT NULL DEFAULT ''"),
                ("story_format", "TEXT NOT NULL DEFAULT 'standalone'"),
                ("emotional_tone", "TEXT NOT NULL DEFAULT ''"),
                ("voice_config", "TEXT NOT NULL DEFAULT ''"),
                ("visual_style", "TEXT NOT NULL DEFAULT ''"),
                ("published_at_utc", "TEXT"),
                ("experiment_id", "TEXT"),
                ("experiment_variant", "TEXT"),
            ]:
                if cname not in vcols:
                    conn.execute(f"ALTER TABLE videos ADD COLUMN {cname} {cdef}")
            row = conn.execute(
                "SELECT MAX(version) AS v FROM schema_migrations"
            ).fetchone()
            current_v = row["v"] if row and row["v"] is not None else 0
            if current_v < CURRENT_SCHEMA_VERSION:
                conn.execute(
                    "INSERT OR REPLACE INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    (CURRENT_SCHEMA_VERSION, utc_now_iso()),
                )

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        return self.get_conn().execute(sql, tuple(params))

    def fetch_one(self, sql: str, params: Iterable[Any] = ()) -> Optional[Dict[str, Any]]:
        row = self.get_conn().execute(sql, tuple(params)).fetchone()
        return dict(row) if row is not None else None

    def fetch_all(self, sql: str, params: Iterable[Any] = ()) -> List[Dict[str, Any]]:
        rows = self.get_conn().execute(sql, tuple(params)).fetchall()
        return [dict(r) for r in rows]

    # --- Settings helpers ---
    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        row = self.fetch_one("SELECT value FROM app_settings WHERE key = ?", (key,))
        return row["value"] if row else default

    def set_setting(self, key: str, value: Any) -> None:
        self.execute(
            """
            INSERT INTO app_settings (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (key, str(value), utc_now_iso()),
        )

    # --- Event logging ---
    def log_event(
        self,
        message: str,
        level: str = "INFO",
        stage: str = "",
        job_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        safe_msg = redact_secrets(message)
        safe_details = redact_secrets(json.dumps(details or {}, ensure_ascii=False))
        self.execute(
            """
            INSERT INTO generation_events (job_id, level, stage, message, details_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (job_id, level.upper(), stage, safe_msg, safe_details, utc_now_iso()),
        )

    def get_events(
        self,
        limit: int = 100,
        level: Optional[str] = None,
        job_id: Optional[str] = None,
        search: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clauses = ["1=1"]
        params: List[Any] = []
        if level and level != "ALL":
            clauses.append("level = ?")
            params.append(level.upper())
        if job_id:
            clauses.append("job_id = ?")
            params.append(job_id)
        if search:
            clauses.append("(message LIKE ? OR stage LIKE ?)")
            like = f"%{search}%"
            params.extend([like, like])
        params.append(max(1, min(limit, 1000)))
        sql = f"""
            SELECT id, job_id, level, stage, message, details_json, created_at
            FROM generation_events
            WHERE {' AND '.join(clauses)}
            ORDER BY id DESC
            LIMIT ?
        """
        return self.fetch_all(sql, params)

    # --- Dashboard aggregate metrics ---
    def get_overview_stats(self) -> Dict[str, int]:
        total_videos = self.fetch_one("SELECT COUNT(*) AS c FROM videos")["c"]
        awaiting_review = self.fetch_one(
            "SELECT COUNT(*) AS c FROM videos WHERE status = 'READY_FOR_REVIEW'"
        )["c"]
        approved = self.fetch_one(
            "SELECT COUNT(*) AS c FROM videos WHERE status = 'APPROVED'"
        )["c"]
        scheduled = self.fetch_one(
            "SELECT COUNT(*) AS c FROM videos WHERE status = 'SCHEDULED'"
        )["c"]
        published = self.fetch_one(
            "SELECT COUNT(*) AS c FROM videos WHERE status = 'PUBLISHED'"
        )["c"]
        succeeded_jobs = self.fetch_one(
            "SELECT COUNT(*) AS c FROM generation_jobs WHERE status IN ('READY_FOR_REVIEW','APPROVED','UPLOADED_PRIVATE','SCHEDULED','PUBLISHED')"
        )["c"]
        failed_jobs = self.fetch_one(
            "SELECT COUNT(*) AS c FROM generation_jobs WHERE status = 'FAILED'"
        )["c"]
        paused_jobs = self.fetch_one(
            "SELECT COUNT(*) AS c FROM generation_jobs WHERE status IN ('PAUSED_WAITING_API','PAUSED_WAITING_QUOTA','PAUSED_RESOURCES')"
        )["c"]
        active_jobs = self.fetch_one(
            "SELECT COUNT(*) AS c FROM generation_jobs WHERE status IN ('QUEUED','GENERATING_SCRIPT','PLANNING_SCENES','GENERATING_VOICE','COLLECTING_VISUALS','RENDERING','CHECKING_QUALITY')"
        )["c"]
        return {
            "total_videos": total_videos,
            "successful_generations": succeeded_jobs,
            "awaiting_review": awaiting_review,
            "approved": approved,
            "scheduled": scheduled,
            "published": published,
            "failed_jobs": failed_jobs,
            "paused_jobs": paused_jobs,
            "active_jobs": active_jobs,
        }

    def backup_to(self, destination: Path) -> Path:
        """Create a consistent SQLite backup using SQLite's online backup API."""
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        src = self.get_conn()
        dst = sqlite3.connect(str(destination))
        try:
            src.backup(dst)
        finally:
            dst.close()
        return destination
