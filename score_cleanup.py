"""Guarded, scoped cleanup of test marks on the administrator laptop."""

import hashlib
import json
from datetime import datetime, timezone
from uuid import uuid4

import backup_service
import cloud_bridge
import cloud_store as store
import database as db
import governance
from assessment_rules import DOMAIN_TRAITS


def _matches(payload, scope, include_ratings):
    if not isinstance(payload, dict) or payload.get("kind") not in ({"scores", "ratings"} if include_ratings else {"scores"}):
        return False
    if any(payload.get(k) != scope[k] for k in ("session", "term", "report_type")):
        return False
    return scope["class"] is None or governance.class_key(payload.get("class", {})) == governance.class_key(scope["class"])


def _scope(class_id, session, term, report_type):
    identity = None
    if class_id is not None:
        row = db.one("SELECT level,class_name,arm FROM classes WHERE id=?", (class_id,))
        if not row:
            raise ValueError("The selected class no longer exists.")
        identity = {"level": row["level"], "name": row["class_name"], "arm": row["arm"]}
    return {"class_id": class_id, "class": identity, "session": session, "term": term, "report_type": report_type}


def _local(conn, scope, include_ratings):
    params = (scope["session"], scope["term"], scope["report_type"], scope["class_id"], scope["class_id"])
    condition = "r.session=? AND r.term=? AND r.report_type=? AND (? IS NULL OR r.class_id_snapshot=?)"
    scores = [dict(r) for r in conn.execute(
        "SELECT sc.report_id,sc.subject_id,sc.first_score,sc.second_score,sc.exam_score FROM scores sc "
        "JOIN reports r ON r.id=sc.report_id WHERE " + condition + " ORDER BY sc.report_id,sc.subject_id", params)]
    ratings = [dict(r) for r in conn.execute(
        "SELECT rt.report_id,rt.domain,rt.trait,rt.rating FROM ratings rt JOIN reports r ON r.id=rt.report_id WHERE "
        + condition + " ORDER BY rt.report_id,rt.domain,rt.trait", params)] if include_ratings else []
    receipts = []
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cloud_receipts'").fetchone():
        for row in conn.execute("SELECT key,revision,payload FROM cloud_receipts ORDER BY key"):
            if _matches(json.loads(row["payload"]), scope, include_ratings):
                receipts.append(dict(row))
    return {"scores": scores, "ratings": ratings, "receipts": receipts}


def _keys(scope, include_ratings):
    result = set()
    for cls in db.rows("SELECT id,level,class_name,arm FROM classes WHERE (? IS NULL OR id=?)",
                       (scope["class_id"], scope["class_id"])):
        identity = {"level": cls["level"], "name": cls["class_name"], "arm": cls["arm"]}
        args = (identity, scope["session"], scope["term"], scope["report_type"])
        for subject in db.rows("SELECT name FROM subjects WHERE level=?", (cls["level"],)):
            result.add(cloud_bridge.item_key("score", *args, subject["name"]))
        if include_ratings:
            for domain, traits in DOMAIN_TRAITS.items():
                for trait in traits:
                    result.add(cloud_bridge.item_key("rating", *args, domain, trait))
    return result


def _cloud(scope, include_ratings):
    if not store.mode():
        if db.setting("_school_id"):
            raise ValueError("Reconnect Cloud Sync before clearing scores for this school.")
        return []
    if store.mode() != "local":
        raise ValueError("Clear test scores only from the laptop administrator app.")
    document = governance.require_bound()
    governance._require_protocol(store.project_url())
    if not document["payload"].get("maintenance"):
        raise ValueError("Pause academic entry in School Administration before clearing connected records.")
    keys = _keys(scope, include_ratings)
    docs = []
    for prefix in ("score:", "rating:", "draft:") if include_ratings else ("score:", "draft:"):
        for doc in store.list_documents(prefix):
            payload = doc["payload"]
            entry = payload.get("data") if payload.get("kind") == "entry_draft" else payload
            key = doc["key"]
            canonical = key if prefix != "draft:" else ":".join(key.split(":")[-2:])
            if canonical in keys or _matches(entry, scope, include_ratings):
                docs.append(doc)
    return sorted(docs, key=lambda d: d["key"])


def prepare(class_id, session, term, report_type, include_ratings=False):
    scope = _scope(class_id, session, term, report_type)
    with db.connect() as conn:
        local = _local(conn, scope, include_ratings)
    cloud = _cloud(scope, include_ratings)
    digest = hashlib.sha256(json.dumps([scope, include_ratings, local, cloud], sort_keys=True,
                                       ensure_ascii=False).encode()).hexdigest()
    return {"scope": scope, "include_ratings": include_ratings, "local": local, "cloud": cloud, "digest": digest}


def clear(plan, actor):
    scope, include_ratings = plan["scope"], plan["include_ratings"]
    current = prepare(scope["class_id"], scope["session"], scope["term"], scope["report_type"], include_ratings)
    if current["digest"] != plan["digest"]:
        raise ValueError("The records changed after the preview. Review a fresh preview before clearing.")
    snapshot = backup_service.snapshot("before-score-cleanup")
    archive = None
    if current["cloud"]:
        archive = backup_service.BACKUP_DIR / ("cloud-before-cleanup-" + uuid4().hex + ".json")
        with archive.open("x", encoding="utf-8") as stream:
            json.dump({"at": datetime.now(timezone.utc).isoformat(), "scope": scope, "documents": current["cloud"]},
                      stream, ensure_ascii=False)
    barriers = {}
    for doc in current["cloud"]:
        revision = store.put_document(doc["key"], {"kind": "reset_ack"}, doc["revision"])
        if doc["key"].startswith(("score:", "rating:")):
            barriers[doc["key"]] = revision
    if store.mode() and not governance.require_bound()["payload"].get("maintenance"):
        raise ValueError("Maintenance ended during cleanup. Local scores were preserved. Review the backup and pause entry again.")
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if _local(conn, scope, include_ratings) != current["local"]:
            raise ValueError("Local records changed during cleanup. Local scores were preserved. Review the backup before retrying.")
        params = (scope["session"], scope["term"], scope["report_type"], scope["class_id"], scope["class_id"])
        reports = "SELECT id FROM reports WHERE session=? AND term=? AND report_type=? AND (? IS NULL OR class_id_snapshot=?)"
        conn.execute("DELETE FROM scores WHERE report_id IN (" + reports + ")", params)
        if include_ratings:
            conn.execute("DELETE FROM ratings WHERE report_id IN (" + reports + ")", params)
        conn.execute("CREATE TABLE IF NOT EXISTS cloud_receipts (key TEXT PRIMARY KEY, revision INTEGER NOT NULL, payload TEXT NOT NULL)")
        for receipt in current["local"]["receipts"]:
            barriers.setdefault(receipt["key"], receipt["revision"])
        for key, revision in barriers.items():
            conn.execute("INSERT INTO cloud_receipts(key,revision,payload) VALUES (?,?,?) "
                         "ON CONFLICT(key) DO UPDATE SET revision=MAX(cloud_receipts.revision,excluded.revision),payload=excluded.payload",
                         (key, revision, '{"kind":"reset","rows":[]}'))
        db.audit(conn, actor, "test_scores_cleared", {"scope": scope, "ratings": include_ratings,
                 "backup": snapshot.name, "cloud_archive": archive.name if archive else ""})
    return snapshot, archive
