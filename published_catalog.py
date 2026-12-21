"""Period-scoped, revision-checked school publications for online entry."""

import re
from contextvars import ContextVar
from functools import lru_cache

import cloud_store as store
import database as db

TERMS = ("First Term", "Second Term", "Third Term")
REPORT_TYPES = ("Term Report", "Mid-term Report")
_current = ContextVar("nobles_period_publication", default=None)


def period_key(session, term, report_type):
    if not re.fullmatch(r"\d{4}/\d{4}", str(session)) or int(session[5:]) != int(session[:4]) + 1:
        raise ValueError("Choose a valid academic session.")
    if term not in TERMS or report_type not in REPORT_TYPES:
        raise ValueError("Choose a valid term and report type.")
    return "catalog_period:" + "-".join((session.replace("/", "-"), term.lower().replace(" ", "-"), report_type.lower().replace(" ", "-")))


def reset():
    _current.set(None)


def current():
    return _current.get()


def clear_cache():
    _document_at_revision.cache_clear()


@lru_cache(maxsize=64)
def _document_at_revision(project, key, revision):
    document = store.get_document(key)
    if not document or document["revision"] != revision:
        raise store.CloudConflict("The publication changed. Reload the period.")
    return document


def load(session, term, report_type):
    key = period_key(session, term, report_type)
    revision = store.get_revision(key)
    if not revision:
        clear_cache()
        return None
    document = _document_at_revision(store.project_url(), key, revision)
    if document["payload"].get("kind") != "period_catalog":
        clear_cache()
        return None
    return document


def activate(session, term, report_type):
    document = load(session, term, report_type)
    _current.set(document)
    return document


def snapshot(session, term, report_type, class_ids):
    period_key(session, term, report_type)
    selected = set(class_ids)
    classes = []
    for cls in db.rows("SELECT * FROM classes WHERE active=1 ORDER BY level,class_name,arm"):
        if cls["id"] not in selected:
            continue
        students = [dict(r) for r in db.rows(
            "SELECT id,admission_no,name,sex FROM students WHERE class_id=? AND active=1 ORDER BY name COLLATE NOCASE,admission_no", (cls["id"],))]
        classes.append({"id": cls["id"], "level": cls["level"], "name": cls["class_name"],
                        "arm": cls["arm"], "teacher": cls["class_teacher"], "students": students})
    if not selected or len(classes) != len(selected):
        raise ValueError("Select at least one active class.")
    subjects = [dict(r) for r in db.rows("SELECT id,level,name,credit FROM subjects WHERE active=1 ORDER BY level,name COLLATE NOCASE")]
    return {"kind": "period_catalog", "school": db.setting("school_name"), "session": session, "term": term,
            "report_type": report_type, "classes": classes, "subjects": subjects}


def classes():
    document = current()
    return [{"id": c["id"], "level": c["level"], "class_name": c["name"], "arm": c["arm"],
             "class_teacher": c.get("teacher", "")} for c in document["payload"]["classes"]] if document else []


def students(class_id):
    document = current()
    if document:
        for cls in document["payload"]["classes"]:
            if cls["id"] == class_id:
                return cls["students"]
    raise ValueError("This class is no longer published for the selected period.")


def subjects(level):
    document = current()
    return [s for s in document["payload"]["subjects"] if s["level"] == level] if document else []


def identity(class_id):
    cls = next((c for c in classes() if c["id"] == class_id), None)
    if not cls:
        raise ValueError("This class is no longer published for the selected period.")
    return {"level": cls["level"], "name": cls["class_name"], "arm": cls["arm"]}


def check_current(payload):
    document = load(payload["session"], payload["term"], payload["report_type"])
    active = current()
    if not document or not active or document["key"] != active["key"] or document["revision"] != active["revision"]:
        raise store.CloudConflict("This period was removed or republished. Reload before editing.")
    return document
