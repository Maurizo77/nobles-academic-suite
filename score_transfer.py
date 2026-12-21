"""Export and safely import class results between Nobles installations."""

import json
import re

import database as db
from assessment_rules import DOMAIN_TRAITS, validate_scores


FORMAT = "nobles-class-results"
MAX_BYTES = 5_000_000
TERMS = {"First Term", "Second Term", "Third Term"}


def _key(value):
    return " ".join(str(value or "").split()).casefold()


def _context(session, term, report_type):
    match = re.fullmatch(r"(\d{4})/(\d{4})", session) if isinstance(session, str) else None
    if (not match or int(match[2]) != int(match[1]) + 1 or not isinstance(term, str) or term not in TERMS
            or not isinstance(report_type, str) or report_type not in {"Term Report", "Mid-term Report"}):
        raise ValueError("The file has an invalid academic session, term or report type.")


def _school(conn):
    row = conn.execute("SELECT value FROM settings WHERE key='school_name'").fetchone()
    return row[0] if row else "Nobles International School"


def export_class(class_id, session, term, report_type):
    """Export saved raw marks and observed ratings for one class and period."""
    _context(session, term, report_type)
    with db.connect() as conn:
        cls = conn.execute("SELECT * FROM classes WHERE id=?", (class_id,)).fetchone()
        if cls is None:
            raise ValueError("The selected class does not exist.")
        students = []
        reports = conn.execute(
            "SELECT r.id,st.admission_no,st.name FROM reports r JOIN students st ON st.id=r.student_id "
            "WHERE r.class_id_snapshot=? AND r.session=? AND r.term=? AND r.report_type=? "
            "ORDER BY st.name COLLATE NOCASE,st.admission_no", (class_id, session, term, report_type),
        ).fetchall()
        for report in reports:
            scores = []
            for row in conn.execute(
                "SELECT sub.name,sc.first_score,sc.second_score,sc.exam_score FROM scores sc "
                "JOIN subjects sub ON sub.id=sc.subject_id WHERE sc.report_id=? ORDER BY sub.name COLLATE NOCASE", (report["id"],),
            ):
                first, second, exam = row["first_score"], row["second_score"], row["exam_score"]
                validate_scores(report_type, first, second, exam)
                if any(value is not None for value in (first, second, exam)):
                    scores.append({"subject": row["name"], "first": first, "second": second, "exam": exam})
            ratings = [dict(row) for row in conn.execute(
                "SELECT domain,trait,rating FROM ratings WHERE report_id=? AND rating IS NOT NULL ORDER BY domain,trait", (report["id"],),
            )]
            if scores or ratings:
                students.append({"admission_no": report["admission_no"], "name": report["name"], "scores": scores, "ratings": ratings})
        if not students:
            raise ValueError("There are no saved scores or ratings for this class and period.")
        return {"format": FORMAT, "version": 1, "school": _school(conn),
                "class": {"level": cls["level"], "name": cls["class_name"], "arm": cls["arm"]},
                "session": session, "term": term, "report_type": report_type, "students": students}


def read_transfer(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError("The transfer file is too large.")
    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeError, json.JSONDecodeError, RecursionError) as err:
        raise ValueError("Choose a valid Nobles class results JSON file.") from err
    if not isinstance(payload, dict) or payload.get("format") != FORMAT or payload.get("version") != 1:
        raise ValueError("This file is not a supported Nobles class results export.")
    return payload


def _plan(conn, payload):
    if not isinstance(payload, dict) or payload.get("format") != FORMAT or payload.get("version") != 1:
        raise ValueError("Unsupported results file.")
    session, term, report_type = (payload.get(key) for key in ("session", "term", "report_type"))
    _context(session, term, report_type)
    if _key(payload.get("school")) != _key(_school(conn)):
        raise ValueError("The school name in this file differs from the laptop school settings.")
    identity = payload.get("class")
    if (not isinstance(identity, dict) or not isinstance(identity.get("level"), str)
            or identity["level"] not in {"Junior", "Senior"} or not isinstance(identity.get("name"), str)
            or not _key(identity["name"]) or not isinstance(identity.get("arm"), str)):
        raise ValueError("The file has an invalid class identity.")
    classes = [row for row in conn.execute("SELECT * FROM classes WHERE level=?", (identity["level"],))
               if _key(row["class_name"]) == _key(identity.get("name")) and _key(row["arm"]) == _key(identity.get("arm"))]
    if len(classes) != 1:
        raise ValueError("The matching class and arm must exist on the laptop first.")
    cls = classes[0]
    subjects = {}
    for row in conn.execute("SELECT id,name FROM subjects WHERE level=?", (cls["level"],)):
        subjects.setdefault(_key(row["name"]), []).append(row["id"])
    roster = {}
    for row in conn.execute(
        "SELECT st.id,st.admission_no,st.name,st.class_id,r.id report_id,r.class_id_snapshot FROM students st "
        "LEFT JOIN reports r ON r.student_id=st.id AND r.session=? AND r.term=? AND r.report_type=?", (session, term, report_type),
    ):
        if row["class_id"] == cls["id"] or row["class_id_snapshot"] == cls["id"]:
            roster.setdefault(_key(row["admission_no"]), []).append(row)
    entries = payload.get("students")
    if not isinstance(entries, list) or not 1 <= len(entries) <= 2000:
        raise ValueError("The file must contain between 1 and 2,000 students.")
    seen_students, plans = set(), []
    counts = {"students": 0, "scores": 0, "ratings": 0, "conflicts": 0, "conflict_details": []}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Invalid student entry.")
        admission = _key(entry.get("admission_no"))
        matches = roster.get(admission, [])
        if not admission or admission in seen_students or len(matches) != 1:
            raise ValueError("A student admission number is missing, duplicated or unmatched in the selected class.")
        seen_students.add(admission)
        student = matches[0]
        if not _key(entry.get("name")) or _key(entry["name"]) != _key(student["name"]):
            raise ValueError("A student name differs from the laptop roster for the matching admission number.")
        if student["class_id_snapshot"] not in (None, cls["id"]):
            raise ValueError("A student already has this report period under a different class.")
        rid = student["report_id"]
        incoming_scores, incoming_ratings = entry.get("scores", []), entry.get("ratings", [])
        if not isinstance(incoming_scores, list) or not isinstance(incoming_ratings, list):
            raise ValueError("Invalid score or rating list.")
        score_plan, rating_plan, seen_subjects, seen_traits = [], [], set(), set()
        for score in incoming_scores:
            if not isinstance(score, dict):
                raise ValueError("Invalid subject score.")
            subject = _key(score.get("subject"))
            ids = subjects.get(subject, [])
            if not subject or subject in seen_subjects or len(ids) != 1:
                raise ValueError("A subject is duplicated or missing from the laptop subject list.")
            seen_subjects.add(subject)
            values = [score.get(key) for key in ("first", "second", "exam")]
            validate_scores(report_type, *values)
            if all(value is None for value in values):
                continue
            old = conn.execute("SELECT first_score,second_score,exam_score FROM scores WHERE report_id=? AND subject_id=?", (rid, ids[0])).fetchone() if rid else None
            previous = list(old) if old else [None, None, None]
            differences = [(label, a, b) for label, a, b in zip(("First", "Second", "Exam"), previous, values)
                           if a is not None and b is not None and a != b]
            if differences:
                counts["conflicts"] += 1
                if len(counts["conflict_details"]) < 100:
                    counts["conflict_details"].append({"Student": student["name"], "Item": score["subject"],
                        "Saved": ", ".join(f"{label}: {a}" for label, a, b in differences),
                        "Incoming": ", ".join(f"{label}: {b}" for label, a, b in differences)})
            merged = [b if b is not None else a for a, b in zip(previous, values)]
            validate_scores(report_type, *merged)
            score_plan.append((ids[0], merged))
            counts["scores"] += 1
        for rating in incoming_ratings:
            if not isinstance(rating, dict):
                raise ValueError("Invalid domain rating.")
            domain, trait, value = rating.get("domain"), rating.get("trait"), rating.get("rating")
            if (not isinstance(domain, str) or not isinstance(trait, str) or trait not in DOMAIN_TRAITS.get(domain, [])
                    or (domain, trait) in seen_traits or isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5):
                raise ValueError("A domain rating is invalid or duplicated.")
            seen_traits.add((domain, trait))
            old = conn.execute("SELECT rating FROM ratings WHERE report_id=? AND domain=? AND trait=?", (rid, domain, trait)).fetchone() if rid else None
            if old and old[0] is not None and old[0] != value:
                counts["conflicts"] += 1
                if len(counts["conflict_details"]) < 100:
                    counts["conflict_details"].append({"Student": student["name"], "Item": trait,
                        "Saved": str(old[0]), "Incoming": str(value)})
            rating_plan.append((domain, trait, value))
            counts["ratings"] += 1
        if score_plan or rating_plan:
            plans.append((student["id"], rid, score_plan, rating_plan))
            counts["students"] += 1
    if not plans:
        raise ValueError("The file contains no scores or ratings to import.")
    return cls, (session, term, report_type), plans, counts


def import_class(payload, *, apply=False, replace=False):
    """Preview or atomically import a file. Blank fields never erase saved values."""
    with db.connect() as conn:
        if apply:
            conn.execute("BEGIN IMMEDIATE")
        cls, context, plans, counts = _plan(conn, payload)
        if not apply:
            return counts
        if counts["conflicts"] and not replace:
            raise ValueError("Existing marks or ratings differ. Review the conflicts and explicitly allow replacement.")
        session, term, report_type = context
        changed_subjects = set()
        for student_id, rid, scores, ratings in plans:
            if not rid:
                cur = conn.execute(
                    "INSERT INTO reports(student_id,session,term,report_type,class_id_snapshot,class_level_snapshot,"
                    "class_name_snapshot,class_arm_snapshot,class_teacher_snapshot) VALUES (?,?,?,?,?,?,?,?,?)",
                    (student_id, session, term, report_type, cls["id"], cls["level"], cls["class_name"], cls["arm"], cls["class_teacher"]),
                )
                rid = cur.lastrowid
            else:
                conn.execute(
                    "UPDATE reports SET class_id_snapshot=COALESCE(class_id_snapshot,?), "
                    "class_level_snapshot=CASE WHEN class_level_snapshot='' THEN ? ELSE class_level_snapshot END, "
                    "class_name_snapshot=CASE WHEN class_name_snapshot='' THEN ? ELSE class_name_snapshot END, "
                    "class_arm_snapshot=CASE WHEN class_arm_snapshot='' THEN ? ELSE class_arm_snapshot END, "
                    "class_teacher_snapshot=CASE WHEN class_teacher_snapshot='' THEN ? ELSE class_teacher_snapshot END WHERE id=?",
                    (cls["id"], cls["level"], cls["class_name"], cls["arm"], cls["class_teacher"], rid),
                )
            for subject_id, values in scores:
                changed_subjects.add(subject_id)
                conn.execute(
                    "INSERT INTO scores(report_id,subject_id,first_score,second_score,exam_score) VALUES (?,?,?,?,?) "
                    "ON CONFLICT(report_id,subject_id) DO UPDATE SET first_score=excluded.first_score,"
                    "second_score=excluded.second_score,exam_score=excluded.exam_score", (rid, subject_id, *values),
                )
            for domain, trait, value in ratings:
                conn.execute(
                    "INSERT INTO ratings(report_id,domain,trait,rating) VALUES (?,?,?,?) "
                    "ON CONFLICT(report_id,domain,trait) DO UPDATE SET rating=excluded.rating", (rid, domain, trait, value),
                )
        for subject_id in changed_subjects:
            db.recalculate_adjustments(conn, cls["id"], session, term, report_type, subject_id)
        db.audit(conn, "file import", "scores_imported_from_file", {"class_id": cls["id"], "session": session, "term": term})
        return counts
