"""Profile-isolated SQLite persistence and audit logging."""

from __future__ import annotations

import json
import os
import re
import shutil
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
                    first_name TEXT NOT NULL DEFAULT '',
                    last_name TEXT NOT NULL DEFAULT '',
                    age INTEGER,
                    country TEXT NOT NULL DEFAULT '',
                    email TEXT NOT NULL DEFAULT '',
                    picture_path TEXT NOT NULL DEFAULT '',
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
                CREATE INDEX IF NOT EXISTS records_duplicate_lookup
                    ON records(profile_id, record_type, value, unit, start_date, end_date);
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
            columns = {row["name"] for row in db.execute("PRAGMA table_info(profiles)")}
            migrations = {
                "first_name": "TEXT NOT NULL DEFAULT ''",
                "last_name": "TEXT NOT NULL DEFAULT ''",
                "age": "INTEGER",
                "country": "TEXT NOT NULL DEFAULT ''",
                "email": "TEXT NOT NULL DEFAULT ''",
                "picture_path": "TEXT NOT NULL DEFAULT ''",
            }
            for name, definition in migrations.items():
                if name not in columns:
                    db.execute(f"ALTER TABLE profiles ADD COLUMN {name} {definition}")
            db.execute("UPDATE profiles SET first_name=name WHERE first_name=''")

    def audit(self, profile_id: str | None, action: str, details: dict | None = None) -> None:
        with self.connect() as db:
            db.execute(
                "INSERT INTO audit_log(profile_id, occurred_at, action, details) VALUES(?,?,?,?)",
                (profile_id, self.now(), action, json.dumps(details or {}, ensure_ascii=True)),
            )

    def profiles(self) -> list[dict]:
        with self.connect() as db:
            rows = db.execute(
                """SELECT p.id, p.name, p.city, p.first_name, p.last_name, p.age,
                          p.country, p.email, (p.picture_path<>'') AS has_picture, p.created_at,
                          (SELECT COUNT(*) FROM imports i WHERE i.profile_id=p.id) AS import_count
                   FROM profiles p ORDER BY p.created_at"""
            ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _profile_fields(
        name: str,
        first_name: str | None,
        last_name: str,
        age: int | str | None,
        city: str,
        country: str,
        email: str,
    ) -> tuple[str, str, str, int | None, str, str, str]:
        fallback_name = " ".join(name.split())
        first = " ".join((first_name if first_name is not None else fallback_name).split())
        last = " ".join(last_name.split())
        if not first or len(first) > 80:
            raise ValueError("Enter a first name between 1 and 80 characters.")
        if len(last) > 80:
            raise ValueError("Last name must be 80 characters or fewer.")
        display_name = " ".join((first, last)).strip()
        if age in (None, ""):
            normalized_age = None
        else:
            try:
                normalized_age = int(age)
            except (TypeError, ValueError) as exc:
                raise ValueError("Age must be a whole number between 0 and 130.") from exc
            if not 0 <= normalized_age <= 130:
                raise ValueError("Age must be a whole number between 0 and 130.")
        normalized_city = " ".join(city.split())
        normalized_country = " ".join(country.split())
        normalized_email = email.strip()
        if len(normalized_city) > 100 or len(normalized_country) > 100:
            raise ValueError("City and country must be 100 characters or fewer.")
        if len(normalized_email) > 254 or (
            normalized_email
            and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized_email)
        ):
            raise ValueError("Enter a valid email address.")
        return (
            display_name, first, last, normalized_age,
            normalized_city, normalized_country, normalized_email,
        )

    def create_profile(
        self,
        name: str,
        city: str = "",
        *,
        first_name: str | None = None,
        last_name: str = "",
        age: int | str | None = None,
        country: str = "",
        email: str = "",
    ) -> dict:
        (
            display_name, first, last, normalized_age,
            normalized_city, normalized_country, normalized_email,
        ) = self._profile_fields(name, first_name, last_name, age, city, country, email)
        profile_id = str(uuid.uuid4())
        with self.connect() as db:
            db.execute(
                """INSERT INTO profiles
                   (id,name,city,first_name,last_name,age,country,email,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (
                    profile_id, display_name, normalized_city, first, last,
                    normalized_age, normalized_country, normalized_email, self.now(),
                ),
            )
        self.audit(profile_id, "profile_created")
        (self.root / "profiles" / profile_id / "imports").mkdir(parents=True, exist_ok=True)
        return next(item for item in self.profiles() if item["id"] == profile_id)

    def get_profile(self, profile_id: str) -> dict | None:
        with self.connect() as db:
            row = db.execute(
                """SELECT id,name,city,first_name,last_name,age,country,email,picture_path,created_at
                   FROM profiles WHERE id=?""",
                (profile_id,),
            ).fetchone()
        return dict(row) if row else None

    def update_profile(
        self,
        profile_id: str,
        *,
        first_name: str,
        last_name: str = "",
        age: int | str | None = None,
        city: str = "",
        country: str = "",
        email: str = "",
        picture_source: str | Path | None = None,
    ) -> dict:
        current = self.get_profile(profile_id)
        if not current:
            raise ValueError("Profile not found.")
        (
            display_name, first, last, normalized_age,
            normalized_city, normalized_country, normalized_email,
        ) = self._profile_fields("", first_name, last_name, age, city, country, email)
        picture_path = current["picture_path"]
        if picture_source:
            source = Path(picture_source).expanduser().resolve()
            extension = source.suffix.lower()
            if extension not in {".png", ".jpg", ".jpeg", ".webp"} or not source.is_file():
                raise ValueError("Choose a PNG, JPEG, or WebP profile picture.")
            if source.stat().st_size > 5 * 1024 * 1024:
                raise ValueError("Profile pictures must be 5 MB or smaller.")
            with source.open("rb") as image_file:
                header = image_file.read(12)
            valid_image = (
                (extension == ".png" and header.startswith(b"\x89PNG\r\n\x1a\n"))
                or (extension in {".jpg", ".jpeg"} and header.startswith(b"\xff\xd8\xff"))
                or (extension == ".webp" and header[:4] == b"RIFF" and header[8:12] == b"WEBP")
            )
            if not valid_image:
                raise ValueError("The selected file is not a valid PNG, JPEG, or WebP image.")
            picture_directory = self.root / "profiles" / profile_id
            picture_directory.mkdir(parents=True, exist_ok=True)
            destination = picture_directory / f"profile-picture{extension}"
            shutil.copyfile(source, destination)
            picture_path = str(destination)
        with self.connect() as db:
            result = db.execute(
                """UPDATE profiles SET name=?,first_name=?,last_name=?,age=?,city=?,
                   country=?,email=?,picture_path=? WHERE id=?""",
                (
                    display_name, first, last, normalized_age, normalized_city,
                    normalized_country, normalized_email, picture_path, profile_id,
                ),
            )
            if result.rowcount != 1:
                raise ValueError("Profile not found.")
        self.audit(profile_id, "profile_updated", {
            "fields": ["first_name", "last_name", "age", "city", "country", "email"]
            + (["picture"] if picture_source else [])
        })
        return self.get_profile(profile_id)

    def update_city(self, profile_id: str, city: str) -> None:
        profile = self.get_profile(profile_id)
        if not profile:
            raise ValueError("Profile not found.")
        self.update_profile(
            profile_id,
            first_name=profile["first_name"],
            last_name=profile["last_name"],
            age=profile["age"],
            city=city,
            country=profile["country"],
            email=profile["email"],
        )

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
