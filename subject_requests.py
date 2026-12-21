"""Teacher suggestions for subjects, reviewed on the administrator laptop."""

from datetime import datetime, timezone
import hashlib

import cloud_store as store
import database as db
import governance
import published_catalog as publications


def _name(value):
    name = " ".join(str(value or "").split())
    if not 2 <= len(name) <= 80 or not all(ch.isprintable() for ch in name):
        raise ValueError("Enter a subject name between 2 and 80 characters.")
    return name


def _key(level, name):
    digest = hashlib.sha256(f"{level}:{governance.norm(name)}".encode("utf-8")).hexdigest()
    return "subject_request:" + digest


def submit(name, class_id, session, term, report_type, user):
    policy = governance.require_writable()
    if user["role"] != "Teacher" or not policy:
        raise ValueError("Only assigned teachers can request a subject.")
    publications.check_current({"session": session, "term": term, "report_type": report_type})
    identity = publications.identity(class_id)
    if not governance.can_class(policy, user["id"], identity):
        raise ValueError("This class is not assigned to your account.")
    name = _name(name)
    level = identity["level"]
    key = _key(level, name)
    existing = store.get_document(key)
    if existing and existing["payload"].get("kind") == "subject_request":
        raise ValueError("This subject already has a request awaiting review.")
    payload = {"kind": "subject_request", "school_id": policy["payload"]["school_id"],
               "name": name, "level": level, "class": identity, "requested_by": user["id"],
               "requested_at": datetime.now(timezone.utc).isoformat()}
    store.put_document(key, payload, existing["revision"] if existing else 0)


def pending():
    if store.mode() != "local":
        return []
    policy = governance.require_bound()
    return [doc for doc in store.list_documents("subject_request:", "subject_request")
            if doc["payload"].get("school_id") == policy["payload"]["school_id"]]


def review(document, approve):
    if store.mode() != "local":
        raise ValueError("Review requests on the administrator laptop.")
    policy = governance.require_bound()
    current = store.get_document(document["key"])
    if not current or current["revision"] != document["revision"]:
        raise store.CloudConflict("The request changed. Reload before reviewing it.")
    data = current["payload"]
    if data.get("kind") != "subject_request" or data.get("school_id") != policy["payload"]["school_id"]:
        raise ValueError("This request does not belong to this school.")
    level, name = data["level"], _name(data["name"])
    if level not in {"Junior", "Senior"} or current["key"] != _key(level, name):
        raise ValueError("This subject request is invalid.")
    if approve:
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            subjects = conn.execute("SELECT id,name,active FROM subjects WHERE level=?", (level,)).fetchall()
            match = next((s for s in subjects if governance.norm(s["name"]) == governance.norm(name)), None)
            if not match or not match["active"]:
                if sum(bool(s["active"]) for s in subjects) >= 25:
                    raise ValueError("This level already has 25 active subjects. Archive one before approving.")
                if match:
                    conn.execute("UPDATE subjects SET active=1 WHERE id=?", (match["id"],))
                else:
                    conn.execute("INSERT INTO subjects(level,name,credit,active) VALUES (?,?,1,1)", (level, name))
    # Keep only a revision marker after review. If this fails, retrying approval
    # is safe because the local subject lookup above is idempotent.
    store.put_document(current["key"], {"kind": "subject_request_closed"}, current["revision"])
