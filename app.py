from __future__ import annotations

import base64
import html
import io
import json
import logging
import os
import re
import sqlite3
from contextlib import nullcontext
from datetime import date
from decimal import Decimal
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

import auth
import database as db
import score_transfer
import cloud_bridge
import cloud_store
import governance
import local_vault
import backup_service
import production_ui
import sync_worker
import published_catalog as publications
import subject_requests
import school_queries
import school_branding
import session_transition_ui
import new_school_ui
from assessment_rules import AFFECTIVE_TRAITS, PSYCHOMOTOR_TRAITS, DOMAIN_TRAITS
from principal_comments import automatic_principal_comment
from report_readiness import class_report_readiness
from reporting import render_report, render_report_batch


APP_TITLE = school_branding.app_title()
DEVELOPER = "ENGR Maurizo"
DEFAULT_SESSION = "2026/2027"
TERMS = ["First Term", "Second Term", "Third Term"]
REPORT_TYPES = ["Term Report", "Mid-term Report"]

st.set_page_config(page_title=f"{APP_TITLE} by {DEVELOPER}", page_icon="🎓", layout="wide", initial_sidebar_state="expanded")


@st.cache_resource
def initialize_database(schema_version):
    db.init_db()
    return True


try:
    sync_config = {} if os.getenv("NOBLES_IGNORE_HOST_SECRETS") == "1" else dict(st.secrets.get("nobles_sync", {}))
except Exception:
    sync_config = {}
publications.reset()
if os.getenv("NOBLES_SYNC_MODE"):
    sync_config = {"mode": os.getenv("NOBLES_SYNC_MODE"), "url": os.getenv("NOBLES_SYNC_URL", ""),
                   "secret_key": os.getenv("NOBLES_SYNC_SECRET_KEY", ""), "school_id": os.getenv("NOBLES_SCHOOL_ID", "")}
try:
    cloud_store.configure(sync_config)
    initialize_database(3)
    startup_cloud_warning = ""
    if not cloud_store.mode():
        try:
            laptop_config = local_vault.read_connection()
            if laptop_config:
                cloud_store.configure(laptop_config)
        except ValueError as err:
            startup_cloud_warning = str(err)
    school_profile = None
    if cloud_store.mode():
        try:
            school_profile = governance.check_binding()
        except cloud_store.CloudError as err:
            if cloud_store.mode() == "online":
                raise
            startup_cloud_warning = str(err)
    if cloud_store.mode() == "online":
        if school_profile and cloud_store.school_pin() and db.setting("school_name") != school_profile["payload"]["school_name"]:
            db.set_setting("school_name", school_profile["payload"]["school_name"])
        cloud_bridge.prepare_online()
    elif cloud_store.mode() == "local":
        sync_worker.start(cloud_store.configuration())
except (sqlite3.Error, OSError, ValueError) as err:
    logging.exception("The Nobles Academic database could not be opened during startup.")
    st.title(APP_TITLE)
    st.error(f"The school database or cloud connection could not be opened. {err}")
    st.stop()

st.markdown(
    """
    <style>
    .stApp {
        background: #f7f8fb;
        color: #26364a;
        color-scheme: light !important;
        --text-color: #26364a !important;
        --background-color: #f7f8fb !important;
        --secondary-background-color: #ffffff !important;
        --primary-color: #c92f7a !important;
    }
    [data-testid="stMain"] [data-testid="stMetricLabel"],
    [data-testid="stMain"] [data-testid="stMetricValue"],
    [data-testid="stMain"] [data-testid="stWidgetLabel"] p {
        color: #26364a !important;
    }
    [data-testid="stSidebar"] { background: linear-gradient(180deg,#17232d,#22323d); }
    [data-testid="stSidebar"] * { color:#f7eaf1; }
    [data-testid="stSidebar"] [data-testid="stWidgetLabel"] p { color:#f7eaf1; }
    h1,h2,h3 { color:#213957; }
    .hero { border-radius:16px; padding:20px 24px; color:white; background:linear-gradient(110deg,#a6276c,#d6408c); margin-bottom:16px; }
    .hero h1 { color:white; margin:0; } .hero p { margin:5px 0 0; opacity:.92; }
    .mini-card { border:1px solid #e4e8ef; border-radius:14px; background:white; padding:14px 16px; min-height:88px; }
    .muted { color:#718096; }
    div[data-testid="stMetric"] { background:white; border:1px solid #e6e8ee; padding:12px 16px; border-radius:14px; }
    .stButton button[kind="primary"] { background:#c92f7a; border-color:#c92f7a; }
    .st-key-staff_signin :is(h1,h2,h3,h4),
    .st-key-staff_signin [data-testid="stWidgetLabel"] p,
    .st-key-staff_signin [data-testid="stMarkdownContainer"] p {
        color:#20344d !important;
        opacity:1 !important;
    }
    .st-key-staff_signin [data-testid="stCaptionContainer"] { color:#40536b !important; }
    .st-key-staff_signin input {
        background:#ffffff !important;
        color:#20344d !important;
        border-color:#718096 !important;
        -webkit-text-fill-color:#20344d !important;
    }
    .st-key-staff_signin_roles button {
        background:#ffffff !important;
        border:2px solid #52657b !important;
        color:#20344d !important;
        font-weight:700 !important;
        min-height:46px;
    }
    .st-key-staff_signin_roles button:is([kind="primary"],[data-testid="stBaseButton-primary"]),
    .st-key-staff_signin [data-testid="stFormSubmitButton"] button {
        background:#a51f62 !important;
        border-color:#a51f62 !important;
        color:#ffffff !important;
    }
    .st-key-staff_signin .st-key-staff_signin_roles button:is([kind="primary"],[data-testid="stBaseButton-primary"]) *,
    .st-key-staff_signin [data-testid="stFormSubmitButton"] button * {
        color:#ffffff !important;
        -webkit-text-fill-color:#ffffff !important;
    }
    .st-key-staff_signin .st-key-staff_signin_roles button * {
        font-weight:700 !important;
        font-size:1.05rem !important;
    }
    .st-key-staff_signin button:focus-visible { outline:3px solid #2864b4 !important; outline-offset:2px; }
    </style>
    """,
    unsafe_allow_html=True,
)


st.session_state["_suite_welcome_in_app"] = False
if not st.session_state.get("nobles_staff_user") and (db.staff_count() or cloud_store.mode() == "online"):
    st.session_state["_suite_welcome_in_app"] = True
    with st.container(key="suite_welcome"):
        st.title(APP_TITLE)
        with st.container(border=True):
            st.markdown("**School reporting made simpler**")
            st.write("Manage classes and student records, collect teacher scores, and prepare printable "
                     "reports with senior CGPA tracking.")
            st.caption("Built by ENGR Maurizo · Contact ENGR Maurizo to arrange a school demonstration.")

current_user = auth.require_login()
teacher_access = None
if current_user["role"] != "Administrator":
    try:
        if cloud_store.mode() == "local":
            # Teachers signed in against the school directory use the same restricted
            # period data as the online app. Keep the laptop database untouched.
            config = cloud_store.configuration()
            config.update(mode="online", school_id=db.setting("_school_id"))
            cloud_store.configure(config)
        if cloud_store.mode() != "online":
            raise ValueError("Connect the school account in Cloud Sync before enabling teacher access.")
        teacher_access = governance.require_bound()
    except ValueError as err:
        auth.sidebar_controls(current_user)
        st.warning(str(err))
        st.stop()


def as_dict(row):
    return dict(row) if row is not None else {}


def active_classes(level=None):
    if cloud_store.mode() == "online":
        return [c for c in publications.classes() if level is None or c["level"] == level]
    sql = "SELECT * FROM classes WHERE active=1"
    params = ()
    if level:
        sql += " AND level=?"
        params = (level,)
    return [dict(row) for row in db.rows(sql + " ORDER BY level,class_name,arm", params)]


def class_label(item):
    arm = f" {item['arm']}" if item.get("arm") else ""
    return f"{item['class_name']}{arm} · {item['level']}"


def select_class(label="Class and arm", level=None, key="class_select", include_inactive=False):
    if include_inactive:
        sql = "SELECT * FROM classes"
        params = ()
        if level:
            sql += " WHERE level=?"
            params = (level,)
        choices = [dict(row) for row in db.rows(sql + " ORDER BY level,class_name,arm", params)]
    else:
        choices = active_classes(level)
    if current_user["role"] != "Administrator" and key == "scores_class" and choices:
        assigned = {c["id"] for c in choices if governance.can_class(
            teacher_access, current_user["id"],
            {"level": c["level"], "name": c["class_name"], "arm": c["arm"]})}
        ids = [c["id"] for c in choices]
        labels = {c["id"]: class_label(c) + ("" if c["id"] in assigned else " · Not assigned")
                  for c in choices}
        st.caption("All published arms are listed. You can enter scores only for arms assigned to your account.")
        selected = st.selectbox(label, ids, index=next((i for i, cid in enumerate(ids) if cid in assigned), 0),
                                format_func=labels.get, key=key)
        if selected not in assigned:
            st.info("This arm is not assigned to your account. Ask the administrator to grant access in School Administration.")
            return None
        return selected
    if current_user["role"] != "Administrator":
        choices = [c for c in choices if governance.can_class(
            teacher_access, current_user["id"], {"level": c["level"], "name": c["class_name"], "arm": c["arm"]},
            ratings=key == "skills_class")]
    if not choices:
        st.info("No classes are assigned to this account. Ask the administrator to assign your class and subjects."
                if current_user["role"] != "Administrator" else "Create a class and arm first in **Classes & Students**.")
        return None
    ids = [item["id"] for item in choices]
    return st.selectbox(label, ids, format_func=lambda value: class_label(next(x for x in choices if x["id"] == value)), key=key)


def students_for_class(class_id, active_only=False):
    if cloud_store.mode() == "online":
        return publications.students(class_id)
    sql = "SELECT * FROM students WHERE class_id=?"
    if active_only:
        sql += " AND active=1"
    sql += " ORDER BY name COLLATE NOCASE, admission_no COLLATE NOCASE"
    return [dict(row) for row in db.rows(sql, (class_id,))]


def students_for_report_class(class_id, session, term, report_type):
    return [dict(row) for row in db.rows(
        "SELECT DISTINCT st.* FROM students st LEFT JOIN reports r ON r.student_id=st.id "
        "AND r.class_id_snapshot=? AND r.session=? AND r.term=? AND r.report_type=? "
        "WHERE r.id IS NOT NULL OR (st.class_id=? AND st.active=1 AND NOT EXISTS ("
        "SELECT 1 FROM reports other WHERE other.student_id=st.id AND other.session=? "
        "AND other.term=? AND other.report_type=? AND COALESCE(other.class_id_snapshot,st.class_id)<>?)) "
        "ORDER BY st.name COLLATE NOCASE,st.admission_no COLLATE NOCASE",
        (class_id, session, term, report_type, class_id, session, term, report_type, class_id),
    )]


def students_for_score_entry(class_id, session, term, report_type):
    if cloud_store.mode() == "online":
        return publications.students(class_id)
    return [dict(row) for row in db.rows(
        "SELECT st.* FROM students st WHERE st.class_id=? AND st.active=1 AND NOT EXISTS ("
        "SELECT 1 FROM reports r WHERE r.student_id=st.id AND r.session=? AND r.term=? "
        "AND r.report_type=? AND COALESCE(r.class_id_snapshot,st.class_id)<>?) "
        "ORDER BY st.name COLLATE NOCASE,st.admission_no COLLATE NOCASE",
        (class_id, session, term, report_type, class_id),
    )]


def subjects_for_level(level, active_only=True):
    if cloud_store.mode() == "online":
        return publications.subjects(level)
    sql = "SELECT * FROM subjects WHERE level=?"
    if active_only:
        sql += " AND active=1"
    sql += " ORDER BY name COLLATE NOCASE"
    return [dict(row) for row in db.rows(sql, (level,))]


def academic_session_options():
    existing = [row[0] for row in db.rows("SELECT DISTINCT session FROM reports WHERE session<>'' ORDER BY session DESC")]
    presets = [f"{year}/{year + 1}" for year in range(2026, 2036)]
    return sorted(
        set(existing + presets + [DEFAULT_SESSION]),
        key=lambda value: (int(value[:4]) if re.match(r"^\d{4}/\d{4}$", value) else 0, value),
        reverse=True,
    )


def report_period_setting_key(session, term, field):
    period = re.sub(r"[^A-Za-z0-9]+", "_", f"{session}_{term}").strip("_").lower()
    return f"report_period_{period}_{field}"


def render_context(prefix):
    sessions = academic_session_options()
    custom_option = "Enter another session…"
    first_col, second_col, third_col = st.columns([1.1, 1, 1.2])
    with first_col:
        selected = st.selectbox(
            "Academic session", sessions + [custom_option], index=sessions.index(DEFAULT_SESSION),
            key=f"{prefix}_session",
        )
        if selected == custom_option:
            session = st.text_input(
                "Enter session as YYYY/YYYY", placeholder="e.g. 2036/2037",
                key=f"{prefix}_custom_session",
            ).strip()
            match = re.fullmatch(r"(\d{4})/(\d{4})", session)
            if not session:
                st.caption("Type the academic session to continue.")
                session = None
            elif not match or int(match.group(2)) != int(match.group(1)) + 1:
                st.warning("Use two consecutive years, such as 2035/2036.")
                session = None
        else:
            session = selected
    with second_col:
        term = st.selectbox("Term", TERMS, key=f"{prefix}_term")
    with third_col:
        report_type = st.selectbox("Report type", REPORT_TYPES, key=f"{prefix}_type")
    return session, term, report_type


@st.fragment(run_every="15s")
def publication_watch(key, revision, access_revision):
    """Refresh the whole page when a publication or permission changes."""
    try:
        changed = cloud_store.get_revision(key) != revision
        if current_user["role"] != "Administrator":
            changed = changed or cloud_store.get_revision("governance") != access_revision
    except ValueError:
        changed = True
    if changed:
        publications.clear_cache()
        clear_online_entries()
        st.rerun(scope="app")


def clear_online_entries():
    for name in list(st.session_state):
        if name.startswith(("online_entry_", "epoch_online_entry_", "grid_online_entry_")):
            st.session_state.pop(name, None)
    st.session_state.pop("active_publication_marker", None)


def load_online_period(session, term, report_type):
    if cloud_store.mode() != "online":
        return True
    try:
        document = publications.activate(session, term, report_type)
        if not document:
            clear_online_entries()
            st.info("The administrator has not published data for this period. Choose another period or contact the administrator.")
            return False
        access_revision = teacher_access["revision"] if teacher_access else None
        marker = (document["key"], document["revision"], access_revision)
        if st.session_state.get("active_publication_marker") != marker:
            clear_online_entries()
            st.session_state["active_publication_marker"] = marker
        publication_watch(document["key"], document["revision"], access_revision)
        return True
    except ValueError as err:
        clear_online_entries()
        st.warning(f"This period could not be loaded. {err}")
        return False


def class_by_id(class_id):
    if cloud_store.mode() == "online":
        return next((c for c in publications.classes() if c["id"] == class_id), {})
    return as_dict(db.one("SELECT * FROM classes WHERE id=?", (class_id,)))


def grade_rows():
    return [dict(row) for row in db.rows("SELECT * FROM grades ORDER BY minimum DESC")]


def grade_for(value, grades=None):
    if value is None or pd.isna(value):
        return {"letter": "", "remark": "", "points": None}
    grades = grades if grades is not None else grade_rows()
    for item in grades:
        if float(item["minimum"]) <= float(value) <= float(item["maximum"]):
            return item
    return {"letter": "", "remark": "", "points": None}


def number_text(value):
    if value is None or pd.isna(value):
        return ""
    number = float(value)
    return str(int(number)) if number.is_integer() else f"{number:.1f}"


def as_float(value):
    if value is None or pd.isna(value) or str(value).strip() == "":
        return None
    return float(value)


def report_score(score, report_type):
    if score is None:
        return None
    if report_type == "Mid-term Report":
        parts = [score.get("first_score"), score.get("second_score")]
    else:
        parts = [score.get("first_score"), score.get("exam_score")]
    if any(part is None for part in parts):
        return None
    return float(sum(Decimal(str(part)) for part in parts))


def calculate_result_status(values, any_score_entered, incomplete_assessments, grades):
    if not any_score_entered:
        return "Pending", "No assessment marks have been entered yet."
    if incomplete_assessments:
        return "Incomplete", "A recorded subject is missing an assessment mark. Check the student's saved scores."
    average = sum(values) / len(values) if values else None
    if average is None:
        return "Pending", "No complete subject totals are available yet."
    band = grade_for(average, grades)
    if not band.get("letter"):
        return "Review", "The student average does not fall inside a configured grade band. Check Grade Keys in Settings."
    if (
        str(band.get("remark", "")).strip().casefold() in {"fail", "failed"}
        or str(band.get("letter", "")).strip().casefold() in {"f", "fail"}
        or (band.get("points") is not None and float(band["points"]) <= 0)
    ):
        return "Fail", f"The adjusted student average is {number_text(average)}%, within the configured failing grade band."
    return "Pass", f"The adjusted student average is {number_text(average)}%, within a passing grade band."


def senior_class_number(class_name):
    match = re.match(r"^\s*SSS?\s*([1-3])(?:\D|$)", str(class_name or ""), re.IGNORECASE)
    return int(match.group(1)) if match else None


def add_admission_no(class_id, conn=None):
    if conn is None:
        with db.connect() as connection:
            return add_admission_no(class_id, connection)
    school = conn.execute("SELECT value FROM settings WHERE key='school_name'").fetchone()
    prefix = school_branding.admission_prefix(school[0] if school else "")
    used = {row[0].casefold() for row in conn.execute("SELECT admission_no FROM students WHERE class_id=?", (class_id,))}
    number = len(used) + 1
    while (candidate := f"{prefix}-{int(class_id):02d}-{number:04d}").casefold() in used:
        number += 1
    return candidate


def image_uri(setting_key):
    encoded = db.setting(setting_key)
    mime = db.setting(setting_key + "_mime", "image/png")
    if not encoded and setting_key == "logo_image":
        logo_path = Path(__file__).parent / "assets" / "nobles_school_logo.png"
        if logo_path.exists():
            encoded = base64.b64encode(logo_path.read_bytes()).decode("ascii")
            mime = "image/png"
    if not encoded:
        return None
    return f"data:{mime};base64,{encoded}"


def get_school_settings():
    keys = list(db.DEFAULT_SETTINGS) + ["logo_image", "logo_image_mime", "principal_signature", "principal_signature_mime"]
    settings = {key: db.setting(key, db.DEFAULT_SETTINGS.get(key, "")) for key in keys}
    settings["principal_title"] = "Principal"
    return settings


def dashboard():
    school = db.setting("school_name", APP_TITLE)
    st.markdown(f'<div class="hero"><h1>🎓 {html.escape(APP_TITLE)}</h1><p>{html.escape(school)} · Academic records, scoring and term reports</p></div>', unsafe_allow_html=True)
    counts = [
        ("Active students", db.one("SELECT COUNT(*) FROM students WHERE active=1")[0]),
        ("Classes and arms", db.one("SELECT COUNT(*) FROM classes WHERE active=1")[0]),
        ("Junior subjects", db.one("SELECT COUNT(*) FROM subjects WHERE level='Junior' AND active=1")[0]),
        ("Senior subjects", db.one("SELECT COUNT(*) FROM subjects WHERE level='Senior' AND active=1")[0]),
    ]
    cols = st.columns(4)
    for col, (label, value) in zip(cols, counts):
        col.metric(label, value)
    st.subheader("Start here")
    guide = st.columns(3)
    guide[0].markdown("**1 · Set up classes**\n\nCreate each class and arm, then add its class teacher and student roster.")
    guide[1].markdown("**2 · Add subjects and marks**\n\nJunior and senior subjects are preloaded. Adjust either list, then record marks by class and subject.")
    guide[2].markdown("**3 · Review and print**\n\nEdit an individual report, print one student, or save a whole-class set as a multi-page A4 PDF.")
    st.subheader("Recent academic records")
    recent = db.rows(
        "SELECT st.name,cl.class_name,cl.arm,r.session,r.term,r.report_type "
        "FROM reports r JOIN students st ON st.id=r.student_id JOIN classes cl ON cl.id=st.class_id "
        "ORDER BY r.id DESC LIMIT 8"
    )
    if recent:
        frame = pd.DataFrame([dict(row) for row in recent]).rename(columns={
            "name": "Student", "class_name": "Class", "arm": "Arm", "session": "Session", "term": "Term", "report_type": "Report"
        })
        st.dataframe(frame, hide_index=True, use_container_width=True)
    else:
        st.caption("No scores have been entered yet. Create a class, add students and subjects, then begin score entry.")


def online_dashboard():
    st.title(APP_TITLE)
    st.caption("Administrator dashboard · Published academic period")
    session, term, report_type = render_context("online_dashboard")
    if not session or not load_online_period(session, term, report_type):
        return
    classes = publications.classes()
    counts = [
        ("Published students", sum(len(publications.students(c["id"])) for c in classes)),
        ("Classes and arms", len(classes)),
        ("Junior subjects", len(publications.subjects("Junior"))),
        ("Senior subjects", len(publications.subjects("Senior"))),
    ]
    for column, (label, value) in zip(st.columns(4), counts):
        column.metric(label, value)
    st.info("Open Classes & Students to view the published roster. Manage the official roster on the laptop and publish changes from Cloud Sync.")


def online_roster_page():
    st.title("Classes & Students")
    st.caption("Published school roster · Changes are managed on the administrator laptop.")
    session, term, report_type = render_context("online_roster")
    if not session or not load_online_period(session, term, report_type):
        return
    class_id = select_class(key="online_roster_class")
    if class_id is None:
        return
    cls = class_by_id(class_id)
    students = students_for_class(class_id, active_only=True)
    st.write(f"**Class teacher:** {cls['class_teacher'] or 'Not assigned'}")
    st.caption(f"{len(students)} active student(s)")
    if students:
        frame = pd.DataFrame([{"Student": s["name"], "Admission number": s["admission_no"], "Sex": s["sex"]} for s in students])
        st.dataframe(frame, hide_index=True, use_container_width=True)


def school_queries_page(user):
    if user.get("role") != "Administrator":
        st.error("School queries are available to administrators only.")
        return
    st.title("School Queries")
    if cloud_store.mode() == "online":
        st.caption("Administrator only · Published school roster")
        session, term, report_type = render_context("school_queries")
        if not session or not load_online_period(session, term, report_type):
            return
        classes = publications.classes()
        classes, roster = school_queries.make_roster(classes, publications.students)
    else:
        st.caption("Administrator only · Current active laptop roster")
        classes, roster = school_queries.local_roster()
    school_queries.render(user, classes, roster)


def online_subjects_page():
    st.title("Subjects")
    st.caption("Published subject lists · Edit the official lists on the administrator laptop.")
    session, term, report_type = render_context("online_subjects")
    if not session or not load_online_period(session, term, report_type):
        return
    level = st.radio("Education level", ["Junior", "Senior"], horizontal=True, key="online_subject_level")
    subjects = subjects_for_level(level)
    st.caption(f"{len(subjects)} active subject(s)")
    if subjects:
        st.dataframe(pd.DataFrame([{"Subject": s["name"], "Credit": s["credit"]} for s in subjects]),
                     hide_index=True, use_container_width=True)


def classes_students_page():
    st.title("Classes & Students")
    tabs = st.tabs(["Classes and arms", "Student roster", "Import / Export"])
    with tabs[0]:
        st.subheader("Add a class and arm")
        with st.form("add_class_form", clear_on_submit=True):
            a, b, c = st.columns(3)
            level = a.selectbox("Education level", ["Junior", "Senior"])
            class_name = b.text_input("Class name", placeholder="JSS 1 or SSS 1")
            arm = c.text_input("Class arm", placeholder="STAR, OPAL, A, B…")
            teacher = st.text_input("Class teacher")
            add = st.form_submit_button("Add class", type="primary")
        if add:
            if not class_name.strip():
                st.error("Enter a class name.")
            else:
                try:
                    db.run("INSERT INTO classes(level,class_name,arm,class_teacher) VALUES (?,?,?,?)",
                           (level, class_name.strip(), arm.strip(), teacher.strip()))
                    st.success(f"Added {class_name.strip()} {arm.strip()}.")
                    st.rerun()
                except sqlite3.IntegrityError:
                    st.error("That class and arm already exists at this level. Edit the existing row below instead.")
        classes = [dict(row) for row in db.rows("SELECT * FROM classes ORDER BY level,class_name,arm")]
        if classes:
            st.subheader("Edit existing class details")
            frame = pd.DataFrame(classes)[["id", "level", "class_name", "arm", "class_teacher", "active"]]
            edited = st.data_editor(
                frame, hide_index=True, use_container_width=True, key="classes_editor",
                column_config={"id": None, "level": st.column_config.SelectboxColumn("Level", options=["Junior", "Senior"]),
                               "active": st.column_config.CheckboxColumn("Active")},
                disabled=["id"],
            )
            if st.button("Save class changes", type="primary"):
                try:
                    for _, row in edited.iterrows():
                        if not str(row["class_name"]).strip():
                            raise ValueError("Every class must have a name.")
                        db.run("UPDATE classes SET level=?,class_name=?,arm=?,class_teacher=?,active=? WHERE id=?",
                               (str(row["level"]), str(row["class_name"]).strip(), str(row["arm"] or "").strip(),
                                str(row["class_teacher"] or "").strip(), int(bool(row["active"])), int(row["id"])))
                    st.success("Class details saved. Student records remain linked to their class.")
                    st.rerun()
                except (sqlite3.IntegrityError, ValueError) as err:
                    st.error(f"Could not save class changes: {err}")

    with tabs[1]:
        st.subheader("Add or correct a student")
        class_id = select_class(key="students_class")
        if class_id is not None:
            selected_class = next(item for item in active_classes() if item["id"] == class_id)
            with st.form("add_student_form", clear_on_submit=True):
                c1, c2, c3 = st.columns([1, 2, 1])
                admission = c1.text_input("Admission number", placeholder="Optional")
                name = c2.text_input("Full name")
                sex = c3.selectbox("Sex", ["", "Female", "Male"])
                add_student = st.form_submit_button("Add student", type="primary")
            if add_student:
                if not name.strip():
                    st.error("Enter the student's full name.")
                else:
                    admission_no = admission.strip() or add_admission_no(class_id)
                    try:
                        db.run("INSERT INTO students(class_id,admission_no,name,sex) VALUES (?,?,?,?)",
                               (class_id, admission_no, name.strip(), sex))
                        st.success(f"Added {name.strip()} to {class_label(selected_class)}.")
                        st.rerun()
                    except sqlite3.IntegrityError:
                        st.error("That admission number already exists in this class.")
            roster = students_for_class(class_id)
            st.caption(f"{len(roster)} student(s). Names are shown alphabetically. Use Active to archive a student without removing their history.")
            frame = pd.DataFrame(roster, columns=["id", "class_id", "admission_no", "name", "sex", "active"])
            if frame.empty:
                frame = pd.DataFrame(columns=["id", "class_id", "admission_no", "name", "sex", "active"])
            else:
                frame = frame[["id", "admission_no", "name", "sex", "active"]]
            edited = st.data_editor(
                frame, hide_index=True, use_container_width=True, num_rows="dynamic",
                key=f"roster_editor_{class_id}",
                column_config={"id": None, "admission_no": st.column_config.TextColumn("Admission No."),
                               "name": st.column_config.TextColumn("Full name", required=True),
                               "sex": st.column_config.SelectboxColumn("Sex", options=["", "Female", "Male"]),
                               "active": st.column_config.CheckboxColumn("Active", default=True)},
                disabled=["id"],
            )
            if st.button("Save roster changes", type="primary", key=f"save_roster_{class_id}"):
                try:
                    seen = set()
                    for _, row in edited.iterrows():
                        full_name = "" if pd.isna(row.get("name")) else str(row.get("name", "")).strip()
                        if not full_name:
                            continue
                        adm = "" if pd.isna(row.get("admission_no")) else str(row.get("admission_no", "")).strip()
                        sid = None if pd.isna(row.get("id")) else int(row["id"])
                        if not adm:
                            adm = add_admission_no(class_id)
                        duplicate_key = adm.casefold()
                        if duplicate_key in seen:
                            raise ValueError(f"Duplicate admission number: {adm}")
                        seen.add(duplicate_key)
                        gender = "" if pd.isna(row.get("sex")) else str(row.get("sex", ""))
                        is_active = int(bool(row.get("active", True)))
                        if sid is None:
                            db.run("INSERT INTO students(class_id,admission_no,name,sex,active) VALUES (?,?,?,?,?)",
                                   (class_id, adm, full_name, gender, is_active))
                        else:
                            db.run("UPDATE students SET admission_no=?,name=?,sex=?,active=? WHERE id=? AND class_id=?",
                                   (adm, full_name, gender, is_active, sid, class_id))
                    st.success("Roster saved. Student names stay alphabetically sorted, and earlier scores remain attached to each student.")
                    st.rerun()
                except (sqlite3.IntegrityError, ValueError) as err:
                    st.error(f"Could not save this roster: {err}")

            destinations = [item for item in active_classes() if item["id"] != class_id]
            with st.expander("Promote or move a student to another class/arm"):
                st.caption("This keeps the student's record ID and saved results. Earlier reports retain their recorded class details.")
                if not destinations:
                    st.info("Add another class or arm before moving a student.")
                elif roster:
                    with st.form(f"move_student_{class_id}"):
                        move_student_id = st.selectbox(
                            "Student to move", [item["id"] for item in roster],
                            format_func=lambda sid: next(f"{item['name']} · {item['admission_no']}" for item in roster if item["id"] == sid),
                        )
                        destination_id = st.selectbox(
                            "New class and arm", [item["id"] for item in destinations],
                            format_func=lambda cid: class_label(next(item for item in destinations if item["id"] == cid)),
                        )
                        move_student = st.form_submit_button("Move student", type="primary")
                    if move_student:
                        try:
                            db.run("UPDATE students SET class_id=? WHERE id=? AND class_id=?",
                                   (destination_id, move_student_id, class_id))
                            st.success("Student moved. Their previous term reports remain linked to the original class.")
                            st.rerun()
                        except sqlite3.IntegrityError:
                            st.error("That admission number already exists in the destination class. Correct the admission number first.")

    with tabs[2]:
        st.subheader("Import a roster from CSV")
        st.write("Required columns: **Full Name, Level, Class**. Optional columns: **Admission No, Sex, Arm, Class Teacher**. A class arm is created if needed.")
        template = pd.DataFrame([{"Admission No": "STUDENT-001", "Full Name": "Ada Example", "Sex": "Female", "Level": "Junior", "Class": "JSS 1", "Arm": "STAR", "Class Teacher": "Teacher Name"}])
        st.download_button("Download CSV template", template.to_csv(index=False).encode("utf-8-sig"), "nobles_roster_template.csv", "text/csv")
        uploaded = st.file_uploader("Choose student roster CSV", type=["csv"], key="roster_upload")
        if uploaded:
            try:
                import_frame = pd.read_csv(uploaded, dtype=str, keep_default_na=False)
                st.dataframe(import_frame.head(20), hide_index=True, use_container_width=True)
                if st.button("Import roster", type="primary"):
                    columns = {str(column).strip().casefold(): column for column in import_frame.columns}
                    def find_col(*names):
                        for wanted in names:
                            if wanted.casefold() in columns:
                                return columns[wanted.casefold()]
                        return None
                    name_col = find_col("full name", "name", "student name")
                    class_col = find_col("class", "class name")
                    level_col = find_col("level", "education level")
                    if not name_col or not class_col or not level_col:
                        st.error("The CSV needs Full Name, Class and Level columns.")
                    else:
                        arm_col, teacher_col = find_col("arm", "class arm"), find_col("class teacher", "teacher")
                        adm_col, sex_col = find_col("admission no", "admission number", "student id"), find_col("sex", "gender")
                        added = 0
                        with db.connect() as conn:
                            for _, row in import_frame.iterrows():
                                student_name = str(row[name_col]).strip()
                                class_name = str(row[class_col]).strip()
                                level_text = str(row[level_col]).strip().casefold()
                                level_value = "Senior" if level_text.startswith(("sen", "ss")) else "Junior"
                                arm_value = str(row[arm_col]).strip() if arm_col else ""
                                teacher_value = str(row[teacher_col]).strip() if teacher_col else ""
                                if not student_name or not class_name:
                                    continue
                                conn.execute("INSERT OR IGNORE INTO classes(level,class_name,arm,class_teacher) VALUES (?,?,?,?)",
                                             (level_value, class_name, arm_value, teacher_value))
                                class_row = conn.execute("SELECT id FROM classes WHERE level=? AND lower(class_name)=lower(?) AND lower(arm)=lower(?)",
                                                         (level_value, class_name, arm_value)).fetchone()
                                admission_value = str(row[adm_col]).strip() if adm_col else ""
                                if not admission_value:
                                    admission_value = add_admission_no(class_row[0], conn)
                                cur = conn.execute("INSERT OR IGNORE INTO students(class_id,admission_no,name,sex) VALUES (?,?,?,?)",
                                                   (class_row[0], admission_value, student_name, str(row[sex_col]).strip() if sex_col else ""))
                                added += cur.rowcount
                        st.success(f"Import complete: {added} new student(s) added. Existing admission numbers were left unchanged.")
                        st.rerun()
            except Exception as err:
                st.error(f"Could not read this CSV: {err}")
        st.divider()
        st.subheader("Export a class roster")
        export_class_id = select_class("Class and arm to export", key="roster_export_class")
        if export_class_id is not None:
            roster = db.rows(
                "SELECT st.admission_no,st.name,st.sex,cl.level,cl.class_name,cl.arm,cl.class_teacher "
                "FROM students st JOIN classes cl ON cl.id=st.class_id WHERE st.active=1 AND cl.active=1 AND cl.id=? "
                "ORDER BY st.name COLLATE NOCASE,st.admission_no", (export_class_id,),
            )
            if roster:
                roster_frame = pd.DataFrame([dict(r) for r in roster]).rename(columns={
                    "admission_no": "Admission No", "name": "Full Name", "sex": "Sex", "level": "Level",
                    "class_name": "Class", "arm": "Arm", "class_teacher": "Class Teacher",
                })
                st.download_button("Download class roster CSV", roster_frame.to_csv(index=False).encode("utf-8-sig"),
                                   "nobles_class_roster.csv", "text/csv", key="download_class_roster")
        if st.button("Prepare active school roster export"):
            roster = db.rows("SELECT st.admission_no,st.name,st.sex,cl.level,cl.class_name,cl.arm,cl.class_teacher FROM students st JOIN classes cl ON cl.id=st.class_id WHERE st.active=1 AND cl.active=1 ORDER BY cl.level,cl.class_name,cl.arm,st.name COLLATE NOCASE")
            if roster:
                roster_frame = pd.DataFrame([dict(r) for r in roster]).rename(columns={
                    "admission_no": "Admission No", "name": "Full Name", "sex": "Sex", "level": "Level",
                    "class_name": "Class", "arm": "Arm", "class_teacher": "Class Teacher",
                })
                st.download_button("Download roster CSV", roster_frame.to_csv(index=False).encode("utf-8-sig"), "nobles_school_roster.csv", "text/csv")
            else:
                st.info("There are no students to export yet.")


def subjects_page():
    st.title("Subjects")
    if cloud_store.mode() == "local":
        with st.expander("Teacher subject requests"):
            st.caption("Approve a missing subject here, then assign it to the teacher and republish the period in Cloud Sync.")
            try:
                requests = subject_requests.pending()
                if not requests:
                    st.info("There are no subject requests awaiting review.")
                for request in requests:
                    data = request["payload"]
                    cls = data["class"]
                    st.write(f"**{data['name']}** · {data['level']} · {cls['name']} {cls['arm']}")
                    approve, dismiss = st.columns(2)
                    if approve.button("Approve subject", key="approve_" + request["key"]):
                        subject_requests.review(request, True)
                        st.rerun()
                    if dismiss.button("Dismiss request", key="dismiss_" + request["key"]):
                        subject_requests.review(request, False)
                        st.rerun()
            except (ValueError, sqlite3.Error) as err:
                st.warning(f"Could not review subject requests. {err}")
    level = st.radio("Subject list", ["Junior", "Senior"], horizontal=True, key="subjects_level")
    subjects = subjects_for_level(level, active_only=False)
    active_count = sum(bool(item["active"]) for item in subjects)
    st.caption(f"{active_count}/25 active subjects. Subject name edits keep existing marks linked to the same subject record.")
    if level == "Senior" and not subjects:
        st.info("The Senior list is ready with 23 subjects. Junior and Senior lists are kept separate, and each level can have up to 25 active subjects.")
    frame = pd.DataFrame(subjects, columns=["id", "level", "name", "credit", "active"])
    if frame.empty:
        frame = pd.DataFrame(columns=["id", "name", "credit", "active"])
    else:
        frame = frame[["id", "name", "credit", "active"]]
    edited = st.data_editor(
        frame, hide_index=True, use_container_width=True, num_rows="dynamic", key=f"subjects_editor_{level}",
        column_config={"id": None, "name": st.column_config.TextColumn("Subject", required=True),
                       "credit": st.column_config.NumberColumn("Credit units", min_value=0.25, max_value=20.0, step=0.25, format="%.2f"),
                       "active": st.column_config.CheckboxColumn("Active", default=True)},
        disabled=["id"],
    )
    if st.button("Save subject changes", type="primary", key=f"save_subjects_{level}"):
        try:
            names = set()
            active_total = 0
            for _, row in edited.iterrows():
                name = "" if pd.isna(row.get("name")) else str(row.get("name", "")).strip()
                if not name:
                    continue
                is_active = bool(row.get("active", True))
                if is_active:
                    active_total += 1
                key = name.casefold()
                if key in names:
                    raise ValueError(f"Duplicate subject name: {name}")
                names.add(key)
            if active_total > 25:
                raise ValueError("A level can have up to 25 active subjects. Archive an unused subject to make room.")
            for _, row in edited.iterrows():
                name = "" if pd.isna(row.get("name")) else str(row.get("name", "")).strip()
                if not name:
                    continue
                sid = None if pd.isna(row.get("id")) else int(row["id"])
                credit = as_float(row.get("credit")) or 1.0
                is_active = int(bool(row.get("active", True)))
                if sid is None:
                    db.run("INSERT INTO subjects(level,name,credit,active) VALUES (?,?,?,?)", (level, name, credit, is_active))
                else:
                    db.run("UPDATE subjects SET name=?,credit=?,active=? WHERE id=? AND level=?", (name, credit, is_active, sid, level))
            st.success("Subject list saved.")
            st.rerun()
        except (sqlite3.IntegrityError, ValueError) as err:
            st.error(f"Could not save subjects: {err}")
    if level == "Junior":
        with st.expander("Junior subject list currently loaded"):
            st.write(", ".join(item["name"] for item in subjects if item["active"]))


def open_online_entry(scope, key, decode):
    state_key = f"online_entry_{current_user['id']}_" + scope + key
    if st.button("Reload saved entry", key="reload_" + state_key,
                 help="Reload the online draft. Any edits that failed to save will be discarded."):
        st.session_state.pop(state_key, None)
        st.session_state["epoch_" + state_key] = st.session_state.get("epoch_" + state_key, 0) + 1
        st.rerun()
    if state_key not in st.session_state:
        try:
            entry = cloud_bridge.load_entry_draft(scope, key)
            values = decode(entry["payload"])
            st.session_state[state_key] = {**entry, "initial_values": values, "saved_values": values,
                                           "scope": scope, "state_key": state_key, "grid_seen": False}
        except ValueError as err:
            st.error(f"Could not load the saved entry. {err}")
            return None
    state = st.session_state[state_key]
    if state["owner_id"] not in (None, current_user["id"]) and current_user["role"] != "Administrator":
        st.info("This draft belongs to another staff member. Ask the administrator for help.")
        return None
    epoch = st.session_state.get("epoch_" + state_key, 0)
    grid_key = f"grid_{state_key}_{epoch}"
    if state["grid_seen"] and grid_key not in st.session_state:
        # Restore any failed save when returning to this page in the same session.
        state["initial_values"] = state.get("pending_values", state["saved_values"])
    state["grid_seen"] = True
    state["grid_key"] = grid_key
    return state


def autosave_online_entry(state, values, build_payload):
    state.pop("invalid", None)
    if values == state["saved_values"]:
        state.pop("pending_values", None)
        state.pop("failed_values", None)
        state.pop("save_error", None)
    else:
        state["pending_values"] = values
        retry = False
        if values == state.get("failed_values"):
            st.error(f"This edit has not been saved. {state.get('save_error', '')}")
            retry = st.button("Retry saving this edit", key="retry_" + state["grid_key"])
        if values != state.get("failed_values") or retry:
            try:
                payload = build_payload()
                revision, base = cloud_bridge.save_entry_draft(payload, state["draft_revision"], state["base_revision"],
                                                               current_user["id"], current_user["role"] == "Administrator")
                state.update(draft_revision=revision, base_revision=base, saved_values=values,
                             owner_id=state["owner_id"] or current_user["id"], submitted=False, expired=False)
                for field in ("pending_values", "failed_values", "save_error"):
                    state.pop(field, None)
            except (ValueError, sqlite3.Error) as err:
                state["failed_values"] = values
                state["save_error"] = str(err)
                st.error(f"This edit has not been saved. {err}")
    if "pending_values" not in state:
        if state.get("expired"):
            st.warning("This unsubmitted draft expired after seven days. Enter the marks again.")
        elif state["submitted"]:
            st.caption("This entry has been sent or received. New edits save as a draft.")
        elif state["draft_revision"]:
            st.caption("Draft saved online. Finish the cell with Enter or Tab to save each change.")
        else:
            st.caption("Finish each cell with Enter or Tab to save it online automatically.")


def send_class_entries(class_id, session, term, report_type):
    scope = cloud_bridge.draft_scope(class_id, session, term, report_type)
    notice_key = "send_notice_" + scope
    if notice := st.session_state.pop(notice_key, None):
        st.info(notice)
    user_prefix = f"online_entry_{current_user['id']}_"
    pending = any(isinstance(value, dict) and value.get("scope") == scope and ("pending_values" in value or value.get("invalid"))
                  for key, value in st.session_state.items() if key.startswith(user_prefix))
    st.divider()
    st.caption("Send the saved scores and ratings for this class and period when you are ready for the laptop to receive them. Unsubmitted drafts expire after seven days without an edit.")
    if pending:
        st.warning("Some edits have not saved. Return to those entries and retry or reload them before sending.")
    label = "Send saved class entries to laptop" if current_user["role"] == "Administrator" else "Send my saved class entries to laptop"
    if st.button(label, type="primary", disabled=pending, key="send_" + scope):
        try:
            sent, errors = cloud_bridge.submit_class_drafts(class_id, session, term, report_type, current_user["id"],
                                                           current_user["role"] == "Administrator")
            message = f"{sent} entry or entries queued for the laptop." if sent else "No new saved entries to send."
            if errors:
                message += " Some entries need review. " + " ".join(dict.fromkeys(errors))
            st.session_state[notice_key] = message
            for key, value in list(st.session_state.items()):
                if key.startswith(user_prefix) and isinstance(value, dict) and value.get("scope") == scope:
                    st.session_state.pop(key, None)
                    st.session_state["epoch_" + key] = st.session_state.get("epoch_" + key, 0) + 1
            st.rerun()
        except ValueError as err:
            st.error(f"Could not send the saved entries. {err}")


def score_entry_page():
    st.title("Score Entry")
    try:
        if cloud_store.mode() == "online":
            governance.require_writable()
    except ValueError as err:
        st.warning(str(err))
        return
    session, term, report_type = render_context("score")
    if session is None or not load_online_period(session, term, report_type):
        return
    class_id = select_class(key="scores_class")
    if class_id is None:
        return
    cls = class_by_id(class_id)
    students = students_for_score_entry(class_id, session, term, report_type)
    subjects = subjects_for_level(cls["level"])
    if current_user["role"] != "Administrator":
        identity = {"level": cls["level"], "name": cls["class_name"], "arm": cls["arm"]}
        subjects = [s for s in subjects if governance.can_subject(teacher_access, current_user["id"], identity, s["name"])]
        with st.expander("Request a missing subject"):
            st.caption("The administrator reviews and assigns the subject before you can enter scores. Enter only the subject name.")
            with st.form("request_missing_subject", clear_on_submit=True):
                requested_name = st.text_input("Subject name", max_chars=80)
                requested = st.form_submit_button("Send request")
            if requested:
                try:
                    subject_requests.submit(requested_name, class_id, session, term, report_type, current_user)
                    st.success("Request sent to the administrator.")
                except ValueError as err:
                    st.error(str(err))
    if not students:
        st.warning("There are no students available for score entry in this class and report period. A student who already has a report under another class for this period is kept with that original class record.")
        return
    if not subjects:
        st.warning(f"Add {cls['level'].lower()} subjects before entering scores.")
        return
    subject_id = st.selectbox("Subject", [item["id"] for item in subjects],
                              format_func=lambda sid: next(item["name"] for item in subjects if item["id"] == sid),
                              key="scores_subject")
    subject = next(item for item in subjects if item["id"] == subject_id)
    online = cloud_store.mode() == "online"
    entry = None
    if online:
        scope = cloud_bridge.draft_scope(class_id, session, term, report_type)
        key = cloud_bridge.score_key(class_id, subject_id, session, term, report_type)
        entry = open_online_entry(scope, key, lambda payload: cloud_bridge.score_values(class_id, report_type, payload))
        if entry is None:
            return
    first_label, first_max, second_label, second_max = ("Test 1", 50, "Test 2", 50) if report_type == "Mid-term Report" else ("CAT", 30, "Exams", 70)
    st.caption(f"{class_label(cls)} · {subject['name']} · {session} · {term} · {report_type}")
    benchmark = 70 if cls["level"] == "Junior" else 60
    st.info(f"{first_label} is out of {first_max} and {second_label} is out of {second_max}. "
            f"The report applies the {benchmark}% benchmark to complete totals for this class and arm.")
    score_by_student = {}
    for row in ([] if online else db.rows(
        "SELECT r.student_id,sc.first_score,sc.second_score,sc.exam_score FROM reports r "
        "JOIN scores sc ON sc.report_id=r.id "
        "WHERE r.class_id_snapshot=? AND sc.subject_id=? AND r.session=? AND r.term=? AND r.report_type=?",
        (class_id, subject_id, session, term, report_type),
    )):
        score_by_student[int(row["student_id"])] = dict(row)
    if online:
        score_by_student = entry["initial_values"]
    adjusted_scores = {} if online else {r["student_id"]: r["total"] for r in db.rows(
        "SELECT r.student_id,a.total FROM reports r JOIN adjusted_scores a ON a.report_id=r.id "
        "WHERE r.class_id_snapshot=? AND a.subject_id=? AND r.session=? AND r.term=? AND r.report_type=?",
        (class_id, subject_id, session, term, report_type))}
    rows = []
    for student in students:
        old = score_by_student.get(student["id"], {})
        if report_type == "Mid-term Report":
            first, second = old.get("first_score"), old.get("second_score")
        else:
            first, second = old.get("first_score"), old.get("exam_score")
        total = (float(first) + float(second)) if first is not None and second is not None else None
        row = {"_student_id": student["id"], "Admission No.": student["admission_no"], "Student Name": student["name"],
               first_label: first, second_label: second, "Raw total /100": total}
        if not online:
            adjusted = adjusted_scores.get(student["id"])
            row["Added marks"] = adjusted - total if adjusted is not None and total is not None else None
            row["Adjusted /100"] = adjusted
        rows.append(row)
    frame = pd.DataFrame(rows)
    calculated_columns = ["Raw total /100"] + ([] if online else ["Added marks", "Adjusted /100"])
    for column in [first_label, second_label, *calculated_columns]:
        frame[column] = pd.to_numeric(frame[column], errors="coerce").astype("float64")
    if not online:
        st.caption(f"Adjusted totals use the {benchmark}% benchmark and the lowest complete score in this class and arm. "
                   "Save scores to recalculate. Totals can change as more scores arrive.")
    with (nullcontext() if online else st.form("score_entry_form")):
        edited = st.data_editor(
            frame, hide_index=True, use_container_width=True, height=min(660, 44 + 36 * max(len(frame), 1)),
            key=entry["grid_key"] if online else f"score_grid_{class_id}_{subject_id}_{report_type}_{term}_{session}_{st.session_state.get('local_score_grid_revision', 0)}",
            column_config={
                "_student_id": None,
                "Admission No.": st.column_config.TextColumn(disabled=True),
                "Student Name": st.column_config.TextColumn(disabled=True),
                first_label: st.column_config.NumberColumn(first_label, min_value=0, max_value=first_max, step=0.5, format="%.1f"),
                second_label: st.column_config.NumberColumn(second_label, min_value=0, max_value=second_max, step=0.5, format="%.1f"),
                "Raw total /100": None if online else st.column_config.NumberColumn("Raw total /100", disabled=True, format="%.1f"),
                **({} if online else {
                    "Added marks": st.column_config.NumberColumn("Added marks", disabled=True, format="%.1f"),
                    "Adjusted /100": st.column_config.NumberColumn("Adjusted /100", disabled=True, format="%.0f"),
                }),
            },
            disabled=["_student_id", "Admission No.", "Student Name", *calculated_columns],
        )
        save = False if online else st.form_submit_button("Save scores", type="primary")
    if online or save:
        invalid = []
        values = []
        for _, row in edited.iterrows():
            first = as_float(row.get(first_label))
            second = as_float(row.get(second_label))
            if first is not None and not 0 <= first <= first_max:
                invalid.append(f"{row['Student Name']}: {first_label} must be 0–{first_max}.")
            if second is not None and not 0 <= second <= second_max:
                invalid.append(f"{row['Student Name']}: {second_label} must be 0–{second_max}.")
            exam = None if report_type == "Mid-term Report" else second
            second_test = second if report_type == "Mid-term Report" else None
            values.append((int(row["_student_id"]), first, second_test, exam))
        if invalid:
            if online:
                entry["invalid"] = True
            st.error("Please correct these values: " + " ".join(invalid[:5]))
        elif online:
            packed = {sid: {"first_score": first, "second_score": second, "exam_score": exam}
                      for sid, first, second, exam in values if any(v is not None for v in (first, second, exam))}
            autosave_online_entry(entry, packed, lambda: cloud_bridge.score_document(
                class_id, subject_id, session, term, report_type, values))
        else:
            try:
                db.save_score_batch(class_id, subject_id, session, term, report_type, values)
                st.session_state["local_score_grid_revision"] = st.session_state.get("local_score_grid_revision", 0) + 1
                st.session_state.pop(f"class_transfer_{class_id}_{session}_{term}_{report_type}", None)
                st.success(f"Saved all {len(values)} score row(s). You can edit them and save again if you spot a typing mistake.")
                st.rerun()
            except (ValueError, sqlite3.Error) as err:
                st.error(f"Scores could not be confirmed as saved. Reload the latest scores before retrying. {err}")
    shown = entry["saved_values"] if online else score_by_student
    entered = sum(1 for item in shown.values() if item.get("first_score") is not None and
                  item.get("second_score" if report_type == "Mid-term Report" else "exam_score") is not None)
    st.caption(f"{entered} of {len(students)} students have both assessment marks saved for this subject and report period.")
    if online:
        send_class_entries(class_id, session, term, report_type)
    else:
        with st.expander("Export saved class results"):
            st.caption("Save your score and rating changes first. This file includes all saved subjects and domain ratings for the selected class and period.")
            st.warning("The download contains student information. Keep it private and send it only to the school administrator.")
            transfer_key = f"class_transfer_{class_id}_{session}_{term}_{report_type}"
            if st.button("Prepare class results file", key=f"prepare_{transfer_key}"):
                try:
                    st.session_state[transfer_key] = json.dumps(
                        score_transfer.export_class(class_id, session, term, report_type), ensure_ascii=False, allow_nan=False,
                    ).encode("utf-8")
                except (ValueError, sqlite3.Error) as err:
                    st.session_state.pop(transfer_key, None)
                    st.error(str(err))
            if transfer_key in st.session_state:
                st.download_button("Download class results file", st.session_state[transfer_key], "nobles_class_results.json", "application/json", key=f"download_{transfer_key}")
                st.caption("Prepare the file again after making any further changes, including ratings.")


def score_transfers_page():
    st.title("Score Transfers")
    st.caption("Import a teacher's saved class results into this installation. The class, students and subjects must already exist here.")
    uploaded = st.file_uploader("Choose a Nobles class results file", type=["json"], key="class_results_import")
    if not uploaded:
        st.info("Teachers can download the file from Score Entry after saving their work.")
        return
    try:
        payload = score_transfer.read_transfer(uploaded.getvalue())
        counts = score_transfer.import_class(payload)
        cls = payload["class"]
        st.write(f"**{cls['level']} · {cls['name']} {cls.get('arm', '')} · {payload['session']} · {payload['term']} · {payload['report_type']}**")
        st.write(f"{counts['students']} student(s), {counts['scores']} subject score row(s), {counts['ratings']} domain rating(s).")
        replace = False
        if counts["conflicts"]:
            st.warning(f"{counts['conflicts']} saved score or rating row(s) differ. Review the file before replacing anything.")
            st.dataframe(pd.DataFrame(counts["conflict_details"]), hide_index=True, use_container_width=True)
            if counts["conflicts"] > len(counts["conflict_details"]):
                st.caption("Showing the first 100 differing rows.")
            replace = st.checkbox("Replace the differing saved marks and ratings with this file")
        if st.button("Import class results", type="primary", disabled=bool(counts["conflicts"] and not replace)):
            result = score_transfer.import_class(payload, apply=True, replace=replace)
            st.success(f"Imported results for {result['students']} student(s). Open Report Sheets to review and print.")
    except (ValueError, sqlite3.Error) as err:
        st.error(f"Could not import this file. No changes were saved. {err}")


@st.fragment(run_every="30s")
def local_cloud_watch():
    """Show the background receiver's status to the administrator."""
    state = sync_worker.status()
    previous = st.session_state.get("cloud_received_count", state["received"])
    st.session_state["cloud_received_count"] = state["received"]
    if state["received"] > previous:
        st.success("New teacher submissions were received on this laptop.")
        if st.button("Refresh to see adjusted totals", key="refresh_after_sync"):
            st.rerun()
    if state["error"]:
        st.warning(f"Cloud Sync will retry automatically. {state['error']}")
    elif state["review_count"]:
        st.warning(f"Cloud Sync needs review for {state['review_count']} submission(s). Open Cloud Sync.")
    elif state["last_check"]:
        st.caption("Cloud Sync checked")
    else:
        st.caption("Cloud Sync is starting")


def cloud_sync_page():
    st.title("Cloud Sync")
    if notice := st.session_state.pop("period_notice", None):
        st.info(notice)
    if st.session_state.pop("connection_update_notice", False):
        st.success("The saved laptop connection was updated securely.")
    mode = cloud_store.mode()
    if not mode:
        st.info("Automatic sync is not connected on this installation yet. Configure the dedicated Nobles Supabase project in the protected app secrets first.")
        if os.name == "nt":
            with st.form("connect_laptop_supabase"):
                url = st.text_input("Supabase project URL", placeholder="https://your-project.supabase.co")
                key = st.text_input("Supabase server secret key", type="password")
                submitted = st.form_submit_button("Save connection in Windows Credential Manager", type="primary")
            if submitted:
                try:
                    cloud_store.configure({"mode": "local", "url": url.strip(), "secret_key": key.strip()})
                    cloud_store.get_document("connection-probe")
                    local_vault.save_connection(url.strip(), key.strip())
                    st.success("Connection saved securely on this laptop.")
                    st.rerun()
                except ValueError as err:
                    cloud_store.configure({})
                    st.error(str(err))
            st.caption("Enter the server key yourself. It is saved in Windows Credential Manager for this Windows account.")
        st.code('[nobles_sync]\nmode = "local"\nurl = "https://YOUR_PROJECT.supabase.co"\nsecret_key = "YOUR_SERVER_SECRET_KEY"', language="toml")
        st.caption("Use mode online in Streamlit Secrets and local on the laptop. Never put the secret key in GitHub or send it in chat.")
        return
    if mode == "local" and os.name == "nt":
        with st.expander("Update saved connection"):
            st.caption("Enter a replacement server key for the saved project. The existing connection is kept if verification fails.")
            with st.form("update_laptop_supabase", clear_on_submit=True):
                replacement_key = st.text_input("New Supabase server secret key", type="password")
                update_connection = st.form_submit_button("Verify and save replacement key", type="primary")
            if update_connection:
                try:
                    local_vault.replace_connection_key(replacement_key)
                except (ValueError, KeyError) as err:
                    st.error(f"The replacement was not saved. {err}")
                else:
                    st.session_state["connection_update_notice"] = True
                    st.rerun()
    try:
        cloud_store.get_revision("governance")
    except ValueError as err:
        st.warning(f"The saved school connection is unavailable. {err}")
        st.caption("Your laptop records remain available. Check the connection and retry.")
        st.button("Retry school connection", key="retry_school_connection")
        return
    st.success("Connected to the dedicated Nobles Supabase project.")
    if st.button("Test connection with sample data"):
        try:
            cloud_store.test_connection()
            st.success("Supabase write, read and update succeeded with a synthetic test record.")
        except ValueError as err:
            st.error(str(err))
    if mode == "online":
        st.caption("Saved teacher scores and ratings are sent to the cloud. The laptop imports them while its app is running and connected.")
        try:
            if not cloud_store.get_document("staff"):
                st.warning("Online staff accounts need secure storage before additional accounts can be created.")
                consent = st.checkbox("I authorize storing online staff usernames, roles and salted password hashes in the Nobles Supabase project.")
                if st.button("Enable online staff storage", disabled=not consent):
                    cloud_bridge.enable_staff_storage()
                    st.success("Online staff storage enabled.")
                    st.rerun()
        except ValueError as err:
            st.error(str(err))
        return
    else:
        st.caption("Keep this administrator app open and connected to the internet to receive teacher submissions automatically.")
        if st.button("Check for submissions now"):
            try:
                count, errors = cloud_bridge.sync_downloads(force=True)
                st.success(f"Received {count} submission(s).")
                for error in errors:
                    st.warning(error["message"])
            except ValueError as err:
                st.error(str(err))
        st.subheader("Publish teacher logins")
        st.caption("Copy active laptop teachers to the dedicated Nobles Supabase project. This sends names, usernames, roles and salted password hashes. Existing online accounts and student records are preserved. Edit or disable online accounts in the online Staff Accounts page.")
        teacher_count = db.one("SELECT COUNT(*) FROM staff_accounts WHERE role='Teacher' AND active=1")[0]
        st.write(f"{teacher_count} active teacher account(s) on this laptop.")
        teacher_consent = st.checkbox("I authorize publishing these teacher accounts to Nobles Supabase.", key="publish_teacher_consent")
        if st.button("Publish active teacher accounts", disabled=not teacher_consent or not teacher_count):
            try:
                added, unchanged = cloud_bridge.publish_active_teachers()
                st.success(f"{added} teacher account(s) published. {unchanged} already matched.")
            except ValueError as err:
                st.error(str(err))
    st.subheader("Publish or remove an academic period")
    st.caption("Only the selected period and classes become available online. Student and subject changes are made on this laptop.")
    session, term, report_type = render_context("publish_period")
    if not session:
        return
    try:
        current = cloud_store.get_document(publications.period_key(session, term, report_type))
        revision = current["revision"] if current else 0
        published = bool(current and current["payload"].get("kind") == "period_catalog")
        classes = active_classes()
        teachers = db.rows("SELECT display_name FROM staff_accounts WHERE role='Teacher' AND active=1")
        matched = [c["id"] for c in classes if c["class_teacher"] and sum(
            governance.norm(t["display_name"]) == governance.norm(c["class_teacher"]) for t in teachers) == 1]
        ids = [c["id"] for c in classes]
        prior = [c["id"] for c in current["payload"]["classes"] if c["id"] in ids] if published else matched
        selection = st.multiselect("Classes to publish", ids, default=prior,
                                   format_func=lambda i: class_label(next(c for c in classes if c["id"] == i)),
                                   key=f"publish_classes_{session}_{term}_{report_type}_{revision}")
        count = sum(db.one("SELECT COUNT(*) FROM students WHERE class_id=? AND active=1", (i,))[0] for i in selection)
        st.write(f"Selected · {len(selection)} classes · {count} students · {len(db.rows('SELECT id FROM subjects WHERE active=1'))} subjects")
        st.caption("Publishing includes names, admission numbers, sex, class and arm, class teachers and active subjects. Replacing a publication clears its older unsent drafts.")
        consent = st.checkbox("I authorize publishing these classes and subjects for this period to Nobles Supabase.",
                              key=f"period_consent_{session}_{term}_{report_type}_{revision}_{'_'.join(map(str, sorted(selection)))}")
        if st.button("Publish selected period", disabled=not consent or not selection, type="primary"):
            new_revision = cloud_bridge.publish_period(session, term, report_type, selection, revision)
            try:
                cloud_bridge.clear_period_drafts(session, term, report_type, new_revision)
                st.session_state["period_notice"] = "Period published. Teachers can access their assigned classes and subjects."
            except ValueError as err:
                st.session_state["period_notice"] = f"Period published. Older draft cleanup needs attention. {err}"
            st.rerun()
        if published:
            st.warning("Removing this period withdraws teacher access and clears its unsent drafts. Submitted entries and laptop records are kept.")
            remove = st.checkbox("I confirm removal of this period from teacher access.", key=f"remove_period_{session}_{term}_{report_type}_{revision}")
            if st.button("Remove published period", disabled=not remove):
                new_revision = cloud_bridge.withdraw_period(session, term, report_type, revision)
                try:
                    cleared = cloud_bridge.clear_period_drafts(session, term, report_type, new_revision)
                    st.session_state["period_notice"] = f"Period removed from teacher access. Cleared {cleared} unsent drafts."
                except ValueError as err:
                    st.session_state["period_notice"] = f"Period removed. Draft cleanup needs attention. {err}"
                st.rerun()
        elif current:
            st.info("This period is currently withdrawn.")
            if st.button("Retry withdrawn draft cleanup"):
                cleared = cloud_bridge.clear_period_drafts(session, term, report_type, revision)
                st.success(f"Cleared {cleared} older unsent drafts.")
        if mode == "local":
            pending = cloud_store.list_documents("score:", "scores") + cloud_store.list_documents("rating:", "ratings")
            if pending:
                st.subheader("Pending cloud submissions")
                for doc in pending:
                    payload = doc["payload"]
                    label = f"{payload['class']['name']} {payload['class']['arm']} · {payload.get('subject') or payload.get('trait')} · {payload['session']} · {payload['term']}"
                    with st.expander(label):
                        st.dataframe(pd.DataFrame(payload["rows"]), hide_index=True, width="stretch")
                        confirmed = st.checkbox("Replace differing laptop values with this submission", key=f"cloud_replace_{doc['key']}")
                        if st.button("Import reviewed submission", key=f"cloud_import_{doc['key']}"):
                            try:
                                policy = governance.require_bound()
                                if policy["payload"].get("maintenance"):
                                    raise ValueError("Resume academic entry before importing submissions.")
                                apply = cloud_bridge.apply_scores if payload["kind"] == "scores" else cloud_bridge.apply_ratings
                                apply(doc["key"], doc["revision"], payload, replace=confirmed)
                                cloud_bridge.acknowledge_submission(doc)
                                st.success("Imported and cleared the cloud submission.")
                                st.rerun()
                            except ValueError as err:
                                st.error(str(err))
    except ValueError as err:
        st.error(str(err))


def skills_ratings_page():
    st.title("Affective & Psychomotor")
    try:
        if cloud_store.mode() == "online":
            governance.require_writable()
    except ValueError as err:
        st.warning(str(err))
        return
    st.caption("Record each student's observed skills and behaviour. Saved ratings appear on their report sheet.")
    session, term, report_type = render_context("skills")
    if session is None or not load_online_period(session, term, report_type):
        return
    class_id = select_class(key="skills_class")
    if class_id is None:
        return
    students = students_for_score_entry(class_id, session, term, report_type)
    if not students:
        st.info("There are no students available for this class and report period.")
        return

    domain = st.radio("Domain", ["Affective", "Psychomotor"], horizontal=True, key="skills_domain")
    traits = AFFECTIVE_TRAITS if domain == "Affective" else PSYCHOMOTOR_TRAITS
    trait = st.selectbox("Trait", traits, key=f"skills_trait_{domain}")
    online = cloud_store.mode() == "online"
    entry = None
    if online:
        scope = cloud_bridge.draft_scope(class_id, session, term, report_type)
        key = cloud_bridge.rating_key(class_id, session, term, report_type, domain, trait)
        entry = open_online_entry(scope, key, lambda payload: cloud_bridge.rating_values(class_id, payload))
        if entry is None:
            return
    st.caption("Rating scale · 1 Needs improvement · 2 Fair · 3 Good · 4 Very good · 5 Excellent")
    if notice := st.session_state.pop("skills_notice", None):
        st.success(notice)
    saved = {} if online else {
        int(row["student_id"]): row["rating"] for row in db.rows(
            "SELECT r.student_id,rt.rating FROM reports r JOIN students st ON st.id=r.student_id "
            "JOIN ratings rt ON rt.report_id=r.id WHERE COALESCE(r.class_id_snapshot,st.class_id)=? "
            "AND r.session=? AND r.term=? AND r.report_type=? AND rt.domain=? AND rt.trait=?",
            (class_id, session, term, report_type, domain, trait),
        )
    }
    if online:
        saved = entry["initial_values"]
    frame = pd.DataFrame([
        {"_student_id": student["id"], "Admission No.": student["admission_no"],
         "Student Name": student["name"], "Rating (1–5)": saved.get(student["id"])}
        for student in students
    ])
    frame["Rating (1–5)"] = pd.to_numeric(frame["Rating (1–5)"], errors="coerce").astype("float64")
    revision = st.session_state.get("skills_revision", 0)
    with (nullcontext() if online else st.form("skills_entry_form")):
        edited = st.data_editor(
            frame, hide_index=True, width="stretch", height=min(660, 44 + 36 * len(frame)),
            key=entry["grid_key"] if online else f"skills_grid_{class_id}_{session}_{term}_{report_type}_{domain}_{trait}_{revision}",
            disabled=["_student_id", "Admission No.", "Student Name"],
            column_config={"_student_id": None,
                           "Rating (1–5)": st.column_config.NumberColumn("Rating (1–5)", min_value=1, max_value=5, step=1)},
        )
        submit = False if online else st.form_submit_button("Save ratings", type="primary")
    if online or submit:
        updates = []
        values = {}
        for _, row in edited.iterrows():
            value = as_float(row["Rating (1–5)"])
            if value is not None and (not value.is_integer() or not 1 <= value <= 5):
                if online:
                    entry["invalid"] = True
                st.error(f"Enter a whole number from 1 to 5 for {row['Student Name']}.")
                return
            student_id = int(row["_student_id"])
            rating = int(value) if value is not None else None
            if rating is not None:
                values[student_id] = rating
            previous = saved.get(student_id)
            if rating != previous:
                updates.append((student_id, previous, rating))
        if online:
            autosave_online_entry(entry, values, lambda: cloud_bridge.rating_document(
                class_id, session, term, report_type, domain, trait, students, values))
        else:
            try:
                count = db.save_rating_batch(class_id, session, term, report_type, domain, trait, updates)
                st.session_state["skills_notice"] = f"Saved {count} rating change(s)."
                st.session_state["skills_revision"] = revision + 1
                st.rerun()
            except (ValueError, sqlite3.Error) as err:
                st.error(f"Ratings were not saved. {err}")

    saved = entry["saved_values"] if online else saved
    blank_students = [student["id"] for student in students if saved.get(student["id"]) is None]
    st.caption(f"{len(students) - len(blank_students)} of {len(students)} students have a rating for {trait}.")
    with st.expander("Fill blank ratings for this trait"):
        st.caption("Use this only when you have assessed every student with a blank rating at the same level. Existing ratings are kept. Save grid edits first.")
        fill_rating = st.selectbox("Rating to enter in blank cells", [1, 2, 3, 4, 5], index=None, key="skills_fill_rating")
        if st.button("Fill and save blanks", disabled=fill_rating is None or not blank_students or (online and ("pending_values" in entry or entry.get("invalid")))):
            try:
                updates = [(student_id, None, fill_rating) for student_id in blank_students]
                if online:
                    values = dict(saved)
                    values.update({sid: rating for sid, previous, rating in updates})
                    revision, base = cloud_bridge.save_entry_draft(
                        cloud_bridge.rating_document(class_id, session, term, report_type, domain, trait, students, values),
                        entry["draft_revision"], entry["base_revision"], current_user["id"], current_user["role"] == "Administrator")
                    entry.update(draft_revision=revision, base_revision=base, saved_values=values,
                                 owner_id=entry["owner_id"] or current_user["id"], submitted=False)
                    # Rebuild the grid from the saved values after filling the blanks.
                    entry["initial_values"] = values
                    epoch_key = "epoch_" + entry["state_key"]
                    st.session_state[epoch_key] = st.session_state.get(epoch_key, 0) + 1
                    entry["grid_seen"] = False
                    st.rerun()
                else:
                    count = db.save_rating_batch(class_id, session, term, report_type, domain, trait, updates, fill_blanks=True)
                st.session_state["skills_notice"] = f"Filled {count} blank rating(s)."
                st.session_state["skills_revision"] = revision + 1
                st.rerun()
            except (ValueError, sqlite3.Error) as err:
                st.error(f"Ratings were not saved. {err}")
    if online:
        send_class_entries(class_id, session, term, report_type)


def report_data(student_id, session, term, report_type):
    student = as_dict(db.one(
        "SELECT st.*,cl.level,cl.class_name,cl.arm,cl.class_teacher FROM students st "
        "JOIN classes cl ON cl.id=st.class_id WHERE st.id=?", (student_id,),
    ))
    report = as_dict(db.one(
        "SELECT * FROM reports WHERE student_id=? AND session=? AND term=? AND report_type=?",
        (student_id, session, term, report_type),
    ))
    report_id = report.get("id")
    report_class_id = report.get("class_id_snapshot") or student.get("class_id")
    report_level = report.get("class_level_snapshot") or student.get("level")
    for field in ("class_name", "arm", "class_teacher"):
        student[field] = report.get(f"{field}_snapshot") or student.get(field, "")
    student["level"] = report_level
    required_score_fields = ("first_score", "second_score") if report_type == "Mid-term Report" else ("first_score", "exam_score")
    scores = {}
    if report_id:
        for row in db.rows("SELECT * FROM scores WHERE report_id=?", (report_id,)):
            if any(row[field] is not None for field in required_score_fields):
                scores[int(row["subject_id"])] = dict(row)
    # A student's saved marks determine the subjects on their report, including
    # subjects archived after the marks were entered.
    subjects = [dict(row) for row in db.rows(
        "SELECT sub.* FROM subjects sub JOIN scores sc ON sc.subject_id=sub.id "
        "WHERE sc.report_id=? ORDER BY sub.name COLLATE NOCASE", (report_id,),
    ) if int(row["id"]) in scores] if report_id else []
    marks = db.rows(
        "SELECT r.student_id,adj.subject_id,adj.total FROM reports r "
        "JOIN adjusted_scores adj ON adj.report_id=r.id WHERE r.class_id_snapshot=? AND r.session=? AND r.term=? AND r.report_type=?",
        (report_class_id, session, term, report_type),
    ) if report_class_id else []
    adjusted_by_subject = {}
    for mark in marks:
        adjusted_by_subject.setdefault(int(mark["subject_id"]), {})[int(mark["student_id"])] = mark["total"]
    grade_list = grade_rows()
    result_rows = []
    values = []
    missing = 0
    incomplete_assessments = 0
    any_score_entered = False
    class_marks = [value for totals in adjusted_by_subject.values() for value in totals.values()]
    for subject in subjects:
        score = scores.get(subject["id"])
        if score and any(score.get(field) is not None for field in required_score_fields):
            any_score_entered = True
        if not score or any(score.get(field) is None for field in required_score_fields):
            incomplete_assessments += 1
        raw_total = report_score(score, report_type)
        cohort_totals = adjusted_by_subject.get(subject["id"], {})
        total = cohort_totals.get(int(student_id)) if raw_total is not None else None
        if total is None:
            missing += 1
        else:
            values.append(total)
        peers = list(cohort_totals.values())
        position = ""
        if total is not None:
            position_num = 1 + sum(value > total for value in peers)
            suffix = "th" if 10 <= position_num % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(position_num % 10, "th")
            position = f"{position_num}{suffix}"
        band = grade_for(total, grade_list)
        first = score.get("first_score") if score else None
        second = (score.get("second_score") if score else None) if report_type == "Mid-term Report" else (score.get("exam_score") if score else None)
        result_rows.append({
            "subject_id": subject["id"], "subject": subject["name"], "first": number_text(first) or "—",
            "second": number_text(second) or "—", "total": number_text(total) or "—",
            "class_average": number_text(sum(peers) / len(peers)) if peers else "—",
            "highest": number_text(max(peers)) if peers else "—", "lowest": number_text(min(peers)) if peers else "—",
            "position": position or "—", "grade": band["letter"] or "—", "remark": band["remark"] or "—",
            "raw_total": raw_total, "adjusted_total": total,
        })
    class_average = sum(class_marks) / len(class_marks) if class_marks else None
    total_score = sum(values) if values else 0
    average = sum(values) / len(values) if values else None
    if report_id:
        ratings = {row["domain"]: {} for row in db.rows("SELECT DISTINCT domain FROM ratings WHERE report_id=?", (report_id,))}
        for rating in db.rows("SELECT domain,trait,rating FROM ratings WHERE report_id=?", (report_id,)):
            ratings.setdefault(rating["domain"], {})[rating["trait"]] = rating["rating"]
    else:
        ratings = {}
    settings = get_school_settings()
    period_dates = {
        "closing_date": db.setting(report_period_setting_key(session, term, "closing_date"), report.get("closing_date", "")),
        "resumption_date": db.setting(report_period_setting_key(session, term, "resumption_date"), report.get("resumption_date", "")),
    }
    status, status_message = calculate_result_status(values, any_score_entered, incomplete_assessments, grade_list)
    auto_comment = automatic_principal_comment(average, status, result_rows)
    ratings_count = sum(
        1 for domain in ratings.values() for rating in domain.values() if rating is not None
    )
    report_readiness = {
        "completed_subjects": len(subjects) - missing,
        "total_subjects": len(subjects),
        "ratings_completed": ratings_count,
        "ratings_total": len(AFFECTIVE_TRAITS) + len(PSYCHOMOTOR_TRAITS),
        "attendance_complete": report.get("days_present") is not None and report.get("days_open") is not None,
        "principal_comment_complete": bool(str(report.get("principal_comment") or "").strip() or auto_comment),
        "closing_date_complete": bool(period_dates["closing_date"]),
        "resumption_date_complete": bool(period_dates["resumption_date"]),
        "school_logo_complete": bool(image_uri("logo_image")),
        "principal_signature_complete": bool(image_uri("principal_signature")),
    }
    return {
        "student": student, "report": report, "report_id": report_id, "subjects": subjects,
        "score_rows": result_rows, "total_score": number_text(total_score), "maximum_score": len(subjects) * 100,
        "student_average": number_text(average) if average is not None else "—",
        "class_average": number_text(class_average) if class_average is not None else "—",
        "missing_subjects": missing, "ratings": ratings, "school": settings, "grade_keys": grade_list,
        "period_dates": period_dates, "status": status, "incomplete_assessments": incomplete_assessments,
        "status_message": status_message, "report_readiness": report_readiness,
        "auto_principal_comment": auto_comment,
        "benchmark": 70 if report_level == "Junior" else 60,
    }


def report_payload(data, session, term, report_type):
    return {
        "school": data["school"], "student": data["student"],
        "details": {
            **data["report"], **data["period_dates"], "session": session, "term": term,
            "promotion_status": data["status"],
            "principal_comment": str(data["report"].get("principal_comment") or "").strip() or data["auto_principal_comment"],
        },
        "report_type": report_type, "score_rows": data["score_rows"],
        "total_score": data["total_score"], "maximum_score": data["maximum_score"],
        "student_average": data["student_average"], "class_average": data["class_average"],
        "missing_subjects": data["missing_subjects"], "grade_keys": data["grade_keys"],
        "ratings": {
            domain: [(trait, values.get(trait)) for trait in traits]
            for domain, traits in (("Affective", AFFECTIVE_TRAITS), ("Psychomotor", PSYCHOMOTOR_TRAITS))
            for values in [data["ratings"].get(domain, {})]
        },
        "logo_uri": image_uri("logo_image"), "signature_uri": image_uri("principal_signature"),
    }


def report_sheets_page(user: dict):
    st.title("Individual Report Sheets")
    session, term, report_type = render_context("report")
    if session is None:
        return
    class_id = select_class(key="report_class")
    if class_id is None:
        return
    roster = students_for_report_class(class_id, session, term, report_type)
    if not roster:
        st.info("Add a student to this class first.")
        return
    with db.connect() as conn:
        class_checks = class_report_readiness(
            conn, [student["id"] for student in roster], class_id, session, term, report_type
        )
    with st.expander("Class report preparation", expanded=False):
        st.caption("Checks saved scores, ratings and attendance for this class and period. "
                   "A subject with no marks entered cannot yet be detected as missing.")
        metrics = st.columns(4)
        metrics[0].metric("Scores complete", f"{sum(c['scores_complete'] for c in class_checks)}/{len(roster)}")
        metrics[1].metric("Ratings complete", f"{sum(c['ratings_complete'] for c in class_checks)}/{len(roster)}")
        metrics[2].metric("Attendance entered", f"{sum(c['attendance_complete'] for c in class_checks)}/{len(roster)}")
        metrics[3].metric("Ready for review", f"{sum(c['ready_for_review'] for c in class_checks)}/{len(roster)}")
        needs_review = st.checkbox("Show only students needing entries", key=f"readiness_{class_id}_{session}_{term}_{report_type}")
        checklist = []
        for student, check in zip(roster, class_checks):
            if needs_review and check["ready_for_review"]:
                continue
            checklist.append({
                "Student": student["name"],
                "Subjects complete": f"{check['complete_subjects']}/{check['recorded_subjects']}",
                "Affective": f"{check['Affective']}/{len(DOMAIN_TRAITS['Affective'])}",
                "Psychomotor": f"{check['Psychomotor']}/{len(DOMAIN_TRAITS['Psychomotor'])}",
                "Attendance": "Entered" if check["attendance_complete"] else "Needs entry",
                "Review": "Ready" if check["ready_for_review"] else "Needs entries",
            })
        if checklist:
            st.dataframe(checklist, hide_index=True, use_container_width=True)
        else:
            st.success("All students have the checked entries for review.")
        st.caption("Also check the school logo, principal signature and period dates in Settings before printing.")
    with st.expander("Print the whole class as one PDF", expanded=False):
        st.caption("Creates one A4 report page per student in alphabetical order. Save the combined PDF, or print the batch.")
        if st.button("Prepare class report batch", key=f"batch_print_{class_id}_{session}_{term}_{report_type}"):
            with st.spinner(f"Preparing {len(roster)} student reports…"):
                batch_data = [report_data(item["id"], session, term, report_type) for item in roster]
                batch_payloads = [report_payload(item, session, term, report_type) for item in batch_data]
            incomplete = sum(item["missing_subjects"] > 0 for item in batch_data)
            if incomplete:
                st.warning(f"{incomplete} report(s) have a recorded subject with a missing assessment mark. Check those scores before printing.")
            components.html(render_report_batch(batch_payloads), height=900, scrolling=True)

    student_id = st.selectbox("Student", [item["id"] for item in roster],
                              format_func=lambda sid: next(f"{item['name']} · {item['admission_no']}" for item in roster if item["id"] == sid),
                              key=f"report_student_{class_id}")
    data = report_data(student_id, session, term, report_type)
    st.markdown("#### Result status")
    status_renderers = {
        "Pass": st.success, "Fail": st.error, "Incomplete": st.warning,
        "Review": st.warning, "Pending": st.info,
    }
    status_renderers.get(data["status"], st.info)(f"**{data['status']}** · {data['status_message']}")
    st.caption("Pass/Fail follows the adjusted average printed on this report and the current grade keys. With the Junior/Senior benchmark floors, complete reports will normally be Pass under the default grade scale.")
    with st.expander(f"Benchmark calculation · {data['benchmark']}%", expanded=True):
        st.caption("For each subject, the lowest complete score is raised to the benchmark when needed. "
                   "One tenth of that increase is added to other scores, with the benchmark as the minimum. "
                   "Final totals are rounded to whole marks. The original marks remain saved.")
        calculations = [{
            "Subject": row["subject"],
            "Original total": number_text(row["raw_total"]) or "—",
            "Added marks": number_text(row["adjusted_total"] - row["raw_total"])
            if row["adjusted_total"] is not None and row["raw_total"] is not None else "—",
            "Adjusted total": number_text(row["adjusted_total"]) or "—",
        } for row in data["score_rows"]]
        if calculations:
            st.dataframe(calculations, hide_index=True, use_container_width=True)
            st.caption("Calculations update as complete scores arrive for the class and arm.")
        else:
            st.info("No subject scores are available for this report yet.")
    readiness = data["report_readiness"]
    with st.expander("Report preparation checklist", expanded=data["status"] in {"Pending", "Incomplete", "Review"}):
        st.caption("Cognitive results and the default principal comment come from saved scores. Ratings and attendance require staff input.")
        st.write(f"- Cognitive subject totals: {readiness['completed_subjects']} of {readiness['total_subjects']} complete")
        st.write(f"- Automatic average, grades, positions and result status: {'Ready' if data['status'] in {'Pass', 'Fail'} else 'Waiting for complete scores'}")
        st.write(f"- Affective and psychomotor ratings: {readiness['ratings_completed']} of {readiness['ratings_total']} entered")
        st.write(f"- Attendance: {'Entered' if readiness['attendance_complete'] else 'Needs entry'}")
        comment_mode = 'Custom comment' if str(data['report'].get('principal_comment') or '').strip() else 'Automatic' if data['auto_principal_comment'] else 'Waiting for complete scores'
        st.write(f"- Principal comment: {comment_mode}")
        st.write(f"- Closing and resumption dates: {'Both set' if readiness['closing_date_complete'] and readiness['resumption_date_complete'] else 'Check Settings for this session and term'}")
        st.write(f"- School logo and principal signature: {'Both uploaded' if readiness['school_logo_complete'] and readiness['principal_signature_complete'] else 'Check School Settings'}")
    if data["missing_subjects"]:
        st.warning(f"{data['missing_subjects']} recorded subject(s) have a missing assessment mark. Check the student's saved scores before printing.")
    elif not data["subjects"]:
        st.info("No subjects have been recorded for this student in this report period. Add marks in Score Entry to include them here.")
    with st.expander("Edit comments and attendance", expanded=False):
        current = data["report"]
        with st.form(f"report_details_{student_id}_{session}_{term}_{report_type}"):
            has_attendance = current.get("days_present") is not None or current.get("days_open") is not None
            record_attendance = st.checkbox("Record attendance", value=has_attendance)
            if record_attendance:
                c1, c2 = st.columns(2)
                present = c1.number_input("Days present", min_value=0, step=1, value=int(current.get("days_present") or 0))
                opened = c2.number_input("School days open", min_value=0, step=1, value=int(current.get("days_open") or 0))
            else:
                present, opened = None, None
            principal_comment = current.get("principal_comment", "")
            if user["role"] == "Administrator":
                if data["auto_principal_comment"]:
                    st.caption(f"Automatic comment: {data['auto_principal_comment']}")
                else:
                    st.caption("An automatic comment appears when all recorded scores are complete.")
                principal_comment = st.text_area(
                    "Custom principal comment (optional)", value=principal_comment or "", height=100,
                    placeholder="Leave blank to use the automatic comment.",
                )
            else:
                st.caption("The principal comment is reserved for an administrator.")
            save_details = st.form_submit_button("Save report details", type="primary")
        if save_details:
            if present is not None and opened is not None and present > opened:
                st.error("Days present cannot be greater than school days open.")
            else:
                rid = data["report_id"] or db.get_or_create_report(student_id, session, term, report_type)
                if user["role"] == "Administrator":
                    db.run("UPDATE reports SET days_present=?,days_open=?,principal_comment=? WHERE id=?",
                           (present, opened, principal_comment.strip(), rid))
                else:
                    db.run("UPDATE reports SET days_present=?,days_open=? WHERE id=?", (present, opened, rid))
                st.success("Report details saved.")
                st.rerun()

        st.markdown("#### Affective and psychomotor ratings")
        rating_rows = []
        for domain, traits in (("Affective", AFFECTIVE_TRAITS), ("Psychomotor", PSYCHOMOTOR_TRAITS)):
            stored = data["ratings"].get(domain, {})
            for trait in traits:
                rating_rows.append({"Domain": domain, "Trait": trait, "Rating (1–5)": stored.get(trait)})
        rating_frame = pd.DataFrame(rating_rows)
        with st.form(f"ratings_{student_id}_{session}_{term}_{report_type}"):
            edited_ratings = st.data_editor(rating_frame, hide_index=True, use_container_width=True,
                                            key=f"rating_grid_{student_id}_{session}_{term}_{report_type}",
                                            disabled=["Domain", "Trait"],
                                            column_config={"Rating (1–5)": st.column_config.NumberColumn("Rating (1–5)", min_value=1, max_value=5, step=1)})
            save_ratings = st.form_submit_button("Save ratings")
        if save_ratings:
            rid = data["report_id"] or db.get_or_create_report(student_id, session, term, report_type)
            with db.connect() as conn:
                for _, row in edited_ratings.iterrows():
                    rating = None if pd.isna(row["Rating (1–5)"]) else int(row["Rating (1–5)"])
                    conn.execute("INSERT INTO ratings(report_id,domain,trait,rating) VALUES (?,?,?,?) ON CONFLICT(report_id,domain,trait) DO UPDATE SET rating=excluded.rating",
                                 (rid, row["Domain"], row["Trait"], rating))
            st.success("Ratings saved.")
            st.rerun()

    st.markdown("#### Print preview")
    st.caption("Use **Print / Save as PDF** inside the sheet and choose A4 paper in the print dialog.")
    payload = report_payload(data, session, term, report_type)
    components.html(render_report(payload), height=1210, scrolling=True)


def academic_history_page():
    st.title("Academic History & CGPA")
    st.caption("This administrator tool calculates an individual student's cumulative GPA from complete SS1–SS3 Term Report subjects. Junior and mid-term results are excluded.")
    students = [dict(row) for row in db.rows(
        "SELECT st.id,st.name,st.admission_no,st.active,cl.class_name,cl.arm "
        "FROM students st JOIN classes cl ON cl.id=st.class_id "
        "ORDER BY st.name COLLATE NOCASE,st.admission_no COLLATE NOCASE"
    )]
    if not students:
        st.info("There are no student records yet.")
        return
    student_id = st.selectbox(
        "Find a student", [item["id"] for item in students],
        format_func=lambda sid: next(
            f"{item['name']} · {item['admission_no']} · {item['class_name']} {item['arm']}" for item in students if item["id"] == sid
        ), key="history_student",
    )
    all_marks = [dict(row) for row in db.rows(
        "SELECT r.id report_id,r.student_id,r.session,r.term,r.report_type,r.class_id_snapshot,"
        "r.class_level_snapshot,r.class_name_snapshot,sc.subject_id,sub.name subject,sub.credit,"
        "adj.total adjusted_total "
        "FROM reports r JOIN scores sc ON sc.report_id=r.id JOIN subjects sub ON sub.id=sc.subject_id "
        "LEFT JOIN adjusted_scores adj ON adj.report_id=sc.report_id AND adj.subject_id=sc.subject_id "
        "WHERE r.report_type='Term Report'"
    )]
    grades = grade_rows()
    term_marks = []
    periods_by_level = {1: set(), 2: set(), 3: set()}
    student_marks = [item for item in all_marks if item["student_id"] == student_id]
    for item in student_marks:
        class_number = senior_class_number(item["class_name_snapshot"])
        score = item["adjusted_total"]
        if item["class_level_snapshot"] != "Senior" or class_number is None or score is None:
            continue
        periods_by_level[class_number].add((item["session"], item["term"]))
        band = grade_for(score, grades)
        if band.get("points") is None:
            continue
        term_marks.append({
            "Session": item["session"], "Term": item["term"], "Senior class": f"SS{class_number}",
            "Subject": item["subject"], "Score /100": score, "Grade": band["letter"],
            "Credit units": item["credit"], "Grade points": band["points"],
        })
    coverage = {level: len(periods) for level, periods in periods_by_level.items()}
    covered = sum(min(count, 3) for count in coverage.values())
    ready = all(count >= 3 for count in coverage.values())
    st.caption("Senior term coverage: " + " · ".join(f"SS{level}: {min(count, 3)}/3 terms" for level, count in coverage.items()))
    if ready:
        st.success("SS1, SS2 and SS3 each have three recorded term periods. Review subject completeness before using this CGPA for an official transcript.")
    else:
        st.info(f"Provisional CGPA · {covered}/9 term periods recorded across SS1–SS3. It becomes complete only after three term periods are recorded for each senior class level.")
    if term_marks:
        frame = pd.DataFrame(term_marks).sort_values(["Session", "Term", "Senior class", "Subject"], kind="stable")
        frame["Quality points"] = frame["Credit units"] * frame["Grade points"]
        credits = frame["Credit units"].sum()
        cgpa = frame["Quality points"].sum() / credits if credits else 0
        c1, c2, c3 = st.columns(3)
        c1.metric("Cumulative GPA", f"{cgpa:.2f} / 5.00")
        c2.metric("Recorded terms", covered, "of 9 across SS1–SS3")
        c3.metric("Graded subject records", len(frame))
        display_frame = frame.drop(columns=["Quality points"])
        st.dataframe(display_frame, hide_index=True, use_container_width=True)
        st.download_button("Download transcript CSV", display_frame.to_csv(index=False).encode("utf-8-sig"), "student_academic_history.csv", "text/csv")
    else:
        st.info("No complete Senior SS1–SS3 term subject results yet. Once both CAT and Exam are saved, a subject appears here.")
    midterms = db.rows(
        "SELECT r.session,r.term,sub.name subject,sc.first_score,sc.second_score "
        "FROM reports r JOIN scores sc ON sc.report_id=r.id JOIN subjects sub ON sub.id=sc.subject_id "
        "WHERE r.student_id=? AND r.report_type='Mid-term Report' ORDER BY r.session,r.term,sub.name COLLATE NOCASE",
        (student_id,),
    )
    mid = [
        {"Session": row["session"], "Term": row["term"], "Subject": row["subject"],
         "Test 1": row["first_score"], "Test 2": row["second_score"],
         "Total /100": float(row["first_score"]) + float(row["second_score"])}
        for row in midterms if row["first_score"] is not None and row["second_score"] is not None
    ]
    if mid:
        st.subheader("Mid-term records (not counted toward CGPA)")
        st.dataframe(pd.DataFrame(mid), hide_index=True, use_container_width=True)


def settings_page(user: dict):
    st.title("School Settings & Data Backup")
    settings = get_school_settings()
    tab1, tab2, tab3 = st.tabs(["School identity", "Grade keys", "Backup / Restore"])
    with tab1:
        with st.form("school_settings_form"):
            school_name = st.text_input("School name", value=settings.get("school_name", ""))
            address = st.text_input("School address", value=settings.get("school_address", ""))
            c1, c2 = st.columns(2)
            phone = c1.text_input("School phone", value=settings.get("school_phone", ""))
            email = c2.text_input("School email", value=settings.get("school_email", ""))
            principal = st.text_input("Principal name", value=settings.get("principal_name", ""))
            st.caption("The report will show the role as Principal.")
            save_school = st.form_submit_button("Save school details", type="primary")
        if save_school:
            for key, value in (("school_name", school_name), ("school_address", address), ("school_phone", phone),
                               ("school_email", email), ("principal_name", principal), ("principal_title", "Principal")):
                db.set_setting(key, value.strip())
            st.success("School identity saved.")
            st.rerun()
        st.markdown("#### Closing and resumption dates")
        st.caption("Set these once for each academic session and term. They will appear on every student's term and mid-term report for that period.")
        sessions = academic_session_options()
        custom_session = "Enter another session…"
        date_cols = st.columns([1.2, 1])
        with date_cols[0]:
            selected_date_session = st.selectbox(
                "Academic session for these dates", sessions + [custom_session],
                index=sessions.index(DEFAULT_SESSION), key="settings_date_session",
            )
            if selected_date_session == custom_session:
                date_session = st.text_input(
                    "Enter session as YYYY/YYYY", placeholder="e.g. 2036/2037", key="settings_custom_date_session",
                ).strip()
                match = re.fullmatch(r"(\d{4})/(\d{4})", date_session)
                if date_session and (not match or int(match.group(2)) != int(match.group(1)) + 1):
                    st.warning("Use two consecutive years, such as 2035/2036.")
                    date_session = ""
            else:
                date_session = selected_date_session
        with date_cols[1]:
            date_term = st.selectbox("Term", TERMS, key="settings_date_term")
        if date_session:
            closing_key = report_period_setting_key(date_session, date_term, "closing_date")
            resumption_key = report_period_setting_key(date_session, date_term, "resumption_date")
            date_form_suffix = re.sub(r"[^A-Za-z0-9]+", "_", date_session + "_" + date_term)
            with st.form(f"report_period_dates_{date_form_suffix}"):
                closing = st.text_input("Closing date", value=db.setting(closing_key), placeholder="e.g. 12 December 2026")
                resumption = st.text_input("Resumption date", value=db.setting(resumption_key), placeholder="e.g. 11 January 2027")
                save_dates = st.form_submit_button("Save report dates", type="primary")
            if save_dates:
                db.set_setting(closing_key, closing.strip())
                db.set_setting(resumption_key, resumption.strip())
                st.success(f"Dates saved for {date_session} · {date_term}.")
                st.rerun()
        st.markdown("#### Upload report images")
        st.write("Upload the school logo and a scanned principal signature image (PNG or JPG). They will appear on printed A4 reports.")
        col1, col2 = st.columns(2)
        with col1:
            logo = st.file_uploader("School logo", type=["png", "jpg", "jpeg"], key="school_logo_upload")
            if logo and st.button("Save school logo", key="save_logo", type="primary"):
                db.set_setting("logo_image", base64.b64encode(logo.getvalue()).decode("ascii"))
                db.set_setting("logo_image_mime", logo.type or "image/png")
                st.success("School logo uploaded.")
                st.rerun()
            if image_uri("logo_image"):
                st.image(image_uri("logo_image"), width=140, caption="Current logo")
        with col2:
            signature = st.file_uploader("Scanned principal signature", type=["png", "jpg", "jpeg"], key="signature_upload")
            if signature and st.button("Save principal signature", key="save_signature", type="primary"):
                db.set_setting("principal_signature", base64.b64encode(signature.getvalue()).decode("ascii"))
                db.set_setting("principal_signature_mime", signature.type or "image/png")
                st.success("Principal signature uploaded.")
                st.rerun()
            if image_uri("principal_signature"):
                st.image(image_uri("principal_signature"), width=200, caption="Current signature")

    with tab2:
        st.write("Edit score ranges, result remarks and points used for the cumulative 5-point GPA. Keep ranges non-overlapping and cover scores from 0 to 100.")
        grades = grade_rows()
        frame = pd.DataFrame(grades)[["id", "minimum", "maximum", "letter", "remark", "points"]]
        edited = st.data_editor(frame, hide_index=True, use_container_width=True, key="grade_editor",
                                disabled=["id"], num_rows="dynamic",
                                column_config={"id": None, "minimum": st.column_config.NumberColumn("Minimum", min_value=0, max_value=100, step=1),
                                               "maximum": st.column_config.NumberColumn("Maximum", min_value=0, max_value=100, step=1),
                                               "letter": st.column_config.TextColumn("Grade"), "remark": st.column_config.TextColumn("Remark"),
                                               "points": st.column_config.NumberColumn("GPA points", min_value=0, max_value=5, step=0.5)})
        if st.button("Save grade keys", type="primary"):
            try:
                data = []
                for _, row in edited.iterrows():
                    if pd.isna(row.get("letter")) or not str(row.get("letter", "")).strip():
                        continue
                    low, high = float(row["minimum"]), float(row["maximum"])
                    if low < 0 or high > 100 or low > high:
                        raise ValueError("Each range must be between 0 and 100, with minimum no greater than maximum.")
                    data.append((low, high, str(row["letter"]).strip(), str(row["remark"]).strip(), float(row["points"])))
                ascending = sorted(data, key=lambda item: item[0])
                for i in range(1, len(ascending)):
                    if ascending[i][0] <= ascending[i-1][1]:
                        raise ValueError("The grade ranges overlap. Adjust them before saving.")
                if not data:
                    raise ValueError("Keep at least one grade range.")
                with db.connect() as conn:
                    conn.execute("DELETE FROM grades")
                    conn.executemany("INSERT INTO grades(minimum,maximum,letter,remark,points) VALUES (?,?,?,?,?)", data)
                st.success("Grade keys saved.")
                st.rerun()
            except (ValueError, TypeError) as err:
                st.error(str(err))

    with tab3:
        production_ui.backup_controls(user)
        if cloud_store.mode() != "online":
            with st.expander("Recent administrator activity"):
                events = [dict(r) for r in db.rows(
                    "SELECT occurred_at,actor,action,details FROM audit_events ORDER BY id DESC LIMIT 100")]
                if events:
                    st.dataframe(events, hide_index=True, use_container_width=True)
                else:
                    st.caption("No recorded activity yet.")


@st.fragment(run_every="1h")
def local_backup_watch():
    try:
        backup_service.backup_if_due()
    except (ValueError, OSError, sqlite3.Error) as err:
        st.warning(f"Backup needs attention. {err}")



def staff_accounts_page(user: dict):
    st.title("Staff Accounts")
    accounts = [dict(row) for row in db.staff_accounts()]
    teacher_count = sum(row["role"] == "Teacher" for row in accounts)
    st.caption(f"{teacher_count} teacher account(s) · {len(accounts)} total staff account(s)")
    if teacher_count == 0:
        st.info("No teacher accounts have been created yet. Use the form below to add each teacher with a separate school username and password.")
    auth.staff_management_page(user)


def main(user: dict):
    st.sidebar.markdown(f"## 🎓 {APP_TITLE}")
    st.sidebar.caption(db.setting("school_name", "Nobles International School"))
    st.sidebar.caption(f"Built by {DEVELOPER}")
    auth.sidebar_controls(user)
    if user["role"] == "Administrator" and startup_cloud_warning and cloud_store.mode() != "local":
        st.sidebar.warning("Cloud Sync is unavailable. Laptop reports remain available. " + startup_cloud_warning)
    if user["role"] == "Administrator" and cloud_store.mode() != "online":
        with st.sidebar:
            local_backup_watch()
    if user["role"] == "Administrator" and cloud_store.mode() == "local":
        with st.sidebar:
            local_cloud_watch()
        if notice := st.session_state.pop("cloud_sync_notice", None):
            st.success(notice)
    if user["role"] == "Administrator" and cloud_store.mode() == "online":
        pages = ["Dashboard", "School Queries", "Classes & Students", "Subjects", "Score Entry", "Affective & Psychomotor",
                 "Staff Accounts", "Cloud Sync", "School Administration"]
    elif user["role"] == "Administrator":
        pages = [
            "Dashboard", "School Queries", "Classes & Students", "Subjects", "Score Entry", "Affective & Psychomotor",
            "Score Transfers", "Report Sheets", "Academic History & CGPA", "Staff Accounts", "Cloud Sync",
            "School Administration", "Session Transition", "Set Up Another School", "Clear Test Scores", "Settings & Backup",
        ]
    else:
        pages = ["Score Entry", "Affective & Psychomotor"]
    if st.session_state.get("main_navigation") not in pages:
        st.session_state["main_navigation"] = pages[0]
    page = st.sidebar.radio("School office", pages, key="main_navigation")
    st.sidebar.divider()
    if page == "Dashboard":
        if user["role"] == "Administrator":
            if cloud_store.mode() == "online":
                online_dashboard()
            else:
                dashboard()
        else:
            st.error("The dashboard is available to the administrator only.")
    elif page == "School Queries" and user["role"] == "Administrator":
        school_queries_page(user)
    elif page == "Classes & Students":
        if user["role"] == "Administrator" and cloud_store.mode() == "online":
            online_roster_page()
        elif user["role"] == "Administrator":
            classes_students_page()
    elif page == "Subjects":
        if user["role"] == "Administrator" and cloud_store.mode() == "online":
            online_subjects_page()
        elif user["role"] == "Administrator":
            subjects_page()
    elif page == "Score Entry":
        score_entry_page()
    elif page == "Affective & Psychomotor":
        skills_ratings_page()
    elif page == "Score Transfers" and user["role"] == "Administrator":
        score_transfers_page()
    elif page == "Cloud Sync" and user["role"] == "Administrator":
        cloud_sync_page()
    elif page == "Report Sheets":
        if user["role"] == "Administrator":
            report_sheets_page(user)
        else:
            st.error("Report sheets are available to the administrator only.")
    elif page == "Academic History & CGPA":
        if user["role"] == "Administrator":
            academic_history_page()
        else:
            st.error("Academic history and CGPA are available to the administrator only.")
    elif page == "Staff Accounts":
        if user["role"] == "Administrator":
            staff_accounts_page(user)
        else:
            st.error("Staff account management is available to the administrator only.")
    elif page == "School Administration" and user["role"] == "Administrator":
        production_ui.school_administration(user)
    elif page == "Session Transition" and user["role"] == "Administrator" and cloud_store.mode() != "online":
        session_transition_ui.page(user, DEFAULT_SESSION)
    elif page == "Set Up Another School" and user["role"] == "Administrator" and cloud_store.mode() != "online":
        new_school_ui.page()
    elif page == "Clear Test Scores" and user["role"] == "Administrator":
        production_ui.cleanup_page(user, academic_session_options(), TERMS, REPORT_TYPES)
    elif page == "Settings & Backup":
        if user["role"] == "Administrator":
            settings_page(user)
        else:
            st.error("Settings and backups are available to the administrator only.")


main(current_user)
