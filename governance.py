"""School binding, staff access and manual licence policy for a dedicated project."""

from datetime import date, datetime, timezone
from functools import lru_cache
from uuid import UUID, uuid4

import cloud_store as store
import database as db


def norm(value):
    return " ".join(str(value or "").split()).casefold()


def class_key(identity):
    return tuple(norm(identity.get(field)) for field in ("level", "name", "arm"))


def profile():
    if not store.mode():
        return None
    return store.get_document("governance")


def pin():
    return store.school_pin() if store.mode() == "online" else db.setting("_school_id")


def check_binding(document=None):
    """Reject a configured pin that points at a different school project."""
    if not store.mode():
        return
    document = profile() if document is None else document
    expected = pin()
    if expected and (not document or document["payload"].get("school_id") != expected):
        raise ValueError("This database does not match the configured school ID. Check the school connection.")
    if document and document["payload"].get("kind") != "governance":
        raise ValueError("The school configuration is invalid.")
    return document


def require_bound():
    document = profile()
    check_binding(document)
    if not document or not pin():
        raise ValueError("The administrator must finish school setup and configure the school ID first.")
    return document


def create_or_attach(school_name, requested_id=None):
    if store.mode() != "local":
        raise ValueError("Set up the school ID from the laptop administrator app.")
    name = school_name.strip()
    document = profile()
    existing_pin = pin()
    if document:
        data = document["payload"]
        if data.get("kind") != "governance" or norm(data.get("school_name")) != norm(name):
            raise ValueError("This project belongs to a different school. Check the connection.")
        school_id = data["school_id"]
        if requested_id and str(UUID(requested_id)) != school_id:
            raise ValueError("The requested school ID differs from the connected project.")
        if existing_pin and existing_pin != school_id:
            raise ValueError("The laptop is already bound to a different school.")
    else:
        if existing_pin:
            raise ValueError("The pinned school configuration is missing from this project.")
        catalog = store.get_document("catalog")
        if catalog and catalog["payload"].get("kind") == "catalog" and norm(catalog["payload"].get("school")) != norm(name):
            raise ValueError("The published roster belongs to a different school.")
        requested_id = requested_id or store.deployment_school_id(store.project_url())
        school_id = str(UUID(requested_id)) if requested_id else str(uuid4())
        data = {"kind": "governance", "school_id": school_id, "school_name": name,
                "maintenance": False, "grants": {}, "history": [],
                "license": {"plan": "Pilot", "status": "pilot", "valid_until": "", "teacher_limit": 0, "reference": ""}}
        store.put_document("governance", data, 0)
    UUID(school_id)
    db.set_setting("_school_id", school_id)
    return school_id


def save_profile(document, actor, **changes):
    current = require_bound()
    if current["revision"] != document["revision"]:
        raise store.CloudConflict("School settings changed. Reload before saving.")
    data = dict(current["payload"])
    data.update(changes)
    history = list(data.get("history", []))
    history.append({"at": datetime.now(timezone.utc).isoformat(), "actor": int(actor), "fields": sorted(changes)})
    data["history"] = history[-200:]
    store.put_document("governance", data, current["revision"])


def license_message(data):
    license_data = data.get("license", {})
    status = license_data.get("status")
    if status not in {"pilot", "active", "trial"}:
        return "This school licence is suspended. Contact the administrator."
    expiry = license_data.get("valid_until", "")
    if status in {"active", "trial"} and not expiry:
        return "The school licence needs an expiry date."
    if expiry:
        try:
            if date.today() > date.fromisoformat(expiry):
                return "The school licence has expired. Contact the administrator."
        except ValueError:
            return "The school licence date needs administrator review."
    return ""


def require_writable():
    if not store.mode():
        return None  # Standalone laptop use.
    document = require_bound()
    _require_protocol(store.project_url())
    data = document["payload"]
    if data.get("maintenance"):
        raise ValueError("Academic entry is paused for maintenance. Try again after the administrator resumes it.")
    if message := license_message(data):
        raise ValueError(message)
    return document


@lru_cache(maxsize=4)
def _require_protocol(project):
    try:
        version = store.protocol_version()
    except store.CloudError:
        raise
    except ValueError:
        raise ValueError("The school database needs its production setup completed by an administrator.") from None
    if version < 3:
        raise ValueError("The school database needs the period-access update completed by an administrator.")


def grants_for(document, staff_id):
    return (document or {}).get("payload", {}).get("grants", {}).get(str(staff_id), [])


def can_class(document, staff_id, identity, *, ratings=False):
    return any(class_key(g["class"]) == class_key(identity) and (not ratings or g.get("ratings", False))
               for g in grants_for(document, staff_id))


def can_subject(document, staff_id, identity, subject):
    return any(class_key(g["class"]) == class_key(identity)
               and norm(subject) in {norm(s) for s in g.get("subjects", [])}
               for g in grants_for(document, staff_id))


def require_payload(staff_id, administrator, payload):
    document = require_writable()
    if administrator:
        return document
    if not document:
        raise ValueError("Teacher access requires a configured school connection.")
    identity = payload["class"]
    allowed = (can_subject(document, staff_id, identity, payload["subject"]) if payload["kind"] == "scores"
               else can_class(document, staff_id, identity, ratings=True))
    if not allowed:
        raise ValueError("You do not have permission to enter this class or subject.")
    return document


def check_seats(accounts):
    document = profile()
    if not document:
        return
    check_binding(document)
    limit = int(document["payload"].get("license", {}).get("teacher_limit") or 0)
    if limit and sum(a.get("role") == "Teacher" and bool(a.get("active")) for a in accounts) > limit:
        raise ValueError(f"This licence allows {limit} active teachers. Update the licence before adding more.")
