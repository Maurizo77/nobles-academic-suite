"""Sync the Nobles roster and submitted class marks through a private Supabase project."""

import hashlib
import json

import cloud_store as store
import database as db
from assessment_rules import DOMAIN_TRAITS, validate_scores


def _norm(value):
    return " ".join(str(value or "").split()).casefold()


def _hash(parts):
    return hashlib.sha256(json.dumps([_norm(p) for p in parts], ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def item_key(kind, identity, session, term, report_type, *item):
    return kind + ":" + _hash([identity["level"], identity["name"], identity["arm"], session, term, report_type, *item])


def catalog_snapshot():
    classes = []
    for cls in db.rows("SELECT * FROM classes WHERE active=1 ORDER BY level,class_name,arm"):
        students = [dict(row) for row in db.rows(
            "SELECT admission_no,name,sex FROM students WHERE class_id=? AND active=1 ORDER BY admission_no COLLATE NOCASE", (cls["id"],))]
        classes.append({"level": cls["level"], "name": cls["class_name"], "arm": cls["arm"],
                        "teacher": cls["class_teacher"], "students": students})
    subjects = [dict(row) for row in db.rows("SELECT level,name,credit FROM subjects WHERE active=1 ORDER BY level,name COLLATE NOCASE")]
    return {"kind": "catalog", "school": db.setting("school_name"), "classes": classes, "subjects": subjects}


def apply_catalog(payload, *, online=False):
    if not isinstance(payload, dict) or payload.get("kind") != "catalog" or _norm(payload.get("school")) != _norm(db.setting("school_name")):
        raise ValueError("The cloud roster does not match this school.")
    if not isinstance(payload.get("classes"), list) or not isinstance(payload.get("subjects"), list):
        raise ValueError("The cloud roster is invalid.")
    with db.connect() as conn:
        if online:
            # The online database is a cache of the published roster. Preserve rows and IDs
            # while hiding entries that are no longer in the published snapshot.
            conn.execute("UPDATE classes SET active=0")
            conn.execute("UPDATE students SET active=0")
            conn.execute("UPDATE subjects SET active=0")
        for subject in payload["subjects"]:
            if subject.get("level") not in {"Junior", "Senior"} or not _norm(subject.get("name")):
                raise ValueError("Invalid cloud subject.")
            matches = [r for r in conn.execute("SELECT id,name FROM subjects WHERE level=?", (subject["level"],)) if _norm(r["name"]) == _norm(subject["name"])]
            if not matches:
                conn.execute("INSERT INTO subjects(level,name,credit) VALUES (?,?,?)", (subject["level"], subject["name"], float(subject.get("credit") or 1)))
            elif len(matches) > 1:
                raise ValueError("A cloud subject matches more than one local subject.")
            elif online:
                conn.execute("UPDATE subjects SET active=1,credit=? WHERE id=?", (float(subject.get("credit") or 1), matches[0]["id"]))
        for cls in payload["classes"]:
            if cls.get("level") not in {"Junior", "Senior"} or not _norm(cls.get("name")) or not isinstance(cls.get("students"), list):
                raise ValueError("Invalid cloud class.")
            matches = [r for r in conn.execute("SELECT * FROM classes WHERE level=?", (cls["level"],))
                       if _norm(r["class_name"]) == _norm(cls["name"]) and _norm(r["arm"]) == _norm(cls.get("arm"))]
            if len(matches) > 1:
                raise ValueError("A cloud class matches more than one local class.")
            if matches:
                cid = matches[0]["id"]
                if online:
                    conn.execute("UPDATE classes SET active=1,class_teacher=? WHERE id=?", (cls.get("teacher", ""), cid))
            else:
                cid = conn.execute("INSERT INTO classes(level,class_name,arm,class_teacher) VALUES (?,?,?,?)",
                                   (cls["level"], cls["name"], cls.get("arm", ""), cls.get("teacher", ""))).lastrowid
            for student in cls["students"]:
                admission, name = student.get("admission_no"), student.get("name")
                if not _norm(admission) or not _norm(name):
                    raise ValueError("A cloud student needs an admission number and name.")
                found = [r for r in conn.execute("SELECT id,name,admission_no FROM students WHERE class_id=?", (cid,))
                         if _norm(r["admission_no"]) == _norm(admission)]
                if len(found) > 1 or (found and _norm(found[0]["name"]) != _norm(name) and not online):
                    raise ValueError("A cloud admission number has a different name on the laptop. Review the roster first.")
                if found and online:
                    conn.execute("UPDATE students SET name=?,sex=?,active=1 WHERE id=?", (name, student.get("sex", ""), found[0]["id"]))
                elif not found:
                    conn.execute("INSERT INTO students(class_id,admission_no,name,sex) VALUES (?,?,?,?)", (cid, admission, name, student.get("sex", "")))


def publish_catalog(expected):
    revision = store.put_document("catalog", catalog_snapshot(), expected)
    if store.mode() == "online":
        db.set_setting("_cloud_catalog_revision", str(revision))
    return revision


def prepare_online():
    """Refresh the online cache from the authoritative catalog and staff documents."""
    catalog = store.get_document("catalog")
    if catalog and str(catalog["revision"]) != db.setting("_cloud_catalog_revision"):
        apply_catalog(catalog["payload"], online=True)
        db.set_setting("_cloud_catalog_revision", str(catalog["revision"]))
    staff = store.get_document("staff")
    if staff and str(staff["revision"]) != db.setting("_cloud_staff_revision"):
        cache_staff_document(staff)


def cache_staff_document(document):
    """Refresh the local sign-in cache and its revision in one transaction."""
    _apply_staff(document["payload"], document["revision"])


def _apply_staff(payload, revision=None):
    if payload.get("kind") != "staff" or not isinstance(payload.get("accounts"), list):
        raise ValueError("Invalid cloud staff records.")
    with db.connect() as conn:
        conn.execute("DELETE FROM staff_accounts")
        for a in payload["accounts"]:
            conn.execute("INSERT INTO staff_accounts(id,username,display_name,password_hash,role,active) VALUES (?,?,?,?,?,?)",
                         (a["id"], a["username"], a["display_name"], a["password_hash"], a["role"], a["active"]))
        if revision is not None:
            conn.execute("INSERT INTO settings(key,value) VALUES ('_cloud_staff_revision',?) "
                         "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(revision),))


def enable_staff_storage():
    if store.get_document("staff"):
        raise store.CloudConflict("Online staff storage is already enabled.")
    accounts = [dict(r) for r in db.rows("SELECT id,username,display_name,password_hash,role,active FROM staff_accounts ORDER BY id")]
    if not accounts:
        raise ValueError("Create an administrator account first.")
    store.put_document("staff", {"kind": "staff", "accounts": accounts}, 0)


def publish_active_teachers():
    """Copy active laptop teachers to cloud storage, preserving existing accounts."""
    if store.mode() != "local":
        raise ValueError("Publish teacher accounts from the laptop administrator app.")
    doc = store.get_document("staff")
    if not doc or doc["payload"].get("kind") != "staff":
        raise ValueError("Enable online staff storage in the online app first.")
    payload = doc["payload"]
    accounts = payload["accounts"]
    existing = {_norm(a["username"]): a for a in accounts}
    teachers = db.rows(
        "SELECT username,display_name,password_hash FROM staff_accounts "
        "WHERE role='Teacher' AND active=1 ORDER BY id"
    )
    next_id = max((a["id"] for a in accounts), default=0) + 1
    additions = []
    for teacher in teachers:
        username = _norm(teacher["username"])
        match = existing.get(username)
        if match:
            if (match["role"] != "Teacher" or not match["active"]
                    or match["password_hash"] != teacher["password_hash"]):
                raise ValueError("An online username conflicts with a laptop teacher. Review the accounts before publishing.")
            continue
        account = {"id": next_id + len(additions), "username": teacher["username"],
                   "display_name": teacher["display_name"], "password_hash": teacher["password_hash"],
                   "role": "Teacher", "active": 1}
        additions.append(account)
        existing[username] = account
    if additions:
        accounts.extend(additions)
        store.put_document("staff", payload, doc["revision"])
    return len(additions), len(teachers) - len(additions)


def change_staff(operation, **fields):
    """Persist an authorized online staff change with optimistic concurrency."""
    doc = store.get_document("staff")
    if not doc:
        raise ValueError("Enable secure online staff storage in Cloud Sync first.")
    payload = doc["payload"]
    accounts = payload["accounts"]
    if operation == "create_many":
        incoming = fields["accounts"]
        usernames = {_norm(a["username"]) for a in accounts}
        for item in incoming:
            username = _norm(item["username"])
            if username in usernames:
                raise ValueError("A username is already in use. Review the teacher list.")
            usernames.add(username)
        next_id = max((a["id"] for a in accounts), default=0) + 1
        accounts.extend(
            {"username": a["username"], "display_name": a["display_name"],
             "password_hash": a["password_hash"], "role": "Teacher", "active": 1, "id": next_id + index}
            for index, a in enumerate(incoming)
        )
        store.put_document("staff", payload, doc["revision"])
        _apply_staff(payload)
        return None
    if operation == "create":
        if any(_norm(a["username"]) == _norm(fields["username"]) for a in accounts):
            raise ValueError("That username is already in use.")
        account = {**fields, "id": max((a["id"] for a in accounts), default=0) + 1, "active": 1}
        accounts.append(account)
    else:
        account = next((a for a in accounts if a["id"] == fields.pop("staff_id")), None)
        if not account:
            raise ValueError("Staff account not found.")
        if "username" in fields and any(a["id"] != account["id"] and _norm(a["username"]) == _norm(fields["username"]) for a in accounts):
            raise ValueError("That username is already in use.")
        account.update(fields)
    store.put_document("staff", payload, doc["revision"])
    _apply_staff(payload)
    return account["id"]


def selection(class_id):
    cls = db.one("SELECT * FROM classes WHERE id=?", (class_id,))
    if not cls:
        raise ValueError("Class not found.")
    return {"level": cls["level"], "name": cls["class_name"], "arm": cls["arm"]}


def score_document(class_id, subject_id, session, term, report_type, values):
    identity = selection(class_id)
    subject = db.one("SELECT name,level FROM subjects WHERE id=?", (subject_id,))
    if not subject or subject["level"] != identity["level"]:
        raise ValueError("The subject does not match the class level.")
    rows = []
    for sid, first, second, exam in values:
        validate_scores(report_type, first, second, exam)
        student = db.one("SELECT admission_no,name FROM students WHERE id=? AND class_id=? AND active=1", (sid, class_id))
        if not student:
            raise ValueError("A student moved or was archived. Reload the class.")
        if any(v is not None for v in (first, second, exam)):
            rows.append({**dict(student), "first": first, "second": second, "exam": exam})
    return {"kind": "scores", "class": identity, "subject": subject["name"], "session": session,
            "term": term, "report_type": report_type, "rows": rows}


def score_key(class_id, subject_id, session, term, report_type):
    subject = db.one("SELECT name FROM subjects WHERE id=?", (subject_id,))
    return item_key("score", selection(class_id), session, term, report_type, subject["name"])


def load_online_scores(class_id, subject_id, session, term, report_type):
    key = score_key(class_id, subject_id, session, term, report_type)
    doc = store.get_document(key)
    values = {}
    if doc and doc["payload"].get("kind") == "scores":
        roster = {(_norm(s["admission_no"]), _norm(s["name"])): s["id"] for s in db.rows(
            "SELECT id,admission_no,name FROM students WHERE class_id=?", (class_id,))}
        for row in doc["payload"]["rows"]:
            sid = roster.get((_norm(row["admission_no"]), _norm(row["name"])))
            if sid is None:
                raise ValueError("A cloud student does not match the online roster.")
            validate_scores(report_type, row.get("first"), row.get("second"), row.get("exam"))
            values[sid] = {"first_score": row.get("first"), "second_score": row.get("second"), "exam_score": row.get("exam")}
    return (doc["revision"] if doc else 0), values


def save_online_scores(class_id, subject_id, session, term, report_type, values, expected):
    payload = score_document(class_id, subject_id, session, term, report_type, values)
    catalog = store.get_document("catalog")
    if not catalog:
        raise ValueError("Publish the school roster from Cloud Sync before entering online scores.")
    data = catalog["payload"]
    cls = payload["class"]
    matches = [c for c in data["classes"] if _norm(c["level"]) == _norm(cls["level"])
               and _norm(c["name"]) == _norm(cls["name"]) and _norm(c["arm"]) == _norm(cls["arm"])]
    if len(matches) != 1 or not any(_norm(s["level"]) == _norm(cls["level"]) and _norm(s["name"]) == _norm(payload["subject"]) for s in data["subjects"]):
        raise ValueError("Publish the class and subject in Cloud Sync before entering online scores.")
    roster = {(_norm(s["admission_no"]), _norm(s["name"])) for s in matches[0]["students"]}
    if any((_norm(r["admission_no"]), _norm(r["name"])) not in roster for r in payload["rows"]):
        raise ValueError("Publish the updated class roster in Cloud Sync before entering scores.")
    key = score_key(class_id, subject_id, session, term, report_type)
    return store.put_document(key, payload, expected)


def rating_key(class_id, session, term, report_type, domain, trait):
    return item_key("rating", selection(class_id), session, term, report_type, domain, trait)


def apply_ratings(key, revision, payload, *, replace=False, cache=False):
    if (payload.get("kind") != "ratings" or payload.get("trait") not in DOMAIN_TRAITS.get(payload.get("domain"), [])):
        raise ValueError("Invalid cloud rating document.")
    cls = _local_class(payload["class"])
    if key != item_key("rating", payload["class"], payload["session"], payload["term"], payload["report_type"], payload["domain"], payload["trait"]):
        raise ValueError("The cloud rating identity does not match its key.")
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE IF NOT EXISTS cloud_receipts (key TEXT PRIMARY KEY, revision INTEGER NOT NULL, payload TEXT NOT NULL)")
        receipt = conn.execute("SELECT * FROM cloud_receipts WHERE key=?", (key,)).fetchone()
        if receipt and receipt["revision"] == revision and not cache:
            return False
        previous = {_norm(r["admission_no"]): r.get("rating") for r in json.loads(receipt["payload"])["rows"]} if receipt and not cache else {}
        roster = {_norm(r["admission_no"]): r for r in conn.execute("SELECT id,admission_no,name FROM students WHERE class_id=?", (cls["id"],))}
        seen = set()
        for row in payload["rows"]:
            admission, value = _norm(row.get("admission_no")), row.get("rating")
            student = roster.get(admission)
            if not student or admission in seen or _norm(student["name"]) != _norm(row.get("name")):
                raise ValueError("A cloud rating student does not match the local roster.")
            seen.add(admission)
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5):
                raise ValueError("A cloud rating must be between 1 and 5.")
            if value is None and not cache:
                continue
            rid = _report(conn, student["id"], cls, payload)
            old = conn.execute("SELECT rating FROM ratings WHERE report_id=? AND domain=? AND trait=?", (rid, payload["domain"], payload["trait"])).fetchone()
            current = old[0] if old else None
            if not cache and not replace and current != value and current != previous.get(admission):
                raise ValueError("A local rating was edited after transfer. Review this cloud submission before replacing it.")
            if value is None:
                conn.execute("DELETE FROM ratings WHERE report_id=? AND domain=? AND trait=?", (rid, payload["domain"], payload["trait"]))
            else:
                conn.execute("INSERT INTO ratings(report_id,domain,trait,rating) VALUES (?,?,?,?) "
                             "ON CONFLICT(report_id,domain,trait) DO UPDATE SET rating=excluded.rating", (rid, payload["domain"], payload["trait"], value))
        if not cache:
            conn.execute("INSERT INTO cloud_receipts(key,revision,payload) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET revision=excluded.revision,payload=excluded.payload",
                         (key, revision, json.dumps(payload, ensure_ascii=False)))
    return True


def load_online_ratings(class_id, session, term, report_type, domain, trait):
    key = rating_key(class_id, session, term, report_type, domain, trait)
    doc = store.get_document(key)
    values = {}
    if doc and doc["payload"].get("kind") == "ratings":
        roster = {(_norm(s["admission_no"]), _norm(s["name"])): s["id"] for s in db.rows(
            "SELECT id,admission_no,name FROM students WHERE class_id=?", (class_id,))}
        for row in doc["payload"]["rows"]:
            sid = roster.get((_norm(row["admission_no"]), _norm(row["name"])))
            if sid is None:
                raise ValueError("A cloud rating student does not match the online roster.")
            values[sid] = row["rating"]
    return (doc["revision"] if doc else 0), values


def save_online_ratings(class_id, session, term, report_type, domain, trait, students, values, expected):
    if trait not in DOMAIN_TRAITS.get(domain, []):
        raise ValueError("Invalid rating trait.")
    rows = []
    for student in students:
        value = values.get(student["id"])
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5):
            raise ValueError("Ratings must be whole numbers from 1 to 5.")
        if value is not None:
            rows.append({"admission_no": student["admission_no"], "name": student["name"], "rating": value})
    catalog = store.get_document("catalog")
    cls = selection(class_id)
    matches = [c for c in catalog["payload"]["classes"] if _norm(c["level"]) == _norm(cls["level"])
               and _norm(c["name"]) == _norm(cls["name"]) and _norm(c["arm"]) == _norm(cls["arm"])] if catalog else []
    roster = {(_norm(s["admission_no"]), _norm(s["name"])) for s in matches[0]["students"]} if len(matches) == 1 else set()
    if not matches or any((_norm(r["admission_no"]), _norm(r["name"])) not in roster for r in rows):
        raise ValueError("Publish the updated class roster in Cloud Sync before entering ratings.")
    payload = {"kind": "ratings", "class": cls, "session": session, "term": term, "report_type": report_type,
               "domain": domain, "trait": trait, "rows": rows}
    return store.put_document(rating_key(class_id, session, term, report_type, domain, trait), payload, expected)


def _local_class(identity):
    matches = [r for r in db.rows("SELECT * FROM classes WHERE level=?", (identity["level"],))
               if _norm(r["class_name"]) == _norm(identity["name"]) and _norm(r["arm"]) == _norm(identity.get("arm"))]
    if len(matches) != 1:
        raise ValueError("Publish or match the class and arm on the laptop first.")
    return matches[0]


def _report(conn, student_id, cls, payload):
    existing = conn.execute("SELECT id,class_id_snapshot FROM reports WHERE student_id=? AND session=? AND term=? AND report_type=?",
                            (student_id, payload["session"], payload["term"], payload["report_type"])).fetchone()
    if existing:
        if existing["class_id_snapshot"] not in (None, cls["id"]):
            raise ValueError("A student has this report period in another class.")
        return existing["id"]
    return conn.execute(
        "INSERT INTO reports(student_id,session,term,report_type,class_id_snapshot,class_level_snapshot,class_name_snapshot,class_arm_snapshot,class_teacher_snapshot) VALUES (?,?,?,?,?,?,?,?,?)",
        (student_id, payload["session"], payload["term"], payload["report_type"], cls["id"], cls["level"], cls["class_name"], cls["arm"], cls["class_teacher"]),
    ).lastrowid


def apply_scores(key, revision, payload, *, replace=False, cache=False):
    """Apply one class/subject snapshot and its receipt together in the local database."""
    if payload.get("kind") != "scores":
        raise ValueError("Invalid score document.")
    cls = _local_class(payload["class"])
    subjects = [r for r in db.rows("SELECT id,name FROM subjects WHERE level=?", (cls["level"],)) if _norm(r["name"]) == _norm(payload["subject"])]
    if len(subjects) != 1:
        raise ValueError("The subject must exist on this installation first.")
    if key != item_key("score", payload["class"], payload["session"], payload["term"], payload["report_type"], payload["subject"]):
        raise ValueError("The cloud score identity does not match its key.")
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("CREATE TABLE IF NOT EXISTS cloud_receipts (key TEXT PRIMARY KEY, revision INTEGER NOT NULL, payload TEXT NOT NULL)")
        receipt = conn.execute("SELECT * FROM cloud_receipts WHERE key=?", (key,)).fetchone()
        if receipt and receipt["revision"] == revision and not cache:
            return False
        previous = { _norm(r["admission_no"]): (r.get("first"), r.get("second"), r.get("exam"))
                     for r in json.loads(receipt["payload"])["rows"] } if receipt and not cache else {}
        roster = {}
        for row in conn.execute("SELECT id,admission_no,name FROM students WHERE class_id=?", (cls["id"],)):
            roster.setdefault(_norm(row["admission_no"]), []).append(row)
        seen = set()
        for row in payload["rows"]:
            admission = _norm(row.get("admission_no"))
            found = roster.get(admission, [])
            if not admission or admission in seen or len(found) != 1 or _norm(found[0]["name"]) != _norm(row.get("name")):
                raise ValueError("A cloud student does not match the local class roster.")
            seen.add(admission)
            incoming = tuple(row.get(k) for k in ("first", "second", "exam"))
            validate_scores(payload["report_type"], *incoming)
            rid = _report(conn, found[0]["id"], cls, payload)
            old = conn.execute("SELECT first_score,second_score,exam_score FROM scores WHERE report_id=? AND subject_id=?", (rid, subjects[0]["id"])).fetchone()
            current = tuple(old) if old else (None, None, None)
            baseline = previous.get(admission, (None, None, None))
            if not cache and not replace and any(new is not None and old != new and old != before
                                                  for old, new, before in zip(current, incoming, baseline)):
                raise ValueError("A local score was edited after transfer. Review this cloud submission before replacing it.")
            merged = tuple(new if new is not None else old for old, new in zip(current, incoming))
            if all(v is None for v in merged):
                conn.execute("DELETE FROM scores WHERE report_id=? AND subject_id=?", (rid, subjects[0]["id"]))
            else:
                conn.execute("INSERT INTO scores(report_id,subject_id,first_score,second_score,exam_score) VALUES (?,?,?,?,?) "
                             "ON CONFLICT(report_id,subject_id) DO UPDATE SET first_score=excluded.first_score,second_score=excluded.second_score,exam_score=excluded.exam_score",
                             (rid, subjects[0]["id"], *merged))
        if not cache:
            conn.execute("INSERT INTO cloud_receipts(key,revision,payload) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET revision=excluded.revision,payload=excluded.payload",
                         (key, revision, json.dumps(payload, ensure_ascii=False)))
    return True


def sync_downloads():
    """Import cloud submissions, then erase their cloud payload after a durable local commit."""
    imported, errors = 0, []
    catalog = store.get_document("catalog")
    if catalog and str(catalog["revision"]) != db.setting("_cloud_local_catalog_revision"):
        apply_catalog(catalog["payload"])
        db.set_setting("_cloud_local_catalog_revision", str(catalog["revision"]))
    for prefix, kind, apply in (("score:", "scores", apply_scores), ("rating:", "ratings", apply_ratings)):
        for doc in store.list_documents(prefix, kind):
            try:
                changed = apply(doc["key"], doc["revision"], doc["payload"])
                store.put_document(doc["key"], {"kind": "ack", "received_revision": doc["revision"]}, doc["revision"])
                imported += int(changed)
            except (ValueError, store.CloudError) as err:
                errors.append({"key": doc["key"], "message": str(err)})
    return imported, errors
