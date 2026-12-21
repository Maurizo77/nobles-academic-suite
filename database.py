"""SQLite storage for the Nobles Academic Suite."""

from __future__ import annotations

import sqlite3
import threading
import os
from contextlib import contextmanager
from pathlib import Path

from assessment_rules import complete_total, moderate_class_scores, validate_scores
from school_branding import setup_details


BASE_DIR = Path(__file__).resolve().parent
_configured_data_dir = os.environ.get("NOBLES_DATA_DIR", "").strip()
if _configured_data_dir and not Path(_configured_data_dir).is_absolute():
    raise ValueError("NOBLES_DATA_DIR must be an absolute folder path.")
DATA_DIR = Path(_configured_data_dir) if _configured_data_dir else BASE_DIR / "data"
DB_PATH = DATA_DIR / "nobles_academic.sqlite3"
_connection_gate = threading.Condition()
_open_connections = 0
_maintenance = False


def _release_connection():
    global _open_connections
    with _connection_gate:
        _open_connections -= 1
        _connection_gate.notify_all()


@contextmanager
def exclusive_database_access():
    """Wait for this process's connections before restoring a database."""
    global _maintenance
    with _connection_gate:
        if _maintenance:
            raise sqlite3.OperationalError("Database maintenance is already running.")
        _maintenance = True
        if not _connection_gate.wait_for(lambda: _open_connections == 0, timeout=30):
            _maintenance = False
            _connection_gate.notify_all()
            raise sqlite3.OperationalError("Database connections did not close. Try again when the app is idle.")
    try:
        yield
    finally:
        with _connection_gate:
            _maintenance = False
            _connection_gate.notify_all()

JUNIOR_SUBJECTS = [
    "Agricultural Science",
    "Basic Science",
    "Basic Technology",
    "Business Studies",
    "Christian Religious Studies",
    "Creative and Cultural Arts",
    "Digital Technology",
    "English Language",
    "French",
    "History",
    "Home Economics",
    "Ibibio",
    "Mathematics",
    "Music",
    "Physical and Health Education",
    "Social Studies",
    "Horticulture and Crop Production",
]

SENIOR_SUBJECTS = [
    "English Studies",
    "Mathematics",
    "Civic Education",
    "Government",
    "Technical Drawing",
    "Biology",
    "Practical Biology",
    "Agricultural Science",
    "Christian Religious Studies",
    "Computer Studies",
    "Financial Accounting",
    "Commerce",
    "Data Processing",
    "Digital Technology",
    "Literature-in-English",
    "Ibibio",
    "Physics",
    "Chemistry",
    "Economics",
    "Geography",
    "Further Mathematics",
    "Food and Nutrition",
    "French",
]

GRADE_SEED = [
    (95, 100, "A++", "Superlative", 5.0),
    (85, 94.999, "A+", "Outstanding", 4.5),
    (75, 84.999, "A", "Excellent", 4.0),
    (70, 74.999, "B++", "Wonderful", 3.5),
    (65, 69.999, "B+", "Very Good", 3.0),
    (60, 64.999, "B", "Good", 2.5),
    (55, 59.999, "C+", "Credit", 2.0),
    (50, 54.999, "C", "Merit", 1.5),
    (45, 49.999, "D", "Pass", 1.0),
    (40, 44.999, "E", "Fair", 0.5),
    (0, 39.999, "F", "Fail", 0.0),
]

DEFAULT_SETTINGS = {
    "school_name": "Nobles International School",
    "school_address": "Atan Offot, Behind State Secretariat, Uyo, Akwa Ibom State, Nigeria",
    "school_phone": "234-7073336268",
    "school_email": "noblesuyo@gmail.com",
    "principal_name": "",
    "principal_title": "Principal",
}


class SchoolConnection(sqlite3.Connection):
    """Commit or roll back the transaction and always release the file handle."""

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()

    def close(self):
        try:
            super().close()
        finally:
            if getattr(self, "_gate_owned", False):
                self._gate_owned = False
                _release_connection()


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with _connection_gate:
        if not _connection_gate.wait_for(lambda: not _maintenance, timeout=30):
            raise sqlite3.OperationalError("Database maintenance is running. Try again shortly.")
        global _open_connections
        _open_connections += 1
    conn = None
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30, factory=SchoolConnection)
        conn._gate_owned = True
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.execute("PRAGMA synchronous = FULL")
        return conn
    except Exception:
        if conn is not None:
            conn.close()
        else:
            _release_connection()
        raise


def recalculate_adjustments(conn, class_id, session, term, report_type, subject_id):
    """Persist whole adjusted totals for the complete scores in this class and subject."""
    rows = conn.execute(
        "SELECT r.id report_id,r.student_id,r.class_level_snapshot,sc.first_score,sc.second_score,sc.exam_score "
        "FROM reports r JOIN scores sc ON sc.report_id=r.id WHERE r.class_id_snapshot=? "
        "AND r.session=? AND r.term=? AND r.report_type=? AND sc.subject_id=?",
        (class_id, session, term, report_type, subject_id),
    ).fetchall()
    if not rows:
        return
    level = rows[0]["class_level_snapshot"] or conn.execute("SELECT level FROM classes WHERE id=?", (class_id,)).fetchone()[0]
    totals = moderate_class_scores({r["student_id"]: complete_total(dict(r), report_type) for r in rows}, level)
    conn.execute("DELETE FROM adjusted_scores WHERE subject_id=? AND report_id IN "
                 "(SELECT id FROM reports WHERE class_id_snapshot=? AND session=? AND term=? AND report_type=?)",
                 (subject_id, class_id, session, term, report_type))
    conn.executemany("INSERT INTO adjusted_scores(report_id,subject_id,total) VALUES (?,?,?)",
                     [(r["report_id"], subject_id, totals[r["student_id"]]) for r in rows if r["student_id"] in totals])


def init_db() -> None:
    with connect() as conn:
        integrity = conn.execute("PRAGMA quick_check").fetchone()[0]
        if integrity != "ok":
            raise sqlite3.DatabaseError(f"SQLite quick_check failed: {integrity}")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS staff_accounts (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                display_name TEXT NOT NULL DEFAULT '',
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('Administrator','Teacher')),
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS classes (
                id INTEGER PRIMARY KEY,
                level TEXT NOT NULL CHECK(level IN ('Junior','Senior')),
                class_name TEXT NOT NULL,
                arm TEXT NOT NULL DEFAULT '',
                class_teacher TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1,
                UNIQUE(level, class_name, arm)
            );
            CREATE TABLE IF NOT EXISTS students (
                id INTEGER PRIMARY KEY,
                class_id INTEGER NOT NULL REFERENCES classes(id),
                admission_no TEXT NOT NULL,
                name TEXT NOT NULL,
                sex TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1,
                UNIQUE(class_id, admission_no)
            );
            CREATE TABLE IF NOT EXISTS subjects (
                id INTEGER PRIMARY KEY,
                level TEXT NOT NULL CHECK(level IN ('Junior','Senior')),
                name TEXT NOT NULL,
                credit REAL NOT NULL DEFAULT 1,
                active INTEGER NOT NULL DEFAULT 1,
                UNIQUE(level, name)
            );
            CREATE TABLE IF NOT EXISTS reports (
                id INTEGER PRIMARY KEY,
                student_id INTEGER NOT NULL REFERENCES students(id),
                session TEXT NOT NULL,
                term TEXT NOT NULL,
                report_type TEXT NOT NULL CHECK(report_type IN ('Term Report','Mid-term Report')),
                class_id_snapshot INTEGER,
                class_level_snapshot TEXT NOT NULL DEFAULT '',
                class_name_snapshot TEXT NOT NULL DEFAULT '',
                class_arm_snapshot TEXT NOT NULL DEFAULT '',
                class_teacher_snapshot TEXT NOT NULL DEFAULT '',
                principal_comment TEXT NOT NULL DEFAULT '',
                days_present INTEGER,
                days_open INTEGER,
                closing_date TEXT NOT NULL DEFAULT '',
                resumption_date TEXT NOT NULL DEFAULT '',
                promotion_status TEXT NOT NULL DEFAULT '',
                UNIQUE(student_id, session, term, report_type)
            );
            CREATE TABLE IF NOT EXISTS scores (
                id INTEGER PRIMARY KEY,
                report_id INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
                subject_id INTEGER NOT NULL REFERENCES subjects(id),
                first_score REAL,
                second_score REAL,
                exam_score REAL,
                UNIQUE(report_id, subject_id)
            );
            CREATE TABLE IF NOT EXISTS ratings (
                report_id INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
                domain TEXT NOT NULL,
                trait TEXT NOT NULL,
                rating INTEGER,
                PRIMARY KEY(report_id, domain, trait)
            );
            CREATE TABLE IF NOT EXISTS adjusted_scores (
                report_id INTEGER NOT NULL,
                subject_id INTEGER NOT NULL,
                total INTEGER NOT NULL CHECK(total BETWEEN 0 AND 100),
                PRIMARY KEY(report_id, subject_id),
                FOREIGN KEY(report_id, subject_id) REFERENCES scores(report_id, subject_id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS grades (
                id INTEGER PRIMARY KEY,
                minimum REAL NOT NULL,
                maximum REAL NOT NULL,
                letter TEXT NOT NULL,
                remark TEXT NOT NULL,
                points REAL NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS audit_events (
                id INTEGER PRIMARY KEY,
                occurred_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                actor TEXT NOT NULL,
                action TEXT NOT NULL,
                details TEXT NOT NULL DEFAULT '{}'
            );
            CREATE TABLE IF NOT EXISTS session_transitions (
                id INTEGER PRIMARY KEY,
                source_session TEXT NOT NULL UNIQUE,
                target_session TEXT NOT NULL,
                actor TEXT NOT NULL,
                backup_path TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS session_transition_items (
                transition_id INTEGER NOT NULL REFERENCES session_transitions(id),
                student_id INTEGER NOT NULL REFERENCES students(id),
                from_class_id INTEGER NOT NULL REFERENCES classes(id),
                to_class_id INTEGER REFERENCES classes(id),
                action TEXT NOT NULL CHECK(action IN ('move','repeat','graduate','archive')),
                PRIMARY KEY(transition_id, student_id)
            );
            CREATE INDEX IF NOT EXISTS idx_students_class_name ON students(class_id, name);
            CREATE INDEX IF NOT EXISTS idx_reports_context ON reports(session, term, report_type);
            """
        )
        report_columns = {row[1] for row in conn.execute("PRAGMA table_info(reports)")}
        report_migrations = {
            "principal_comment": "TEXT NOT NULL DEFAULT ''",
            "class_id_snapshot": "INTEGER",
            "class_level_snapshot": "TEXT NOT NULL DEFAULT ''",
            "class_name_snapshot": "TEXT NOT NULL DEFAULT ''",
            "class_arm_snapshot": "TEXT NOT NULL DEFAULT ''",
            "class_teacher_snapshot": "TEXT NOT NULL DEFAULT ''",
        }
        for column, declaration in report_migrations.items():
            if column not in report_columns:
                conn.execute(f"ALTER TABLE reports ADD COLUMN {column} {declaration}")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_reports_class_period "
            "ON reports(class_id_snapshot,session,term,report_type)"
        )
        conn.execute(
            "UPDATE reports SET "
            "class_id_snapshot=COALESCE(class_id_snapshot,(SELECT st.class_id FROM students st WHERE st.id=reports.student_id)), "
            "class_level_snapshot=COALESCE(NULLIF(class_level_snapshot,''),(SELECT cl.level FROM students st JOIN classes cl ON cl.id=st.class_id WHERE st.id=reports.student_id)), "
            "class_name_snapshot=COALESCE(NULLIF(class_name_snapshot,''),(SELECT cl.class_name FROM students st JOIN classes cl ON cl.id=st.class_id WHERE st.id=reports.student_id)), "
            "class_arm_snapshot=COALESCE(NULLIF(class_arm_snapshot,''),(SELECT cl.arm FROM students st JOIN classes cl ON cl.id=st.class_id WHERE st.id=reports.student_id)), "
            "class_teacher_snapshot=COALESCE(NULLIF(class_teacher_snapshot,''),(SELECT cl.class_teacher FROM students st JOIN classes cl ON cl.id=st.class_id WHERE st.id=reports.student_id)) "
            "WHERE class_id_snapshot IS NULL OR class_level_snapshot='' OR class_name_snapshot=''"
        )
        version = conn.execute("SELECT value FROM settings WHERE key='_adjusted_scores_version'").fetchone()
        if not version or version[0] != "1":
            groups = conn.execute(
                "SELECT DISTINCT r.class_id_snapshot,r.session,r.term,r.report_type,sc.subject_id "
                "FROM scores sc JOIN reports r ON r.id=sc.report_id WHERE r.class_id_snapshot IS NOT NULL"
            ).fetchall()
            for group in groups:
                recalculate_adjustments(conn, *tuple(group))
            conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES ('_adjusted_scores_version','1')")
        for key, value in (DEFAULT_SETTINGS | setup_details()).items():
            conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES (?,?)", (key, value))
        if conn.execute("SELECT COUNT(*) FROM grades").fetchone()[0] == 0:
            conn.executemany(
                "INSERT INTO grades(minimum,maximum,letter,remark,points) VALUES (?,?,?,?,?)",
                GRADE_SEED,
            )
        existing = {
            row[0].casefold()
            for row in conn.execute("SELECT name FROM subjects WHERE level='Junior'")
        }
        for subject in (() if setup_details() else JUNIOR_SUBJECTS):
            if subject.casefold() not in existing:
                conn.execute(
                    "INSERT INTO subjects(level,name,credit,active) VALUES ('Junior',?,1,1)",
                    (subject,),
                )
        existing = {
            row[0].casefold()
            for row in conn.execute("SELECT name FROM subjects WHERE level='Senior'")
        }
        for subject in (() if setup_details() else SENIOR_SUBJECTS):
            if subject.casefold() not in existing:
                conn.execute(
                    "INSERT INTO subjects(level,name,credit,active) VALUES ('Senior',?,1,1)",
                    (subject,),
                )


def rows(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    with connect() as conn:
        return list(conn.execute(sql, params).fetchall())


def one(sql: str, params: tuple = ()) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute(sql, params).fetchone()


def run(sql: str, params: tuple = ()) -> int:
    with connect() as conn:
        cur = conn.execute(sql, params)
        return cur.lastrowid or cur.rowcount


def audit(conn, actor, action, details=None):
    import json
    conn.execute("INSERT INTO audit_events(actor,action,details) VALUES (?,?,?)",
                 (str(actor), action, json.dumps(details or {}, sort_keys=True)))


def setting(key: str, default: str = "") -> str:
    row = one("SELECT value FROM settings WHERE key=?", (key,))
    return row[0] if row else default


def set_setting(key: str, value: str) -> None:
    run(
        "INSERT INTO settings(key,value) VALUES (?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )


def staff_count() -> int:
    return int(one("SELECT COUNT(*) FROM staff_accounts")[0])


def staff_by_username(username: str) -> sqlite3.Row | None:
    return one(
        "SELECT * FROM staff_accounts WHERE username=? COLLATE NOCASE",
        (username.strip(),),
    )


def staff_by_id(staff_id: int) -> sqlite3.Row | None:
    return one("SELECT * FROM staff_accounts WHERE id=?", (staff_id,))


def staff_accounts() -> list[sqlite3.Row]:
    return rows(
        "SELECT id,username,display_name,role,active,created_at "
        "FROM staff_accounts ORDER BY display_name COLLATE NOCASE,username COLLATE NOCASE"
    )


def create_teacher_accounts(accounts: list[dict]) -> None:
    """Save a reviewed batch together, using the configured staff store."""
    if not accounts:
        return
    import cloud_store

    if cloud_store.mode() == "online":
        import cloud_bridge

        cloud_bridge.change_staff("create_many", accounts=accounts)
        return
    with connect() as conn:
        conn.executemany(
            "INSERT INTO staff_accounts(username,display_name,password_hash,role) VALUES (?,?,?,'Teacher')",
            [(a["username"], a["display_name"], a["password_hash"]) for a in accounts],
        )


def create_staff_account(
    username: str,
    display_name: str,
    password_hash: str,
    role: str,
) -> int:
    import cloud_store
    if cloud_store.mode() == "online":
        import cloud_bridge
        if cloud_store.get_document("staff"):
            return cloud_bridge.change_staff("create", username=username.strip(), display_name=display_name.strip(),
                                             password_hash=password_hash, role=role)
        if role != "Administrator" or staff_count():
            raise ValueError("Enable online staff storage in Cloud Sync before creating staff accounts.")
    return run(
        "INSERT INTO staff_accounts(username,display_name,password_hash,role) VALUES (?,?,?,?)",
        (username.strip(), display_name.strip(), password_hash, role),
    )


def update_staff_password(staff_id: int, password_hash: str) -> None:
    import cloud_store
    if cloud_store.mode() == "online":
        import cloud_bridge
        cloud_bridge.change_staff("update", staff_id=staff_id, password_hash=password_hash)
        return
    run("UPDATE staff_accounts SET password_hash=? WHERE id=?", (password_hash, staff_id))


def update_staff_details(staff_id: int, username: str, display_name: str, role: str) -> None:
    import cloud_store
    if cloud_store.mode() == "online":
        import cloud_bridge
        cloud_bridge.change_staff("update", staff_id=staff_id, username=username.strip(), display_name=display_name.strip(), role=role)
        return
    run(
        "UPDATE staff_accounts SET username=?,display_name=?,role=? WHERE id=?",
        (username.strip(), display_name.strip(), role, staff_id),
    )


def set_staff_active(staff_id: int, active: bool) -> None:
    import cloud_store
    if cloud_store.mode() == "online":
        import cloud_bridge
        cloud_bridge.change_staff("update", staff_id=staff_id, active=1 if active else 0)
        return
    run("UPDATE staff_accounts SET active=? WHERE id=?", (1 if active else 0, staff_id))


def get_or_create_report(student_id: int, session: str, term: str, report_type: str) -> int:
    with connect() as conn:
        class_row = conn.execute(
            "SELECT cl.id,cl.level,cl.class_name,cl.arm,cl.class_teacher "
            "FROM students st JOIN classes cl ON cl.id=st.class_id WHERE st.id=?",
            (student_id,),
        ).fetchone()
        if class_row is None:
            raise ValueError("The student is not linked to an active class record.")
        conn.execute(
            "INSERT OR IGNORE INTO reports(student_id,session,term,report_type,class_id_snapshot,"
            "class_level_snapshot,class_name_snapshot,class_arm_snapshot,class_teacher_snapshot) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (student_id, session, term, report_type, class_row["id"], class_row["level"],
             class_row["class_name"], class_row["arm"], class_row["class_teacher"]),
        )
        conn.execute(
            "UPDATE reports SET class_id_snapshot=COALESCE(class_id_snapshot,?), "
            "class_level_snapshot=CASE WHEN class_level_snapshot='' THEN ? ELSE class_level_snapshot END, "
            "class_name_snapshot=CASE WHEN class_name_snapshot='' THEN ? ELSE class_name_snapshot END, "
            "class_arm_snapshot=CASE WHEN class_arm_snapshot='' THEN ? ELSE class_arm_snapshot END, "
            "class_teacher_snapshot=CASE WHEN class_teacher_snapshot='' THEN ? ELSE class_teacher_snapshot END "
            "WHERE student_id=? AND session=? AND term=? AND report_type=?",
            (class_row["id"], class_row["level"], class_row["class_name"], class_row["arm"],
             class_row["class_teacher"], student_id, session, term, report_type),
        )
        return int(
            conn.execute(
                "SELECT id FROM reports WHERE student_id=? AND session=? AND term=? AND report_type=?",
                (student_id, session, term, report_type),
            ).fetchone()[0]
        )


def upsert_score(report_id: int, subject_id: int, first, second, exam) -> None:
    with connect() as conn:
        report = conn.execute("SELECT class_id_snapshot,session,term,report_type FROM reports WHERE id=?", (report_id,)).fetchone()
        if not report:
            raise ValueError("Report not found.")
        validate_scores(report["report_type"], first, second, exam)
        if all(value is None for value in (first, second, exam)):
            conn.execute("DELETE FROM scores WHERE report_id=? AND subject_id=?", (report_id, subject_id))
        else:
            conn.execute(
                "INSERT INTO scores(report_id,subject_id,first_score,second_score,exam_score) VALUES (?,?,?,?,?) "
                "ON CONFLICT(report_id,subject_id) DO UPDATE SET first_score=excluded.first_score, "
                "second_score=excluded.second_score, exam_score=excluded.exam_score",
                (report_id, subject_id, first, second, exam),
            )
        recalculate_adjustments(conn, report["class_id_snapshot"], report["session"], report["term"], report["report_type"], subject_id)


def save_rating_batch(class_id: int, session: str, term: str, report_type: str,
                      domain: str, trait: str, updates: list[tuple[int, int | None, int | None]],
                      fill_blanks: bool = False) -> int:
    """Save one observed trait for a class, preserving other report details."""
    if domain not in ("Affective", "Psychomotor") or not trait.strip():
        raise ValueError("Choose a valid domain and trait.")
    with connect() as conn:
        class_row = conn.execute("SELECT * FROM classes WHERE id=? AND active=1", (class_id,)).fetchone()
        if class_row is None:
            raise ValueError("This class is no longer active. Reload the page.")
        saved = 0
        for student_id, previous, rating in updates:
            if rating is not None and (not isinstance(rating, int) or not 1 <= rating <= 5):
                raise ValueError("Ratings must be whole numbers from 1 to 5, or blank.")
            student = conn.execute(
                "SELECT id FROM students WHERE id=? AND class_id=? AND active=1", (student_id, class_id)
            ).fetchone()
            if student is None:
                raise ValueError("A student has moved or been archived. Reload the page.")
            conn.execute(
                "INSERT OR IGNORE INTO reports(student_id,session,term,report_type,class_id_snapshot,"
                "class_level_snapshot,class_name_snapshot,class_arm_snapshot,class_teacher_snapshot) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (student_id, session, term, report_type, class_id, class_row["level"], class_row["class_name"],
                 class_row["arm"], class_row["class_teacher"]),
            )
            report = conn.execute(
                "SELECT id,class_id_snapshot FROM reports WHERE student_id=? AND session=? AND term=? AND report_type=?",
                (student_id, session, term, report_type),
            ).fetchone()
            if report["class_id_snapshot"] not in (None, class_id):
                raise ValueError("A student already has a report in another class for this period. Reload the page.")
            conn.execute(
                "UPDATE reports SET class_id_snapshot=COALESCE(class_id_snapshot,?), "
                "class_level_snapshot=CASE WHEN class_level_snapshot='' THEN ? ELSE class_level_snapshot END, "
                "class_name_snapshot=CASE WHEN class_name_snapshot='' THEN ? ELSE class_name_snapshot END, "
                "class_arm_snapshot=CASE WHEN class_arm_snapshot='' THEN ? ELSE class_arm_snapshot END, "
                "class_teacher_snapshot=CASE WHEN class_teacher_snapshot='' THEN ? ELSE class_teacher_snapshot END WHERE id=?",
                (class_id, class_row["level"], class_row["class_name"], class_row["arm"], class_row["class_teacher"], report["id"]),
            )
            current = conn.execute(
                "SELECT rating FROM ratings WHERE report_id=? AND domain=? AND trait=?", (report["id"], domain, trait)
            ).fetchone()
            current_rating = current["rating"] if current else None
            if fill_blanks and current_rating is not None:
                continue
            if not fill_blanks and current_rating != previous:
                raise ValueError("A rating changed since this page was loaded. Reload before saving.")
            if rating is None:
                conn.execute("DELETE FROM ratings WHERE report_id=? AND domain=? AND trait=?", (report["id"], domain, trait))
            else:
                conn.execute(
                    "INSERT INTO ratings(report_id,domain,trait,rating) VALUES (?,?,?,?) "
                    "ON CONFLICT(report_id,domain,trait) DO UPDATE SET rating=excluded.rating",
                    (report["id"], domain, trait, rating),
                )
            saved += 1
        return saved


def save_score_batch(class_id: int, subject_id: int, session: str, term: str,
                     report_type: str, score_rows: list[tuple[int, float | None, float | None, float | None]]) -> None:
    """Save an entire class/subject score grid atomically, preserving report class snapshots."""
    with connect() as conn:
        class_row = conn.execute("SELECT * FROM classes WHERE id=? AND active=1", (class_id,)).fetchone()
        subject_row = conn.execute("SELECT level FROM subjects WHERE id=? AND active=1", (subject_id,)).fetchone()
        if class_row is None:
            raise ValueError("The selected class is no longer active. Reload the page and try again.")
        if subject_row is None or subject_row["level"] != class_row["level"]:
            raise ValueError("The subject does not belong to the selected class level. Reload and select it again.")

        for student_id, first, second, exam in score_rows:
            validate_scores(report_type, first, second, exam)
            student = conn.execute(
                "SELECT id FROM students WHERE id=? AND class_id=? AND active=1",
                (student_id, class_id),
            ).fetchone()
            if student is None:
                raise ValueError("A student in this score grid has moved or been archived. Reload the page before saving.")

            conn.execute(
                "INSERT OR IGNORE INTO reports(student_id,session,term,report_type,class_id_snapshot,"
                "class_level_snapshot,class_name_snapshot,class_arm_snapshot,class_teacher_snapshot) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (student_id, session, term, report_type, class_row["id"], class_row["level"],
                 class_row["class_name"], class_row["arm"], class_row["class_teacher"]),
            )
            report = conn.execute(
                "SELECT id,class_id_snapshot FROM reports WHERE student_id=? AND session=? AND term=? AND report_type=?",
                (student_id, session, term, report_type),
            ).fetchone()
            if report["class_id_snapshot"] not in (None, class_id):
                raise ValueError("A student already has this report period under another class. No marks in this batch were saved.")
            conn.execute(
                "UPDATE reports SET class_id_snapshot=COALESCE(class_id_snapshot,?), "
                "class_level_snapshot=CASE WHEN class_level_snapshot='' THEN ? ELSE class_level_snapshot END, "
                "class_name_snapshot=CASE WHEN class_name_snapshot='' THEN ? ELSE class_name_snapshot END, "
                "class_arm_snapshot=CASE WHEN class_arm_snapshot='' THEN ? ELSE class_arm_snapshot END, "
                "class_teacher_snapshot=CASE WHEN class_teacher_snapshot='' THEN ? ELSE class_teacher_snapshot END "
                "WHERE id=?",
                (class_row["id"], class_row["level"], class_row["class_name"], class_row["arm"],
                 class_row["class_teacher"], report["id"]),
            )
            values = (first, second, exam)
            if all(value is None for value in values):
                conn.execute("DELETE FROM scores WHERE report_id=? AND subject_id=?", (report["id"], subject_id))
            else:
                conn.execute(
                    "INSERT INTO scores(report_id,subject_id,first_score,second_score,exam_score) VALUES (?,?,?,?,?) "
                    "ON CONFLICT(report_id,subject_id) DO UPDATE SET first_score=excluded.first_score, "
                    "second_score=excluded.second_score, exam_score=excluded.exam_score",
                    (report["id"], subject_id, first, second, exam),
                )
        recalculate_adjustments(conn, class_id, session, term, report_type, subject_id)
