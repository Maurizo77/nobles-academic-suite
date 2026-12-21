"""Administrator controls for school setup, access and manual licensing."""

from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
import sqlite3

import streamlit as st

import cloud_store as store
import database as db
import governance
import backup_service
import score_cleanup
import auth
import cloud_bridge


def _identity(cls):
    return {key: cls.get(key, "") for key in ("level", "name", "arm")}


def _label(cls):
    return " ".join(str(cls.get(key, "")).strip() for key in ("name", "arm")).strip() + " · " + cls["level"]


def _save(document, user, **changes):
    try:
        governance.save_profile(document, user["id"], **changes)
    except ValueError as err:
        st.error(str(err))
    else:
        st.success("School administration settings saved.")
        st.rerun()


def _remove_class(grants, identity):
    for staff_id, entries in grants.items():
        grants[staff_id] = [entry for entry in entries if governance.class_key(entry["class"]) != governance.class_key(identity)]


def _access_controls(document, user):
    st.subheader("Teacher access")
    if store.mode() != "local":
        st.info("Manage teacher class and subject assignments in the laptop administrator app.")
        return
    staff_doc = store.get_document("staff")
    if not staff_doc:
        st.info("Enable online staff accounts in Cloud Sync first.")
        return
    catalog = cloud_bridge.catalog_snapshot()
    teachers = [a for a in staff_doc["payload"]["accounts"] if a["role"] == "Teacher" and a["active"]]
    classes = catalog["classes"]
    subjects = catalog["subjects"]
    grants = document["payload"].get("grants", {})
    if not teachers or not classes:
        st.info("Publish active teacher accounts and add classes on the laptop first.")
        return
    st.caption("Teachers can enter only the classes and subjects assigned here. Administrators retain full access.")
    with st.expander("Assign class teachers from the published roster"):
        matches = []
        for cls in classes:
            found = [a for a in teachers if governance.norm(a["display_name"]) == governance.norm(cls.get("teacher"))]
            if cls.get("teacher") and len(found) == 1:
                matches.append((cls, found[0]))
        if matches:
            st.dataframe([{"Class": _label(c), "Teacher": a["display_name"]} for c, a in matches], hide_index=True)
            consent = st.checkbox("Allow each matched teacher to enter all subjects and skills for that class.")
            if st.button("Assign matched class teachers", disabled=not consent):
                updated = deepcopy(grants)
                for cls, teacher in matches:
                    identity = _identity(cls)
                    existing_for_teacher = updated.get(str(teacher["id"]), [])
                    updated[str(teacher["id"])] = [g for g in existing_for_teacher
                        if governance.class_key(g["class"]) != governance.class_key(identity)]
                    names = [s["name"] for s in subjects if s["level"] == cls["level"]]
                    updated.setdefault(str(teacher["id"]), []).append({"class": identity, "subjects": names, "ratings": True})
                _save(document, user, grants=updated)
        else:
            st.info("No unique teacher names match the published class-teacher names. Assign access below.")
    selected = st.selectbox("Class and arm to manage", range(len(classes)), format_func=lambda i: _label(classes[i]))
    cls = classes[selected]
    identity = _identity(cls)
    existing = {str(a["id"]): next((g for g in grants.get(str(a["id"]), [])
                if governance.class_key(g["class"]) == governance.class_key(identity)), {}) for a in teachers}
    ids = [a["id"] for a in teachers]
    names = {a["id"]: f'{a["display_name"]} · {a["username"]}' for a in teachers}
    assigned = st.multiselect("Teachers with access", ids, default=[i for i in ids if existing[str(i)]],
                              format_func=names.get, key=f"assigned_{selected}")
    st.caption("Saving replaces all teacher assignments for this class and arm.")
    options = sorted((s["name"] for s in subjects if s["level"] == cls["level"]), key=str.casefold)
    choices = {}
    with st.form(f"access_{selected}"):
        for staff_id in assigned:
            prior = existing[str(staff_id)]
            st.markdown(f"**{names[staff_id]}**")
            chosen = st.multiselect("Subjects", options, default=[s for s in options if s in prior.get("subjects", [])],
                                    key=f"subjects_{selected}_{staff_id}")
            ratings = st.checkbox("Affective and psychomotor ratings", value=prior.get("ratings", False),
                                  key=f"ratings_{selected}_{staff_id}")
            choices[staff_id] = (chosen, ratings)
        save = st.form_submit_button("Save class access", type="primary")
    if save:
        updated = deepcopy(grants)
        _remove_class(updated, identity)
        for staff_id, (chosen, ratings) in choices.items():
            updated.setdefault(str(staff_id), []).append({"class": identity, "subjects": chosen, "ratings": ratings})
        _save(document, user, grants=updated)


def school_administration(user):
    st.title("School Administration")
    if not store.mode():
        st.info("Connect the dedicated school project in Cloud Sync to set up online school controls.")
        return
    try:
        document = governance.check_binding()
        if not governance.pin() or not document:
            if store.mode() == "online":
                st.warning("Complete school setup on the laptop, then add the school ID to Streamlit Secrets.")
                return
            name = db.setting("school_name", "Nobles International School")
            st.write(f"School on this laptop · {name}")
            consent = st.checkbox("I confirm this project belongs to this school.")
            if st.button("Create or connect school identity", disabled=not consent, type="primary"):
                school_id = governance.create_or_attach(name)
                st.success("School identity saved on the laptop.")
                st.code(school_id, language=None)
                st.caption("Copy this ID into [nobles_sync] school_id in Streamlit Secrets. Then run the production SQL upgrade.")
            return
        st.caption(f"School · {document['payload']['school_name']}")
        st.caption(f"School reference · {governance.pin()}")
        try:
            governance._require_protocol(store.project_url())
            st.success("Database safeguards are enabled.")
        except ValueError as err:
            st.warning(str(err))
            with st.expander("What does this mean?", expanded=True):
                st.write("A one-time update in Supabase enables the school's period access safeguards. "
                         "It preserves existing student records.")
                project = store.project_url().removeprefix("https://").split(".")[0]
                st.link_button("Open school database setup", f"https://supabase.com/dashboard/project/{project}/sql")
                setup_file = Path(__file__).with_name("supabase_period_publication.sql")
                st.download_button("Download period-access setup file", setup_file.read_text(encoding="utf-8"),
                                   file_name=setup_file.name, mime="text/plain")
                st.caption("In the SQL Editor, open the downloaded file, copy its contents into a new query, and run it.")
            return
        data = document["payload"]
        with st.expander("Academic entry maintenance"):
            if data.get("maintenance"):
                st.warning("Teacher entry and imports are paused.")
                if st.button("Resume academic entry"):
                    _save(document, user, maintenance=False)
            else:
                st.caption("Pause entry before clearing test scores or performing maintenance.")
                confirm = st.checkbox("I understand teachers will temporarily be unable to save or submit.")
                if st.button("Pause academic entry", disabled=not confirm):
                    _save(document, user, maintenance=True)
        with st.expander("Licence and teacher limits"):
            lic = data.get("license", {})
            statuses = ["pilot", "trial", "active", "suspended"]
            with st.form("school_license"):
                plan = st.text_input("Plan name", value=lic.get("plan", "Pilot"))
                status = st.selectbox("Licence status", statuses, index=statuses.index(lic.get("status", "pilot")))
                try:
                    expiry = date.fromisoformat(lic.get("valid_until") or "")
                except ValueError:
                    expiry = date.today() + timedelta(days=30)
                end = st.date_input("Expiry for trial or active licences", value=expiry)
                limit = st.number_input("Maximum active teachers (0 means unlimited)", min_value=0, max_value=10000,
                                        value=int(lic.get("teacher_limit") or 0), step=1)
                reference = st.text_input("Licence reference", value=lic.get("reference", ""))
                save = st.form_submit_button("Save licence")
            if save:
                _save(document, user, license={"plan": plan.strip(), "status": status,
                      "valid_until": end.isoformat() if status in {"active", "trial"} else "",
                      "teacher_limit": int(limit), "reference": reference.strip()})
            st.caption("This is a manual licence record. Billing and subscription payments are not connected.")
        _access_controls(document, user)
    except (ValueError, KeyError, TypeError) as err:
        st.error(f"School administration could not be loaded. {err}")


def cleanup_page(user, sessions, terms, report_types):
    st.title("Clear Test Scores")
    if notice := st.session_state.pop("cleanup_notice", None):
        st.success(notice)
    if store.mode() == "online":
        st.info("Use the laptop administrator app to clear test scores.")
        return
    st.warning("This removes the selected scores from the laptop and matching cloud submissions. Students, classes and staff are kept. A backup is made first.")
    classes = [dict(r) for r in db.rows("SELECT id,level,class_name AS name,arm FROM classes ORDER BY level,class_name,arm")]
    selected = st.selectbox("Class and arm", [None] + [c["id"] for c in classes],
                            format_func=lambda i: "All classes" if i is None else _label(next(c for c in classes if c["id"] == i)))
    a, b, c = st.columns(3)
    recorded = {r[0] for r in db.rows("SELECT DISTINCT session FROM reports WHERE session<>''")}
    default_session = next((s for s in sessions if s in recorded), "2026/2027" if "2026/2027" in sessions else sessions[0])
    session = a.selectbox("Academic session", sessions, index=sessions.index(default_session))
    term = b.selectbox("Term", terms)
    report_type = c.selectbox("Report type", report_types)
    ratings = st.checkbox("Also clear affective and psychomotor ratings for this selection")
    scope = (selected, session, term, report_type, ratings)
    if st.button("Preview selected records"):
        try:
            plan = score_cleanup.prepare(*scope)
            st.session_state["cleanup_plan"] = {"scope": scope, "digest": plan["digest"]}
        except (ValueError, sqlite3.Error) as err:
            st.session_state.pop("cleanup_plan", None)
            st.error(str(err))
    saved = st.session_state.get("cleanup_plan")
    if not saved or tuple(saved["scope"]) != scope:
        return
    try:
        plan = score_cleanup.prepare(*scope)
    except (ValueError, sqlite3.Error) as err:
        st.warning(str(err))
        return
    if plan["digest"] != saved["digest"]:
        st.warning("The records have changed. Preview again before clearing.")
        return
    st.write(f"Laptop subject scores · {len(plan['local']['scores'])}")
    if ratings:
        st.write(f"Laptop ratings · {len(plan['local']['ratings'])}")
    st.write(f"Matching cloud documents · {len(plan['cloud'])}")
    if not store.mode():
        st.info("Cloud Sync is disconnected. This clears only local records.")
    with st.form("confirm_score_cleanup"):
        confirm = st.text_input("Type CLEAR to confirm this selection")
        acknowledge = st.checkbox("I have reviewed the session, term, report type and class.")
        submit = st.form_submit_button("Back up and clear selected records", type="primary")
    if submit:
        if confirm != "CLEAR" or not acknowledge:
            st.error("Type CLEAR and confirm the selection.")
            return
        try:
            snapshot, _ = score_cleanup.clear(plan, user["id"])
        except (ValueError, OSError, sqlite3.Error) as err:
            st.error(f"Cleanup could not finish. Review the backup and cloud status before retrying. {err}")
        else:
            st.session_state.pop("cleanup_plan", None)
            st.session_state["cleanup_notice"] = f"Selected records cleared. Backup · {snapshot.name}"
            st.rerun()


def backup_controls(user):
    if store.mode() == "online":
        st.info("Database backups and restoration are available in the laptop administrator app.")
        return
    st.write("Daily database backups are created while the administrator app is open. Keep an additional copy on a separate drive.")
    with st.form("backup_destination"):
        folder = st.text_input("External backup folder", value=db.setting("backup_mirror_dir"),
                               placeholder=r"E:\NoblesBackups")
        consent = st.checkbox("Allow database backup copies to this folder")
        save = st.form_submit_button("Save backup folder")
    if save:
        if folder.strip() and (not consent or not Path(folder.strip()).is_absolute()):
            st.error("Enter an absolute folder path and confirm copying.")
        else:
            db.set_setting("backup_mirror_dir", folder.strip())
            st.success("Backup folder setting saved.")
            st.rerun()
    if st.button("Create verified backup now"):
        try:
            path = backup_service.snapshot("manual")
            destination = db.setting("backup_mirror_dir")
            if destination:
                backup_service.mirror(path, destination)
            st.session_state["backup_download_path"] = str(path)
            st.success(f"Verified backup created · {path.name}")
        except (ValueError, OSError, sqlite3.Error) as err:
            st.error(f"Backup could not finish. {err}")
    path = Path(st.session_state.get("backup_download_path", ""))
    if path.is_file() and path.parent == backup_service.BACKUP_DIR:
        st.download_button("Download verified backup", path.read_bytes(), path.name, "application/octet-stream")
    st.divider()
    st.warning("Restoring replaces the laptop database. A backup of the current database is made first.")
    restored = st.file_uploader("Select a Nobles SQLite backup", type=["sqlite3", "db"], key="db_restore")
    confirmation = st.text_input("Type RESTORE to confirm replacement")
    if st.button("Validate and restore backup", disabled=not restored or confirmation != "RESTORE"):
        try:
            backup_service.restore(restored.getvalue(), user["id"])
        except (ValueError, OSError, sqlite3.Error) as err:
            st.error(f"Restore failed. {err}")
        else:
            auth.clear_session()
            st.rerun()
