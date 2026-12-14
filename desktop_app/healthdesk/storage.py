"""Profile-isolated SQLite persistence and audit logging."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


def data_root() -> Path:
    override = os.environ.get("HEALTHDESK_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "AppleHealthAnalyzer"
    return Path.home() / ".apple-health-analyzer"


class Store:
    def __init__(self, root: Path | None = None):
        self.root = (root or data_root()).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "healthdesk.sqlite3"
        self._initialize()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.db_path, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def now() -> str:
        return datetime.now(timezone.utc).isoformat()

    def _initialize(self) -> None:
        with self.connect() as db:
            db.executescript(
                """
                PRAGMA journal_mode = WAL;
                CREATE TABLE IF NOT EXISTS profiles (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    city TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS imports (
                    id TEXT PRIMARY KEY,
                    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                    filename TEXT NOT NULL,
                    stored_path TEXT NOT NULL,
                    file_hash TEXT NOT NULL,
                    uploaded_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    record_count INTEGER NOT NULL DEFAULT 0,
                    duplicate_count INTEGER NOT NULL DEFAULT 0,
                    route_count INTEGER NOT NULL DEFAULT 0,
                    period_start TEXT,
                    period_end TEXT,
                    error_message TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS imports_profile_date
                    ON imports(profile_id, uploaded_at DESC);
                CREATE TABLE IF NOT EXISTS records (
                    id INTEGER PRIMARY KEY,
                    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                    import_id TEXT NOT NULL REFERENCES imports(id) ON DELETE CASCADE,
                    record_hash TEXT NOT NULL,
                    record_type TEXT NOT NULL,
                    value TEXT NOT NULL,
                    numeric_value REAL,
                    unit TEXT NOT NULL,
                    start_date TEXT NOT NULL,
                    end_date TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    UNIQUE(profile_id, record_hash)
                );
                CREATE INDEX IF NOT EXISTS records_profile_type_date
                    ON records(profile_id, record_type, start_date);
                CREATE INDEX IF NOT EXISTS records_profile_date
                    ON records(profile_id, start_date);
                CREATE TABLE IF NOT EXISTS routes (
                    id INTEGER PRIMARY KEY,
                    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
                    import_id TEXT NOT NULL REFERENCES imports(id) ON DELETE CASCADE,
                    route_hash TEXT NOT NULL,
                    name TEXT NOT NULL,
                    started_at TEXT,
                    points_json TEXT NOT NULL,
                    UNIQUE(profile_id, route_hash)
                );
                CREATE INDEX IF NOT EXISTS routes_profile_date
                    ON routes(profile_id, started_at DESC);
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY,
                    profile_id TEXT REFERENCES profiles(id) ON DELETE SET NULL,
                    occurred_at TEXT NOT NULL,
                    action TEXT NOT NULL,
                    details TEXT NOT NULL DEFAULT '{}'
                );
                CREATE INDEX IF NOT EXISTS audit_profile_date
                    ON audit_log(profile_id, occurred_at DESC);
                """
            )

    def audit(self, profile_id: str | None, action: str, details: dict | None = None) -> None:
        with self.connect() as db:
            db.execute(
                "INSERT INTO audit_log(profile_id, occurred_at, action, details) VALUES(?,?,?,?)",
                (profile_id, self.now(), action, json.dumps(details or {}, ensure_ascii=True)),
            )

    def profiles(self) -> list[dict]:
        with self.connect() as db:
            rows = db.execute(
                """SELECT p.id, p.name, p.city, p.created_at,
                          (SELECT COUNT(*) FROM imports i WHERE i.profile_id=p.id) AS import_count
                   FROM profiles p ORDER BY p.created_at"""
            ).fetchall()
        return [dict(row) for row in rows]

    def create_profile(self, name: str, city: str = "") -> dict:
        normalized = " ".join(name.split())
        if not normalized or len(normalized) > 80:
            raise ValueError("Enter a profile name between 1 and 80 characters.")
        profile_id = str(uuid.uuid4())
        with self.connect() as db:
            db.execute(
                "INSERT INTO profiles(id,name,city,created_at) VALUES(?,?,?,?)",
                (profile_id, normalized, " ".join(city.split())[:100], self.now()),
            )
        self.audit(profile_id, "profile_created")
        (self.root / "profiles" / profile_id / "imports").mkdir(parents=True, exist_ok=True)
        return next(item for item in self.profiles() if item["id"] == profile_id)

    def get_profile(self, profile_id: str) -> dict | None:
        with self.connect() as db:
            row = db.execute(
                "SELECT id,name,city,created_at FROM profiles WHERE id=?", (profile_id,)
            ).fetchone()
        return dict(row) if row else None

    def update_city(self, profile_id: str, city: str) -> None:
        with self.connect() as db:
            result = db.execute(
                "UPDATE profiles SET city=? WHERE id=?",
                (" ".join(city.split())[:100], profile_id),
            )
            if result.rowcount != 1:
                raise ValueError("Profile not found.")
        self.audit(profile_id, "profile_city_updated")

    def active_profile_id(self) -> str | None:
        with self.connect() as db:
            row = db.execute("SELECT value FROM settings WHERE key='active_profile'").fetchone()
        return row["value"] if row else None

    def set_active_profile(self, profile_id: str) -> None:
        if not self.get_profile(profile_id):
            raise ValueError("Profile not found.")
        with self.connect() as db:
            db.execute(
                "INSERT INTO settings(key,value) VALUES('active_profile',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (profile_id,),
            )
        self.audit(profile_id, "profile_selected")

    def import_history(self, profile_id: str) -> list[dict]:
        with self.connect() as db:
            rows = db.execute(
                """SELECT id,filename,uploaded_at,status,record_count,duplicate_count,
                          route_count,period_start,period_end,error_message
                   FROM imports WHERE profile_id=? ORDER BY uploaded_at DESC""",
                (profile_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def metric_types(self, profile_id: str) -> list[dict]:
        with self.connect() as db:
            rows = db.execute(
                """SELECT record_type, MIN(unit) AS unit, COUNT(*) AS count,
                          MIN(start_date) AS first_date, MAX(start_date) AS last_date
                   FROM records WHERE profile_id=? AND record_type<>'HKCategoryTypeIdentifierSleepAnalysis'
                   GROUP BY record_type ORDER BY record_type""",
                (profile_id,),
            ).fetchall()
            sleep_rows = db.execute(
                """SELECT record_type || '::' || value AS record_type, MIN(unit) AS unit,
                          COUNT(*) AS count, MIN(start_date) AS first_date, MAX(start_date) AS last_date
                   FROM records WHERE profile_id=? AND record_type='HKCategoryTypeIdentifierSleepAnalysis'
                   GROUP BY value ORDER BY value""",
                (profile_id,),
            ).fetchall()
        return [dict(row) for row in (*rows, *sleep_rows)]

    def audit_history(self, profile_id: str | None, limit: int = 500) -> list[dict]:
        with self.connect() as db:
            query = """SELECT a.occurred_at,a.action,a.details,p.name AS profile_name
                       FROM audit_log a LEFT JOIN profiles p ON p.id=a.profile_id"""
            if profile_id:
                rows = db.execute(
                    query + " WHERE a.profile_id=? ORDER BY a.occurred_at DESC LIMIT ?",
                    (profile_id, limit),
                ).fetchall()
            else:
                rows = db.execute(
                    query + " ORDER BY a.occurred_at DESC LIMIT ?", (limit,)
                ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["details"] = json.loads(item["details"])
            result.append(item)
        return result
