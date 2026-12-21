"""Consistent local snapshots and guarded restore for the administrator app."""

import hashlib
import os
import shutil
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import database as db


BACKUP_DIR = db.DATA_DIR / "backups"
MAX_RESTORE_BYTES = 200 * 1024 * 1024
REQUIRED = {
    "settings": {"key", "value"}, "staff_accounts": {"id", "username", "password_hash", "role", "active"},
    "classes": {"id", "level", "class_name", "arm"}, "students": {"id", "class_id", "admission_no", "name"},
    "subjects": {"id", "level", "name", "credit", "active"},
    "reports": {"id", "student_id", "session", "term", "report_type", "class_id_snapshot", "class_level_snapshot",
                "class_name_snapshot", "class_arm_snapshot", "class_teacher_snapshot", "principal_comment", "days_present", "days_open"},
    "scores": {"report_id", "subject_id", "first_score", "second_score", "exam_score"},
    "ratings": {"report_id", "domain", "trait", "rating"}, "grades": {"minimum", "maximum", "letter", "remark", "points"},
}


def validate_database(path):
    conn = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        conn.execute("PRAGMA trusted_schema=OFF")
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or conn.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("The backup failed its database integrity check.")
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view') LIMIT 1").fetchone():
            raise ValueError("The backup contains unsupported database objects.")
        for table, required in REQUIRED.items():
            columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
            if not required <= columns:
                raise ValueError(f"The backup is missing required {table} fields.")
    finally:
        conn.close()


def _name(reason):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"nobles-{stamp}-{reason}-{uuid4().hex[:8]}.sqlite3"


def _snapshot(source, reason):
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    target = BACKUP_DIR / _name(reason)
    temporary = target.with_suffix(".partial")
    try:
        dest = sqlite3.connect(temporary)
        try:
            source.backup(dest, pages=256, sleep=0.05)
        finally:
            dest.close()
        validate_database(temporary)
        temporary.replace(target)
        return target
    finally:
        temporary.unlink(missing_ok=True)


def snapshot(reason="manual"):
    with db.connect() as source:
        return _snapshot(source, reason)


def _digest(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.digest()


def mirror(path, directory):
    folder = Path(directory).expanduser()
    if not folder.is_absolute() or folder.resolve() == BACKUP_DIR.resolve():
        raise ValueError("Choose an absolute backup folder outside the app's backup folder.")
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / path.name
    if target.exists() and _digest(target) == _digest(path):
        return target
    temporary = folder / (path.name + "." + uuid4().hex + ".partial")
    try:
        shutil.copyfile(path, temporary)
        if _digest(temporary) != _digest(path):
            raise ValueError("The backup copy failed verification.")
        temporary.replace(target)
        return target
    finally:
        temporary.unlink(missing_ok=True)


def backup_if_due():
    """Make a daily snapshot while the administrator app is in use."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    candidates = sorted(BACKUP_DIR.glob("nobles-*.sqlite3"), key=lambda p: p.stat().st_mtime, reverse=True)
    latest = candidates[0] if candidates else None
    if latest is None or time.time() - latest.stat().st_mtime >= 86400:
        latest = snapshot("daily")
    destination = db.setting("backup_mirror_dir")
    if destination:
        mirror(latest, destination)
    return latest


def restore(raw, actor):
    if not raw or len(raw) > MAX_RESTORE_BYTES:
        raise ValueError("The backup must be a SQLite file under 200 MB.")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    incoming = BACKUP_DIR / (uuid4().hex + ".restore")
    try:
        incoming.write_bytes(raw)
        validate_database(incoming)
        with db.exclusive_database_access():
            source = sqlite3.connect(incoming.resolve().as_uri() + "?mode=ro", uri=True)
            destination = sqlite3.connect(db.DB_PATH, timeout=30)
            try:
                _snapshot(destination, "before-restore")
                deadline = time.monotonic() + 60

                def progress(status, remaining, total):
                    if time.monotonic() > deadline:
                        raise TimeoutError("Database restore timed out.")

                source.backup(destination, pages=256, progress=progress, sleep=0.05)
            finally:
                source.close()
                destination.close()
        db.init_db()
        with db.connect() as conn:
            db.audit(conn, actor, "database_restored")
    finally:
        incoming.unlink(missing_ok=True)
