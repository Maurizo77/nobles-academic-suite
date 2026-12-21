"""Preview and apply a school-year promotion without changing historical reports."""

from collections import Counter
import hashlib
import json
import re
from uuid import uuid4

import backup_service
import cloud_store
import database as db
import governance


def session_year(session):
    if not isinstance(session, str) or not re.fullmatch(r"\d{4}/\d{4}", session):
        raise ValueError("Use an academic session such as 2026/2027.")
    start, end = map(int, session.split("/"))
    if not 1900 <= start <= 9998 or end != start + 1:
        raise ValueError("The session must contain consecutive years.")
    return start


def class_label(cls):
    return " · ".join(str(cls[k]) for k in ("level", "class_name", "arm") if cls[k])


def _stage(cls):
    pattern = r"^\s*(?:JSS|JS)\s*([1-3])\b" if cls["level"] == "Junior" else r"^\s*(?:SSS|SS)\s*([1-3])\b"
    match = re.match(pattern, cls["class_name"], re.IGNORECASE)
    return int(match.group(1)) if match else None


def suggest_action(cls, classes):
    stage = _stage(cls)
    if stage is None:
        return "review"
    if cls["level"] == "Senior" and stage == 3:
        return "graduate"
    level = "Senior" if cls["level"] == "Junior" and stage == 3 else cls["level"]
    next_stage = 1 if cls["level"] == "Junior" and stage == 3 else stage + 1
    candidates = [c for c in classes if c["active"] and c["level"] == level and _stage(c) == next_stage]
    same_arm = [c for c in candidates if c["arm"].casefold() == cls["arm"].casefold()]
    if len(same_arm) == 1:
        return f'class:{same_arm[0]["id"]}'
    if len(candidates) == 1:
        return f'class:{candidates[0]["id"]}'
    return "review"


def roster(conn=None):
    def read(connection):
        classes = [dict(r) for r in connection.execute("SELECT * FROM classes ORDER BY id")]
        students = [dict(r) for r in connection.execute("SELECT * FROM students ORDER BY id")]
        history = [dict(r) for r in connection.execute("SELECT * FROM session_transitions ORDER BY id")]
        return classes, students, history
    if conn is not None:
        return read(conn)
    with db.connect() as connection:
        return read(connection)


def make_plan(source, target, class_actions, overrides, conn=None):
    if session_year(target) != session_year(source) + 1:
        raise ValueError("The new session must immediately follow the current session.")
    classes, students, history = roster(conn)
    if any(h["source_session"] == source for h in history):
        raise ValueError("This session has already been transitioned. Review the transition history.")
    if history and history[-1]["target_session"] != source:
        raise ValueError("The source session must match the last completed transition's new session.")
    by_class = {c["id"]: c for c in classes}
    active = [s for s in students if s["active"]]
    if not active:
        raise ValueError("There are no active students to transition.")
    if any(not by_class[s["class_id"]]["active"] for s in active):
        raise ValueError("An active student belongs to an inactive class. Correct the roster first.")
    def target_reports(connection):
        return [tuple(r) for r in connection.execute(
            "SELECT r.id,r.student_id,r.class_id_snapshot FROM reports r JOIN students s ON s.id=r.student_id "
            "WHERE r.session=? AND s.active=1 ORDER BY r.id", (target,))]
    if conn is None:
        with db.connect() as connection:
            future_reports = target_reports(connection)
    else:
        future_reports = target_reports(conn)
    if future_reports:
        raise ValueError("The new session already has reports for active students. Review those records before transitioning.")
    if set(overrides) - {s["id"] for s in active}:
        raise ValueError("A student exception is no longer active. Review the plan.")
    items, errors = [], []
    for student in active:
        action = overrides.get(student["id"], class_actions.get(student["class_id"], "review"))
        destination = None
        if action.startswith("class:"):
            try:
                destination = int(action.split(":", 1)[1])
            except ValueError:
                destination = None
            if destination not in by_class or not by_class[destination]["active"]:
                errors.append("A destination class is missing or inactive.")
                continue
            action = "repeat" if destination == student["class_id"] else "move"
        elif action == "repeat":
            destination = student["class_id"]
        elif action not in {"graduate", "archive"}:
            errors.append("Some students still need a destination or a decision.")
            continue
        items.append({"student_id": student["id"], "from_class_id": student["class_id"],
                      "to_class_id": destination, "action": action})
    moves = {i["student_id"]: i["to_class_id"] for i in items if i["action"] == "move"}
    final_keys = {}
    for student in students:
        class_id = moves.get(student["id"], student["class_id"])
        key = (class_id, student["admission_no"].strip().casefold())
        if key in final_keys and (student["id"] in moves or final_keys[key] in moves):
            errors.append("A destination would contain duplicate admission numbers. Correct them first.")
        final_keys[key] = student["id"]
    digest = hashlib.sha256(json.dumps(
        [source, target, classes, students, history, items, future_reports], sort_keys=True, ensure_ascii=False
    ).encode("utf-8")).hexdigest()
    return {"items": items, "errors": list(dict.fromkeys(errors)), "digest": digest,
            "counts": dict(Counter(i["action"] for i in items)), "classes": by_class,
            "students": {s["id"]: s for s in active}}


def check_cloud_ready():
    """Require the administrator to close entry and receive all submissions first."""
    mode = cloud_store.mode()
    if mode == "online":
        raise ValueError("Run the transition from the laptop administrator app.")
    if not mode:
        if db.setting("_school_id"):
            raise ValueError("Reconnect the laptop to this school's cloud before transitioning.")
        return
    profile = governance.require_bound()
    if not profile["payload"].get("maintenance"):
        raise ValueError("Pause academic entry in School Administration before transitioning.")
    if cloud_store.list_documents("catalog_period:", "period_catalog"):
        raise ValueError("Remove all published periods in Cloud Sync before transitioning.")
    for prefix, kind in (("score:", "scores"), ("rating:", "ratings"), ("draft:", "entry_draft")):
        if cloud_store.list_documents(prefix, kind):
            raise ValueError("Receive pending submissions and resolve or withdraw saved drafts before transitioning.")


def apply_transition(source, target, class_actions, overrides, expected_digest, user):
    if user.get("role") != "Administrator":
        raise ValueError("Only an administrator can transition a session.")
    check_cloud_ready()
    initial = make_plan(source, target, class_actions, overrides)
    if initial["errors"] or initial["digest"] != expected_digest:
        raise ValueError("The roster or plan changed. Review the preview again.")
    backup = backup_service.snapshot("pre-session-transition")
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        plan = make_plan(source, target, class_actions, overrides, conn)
        if plan["errors"] or plan["digest"] != expected_digest:
            raise ValueError("The roster changed during backup. Review the preview again.")
        transition_id = conn.execute(
            "INSERT INTO session_transitions(source_session,target_session,actor,backup_path) VALUES (?,?,?,?)",
            (source, target, str(user.get("username", "")), str(backup)),
        ).lastrowid
        # Moving students can temporarily collide with a student's old class admission number.
        # Use unique temporary numbers inside this transaction, then restore the originals.
        nonce = uuid4().hex
        moving = [i for i in plan["items"] if i["action"] == "move"]
        for item in moving:
            student_id = item["student_id"]
            temp = f"__transition_{nonce}_{student_id}"
            conn.execute("UPDATE students SET admission_no=? WHERE id=?", (temp, student_id))
        for item in plan["items"]:
            student_id, action = item["student_id"], item["action"]
            if action == "move":
                conn.execute("UPDATE students SET class_id=?,admission_no=? WHERE id=?",
                             (item["to_class_id"], plan["students"][student_id]["admission_no"], student_id))
            elif action in {"graduate", "archive"}:
                conn.execute("UPDATE students SET active=0 WHERE id=?", (student_id,))
            conn.execute(
                "INSERT INTO session_transition_items(transition_id,student_id,from_class_id,to_class_id,action) VALUES (?,?,?,?,?)",
                (transition_id, student_id, item["from_class_id"], item["to_class_id"], action),
            )
        db.audit(conn, user.get("username", ""), "session_transition", {
            "source": source, "target": target, "counts": plan["counts"], "transition_id": transition_id
        })
    return backup, plan["counts"]
