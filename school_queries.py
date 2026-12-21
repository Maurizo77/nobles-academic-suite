"""Administrator views of the active school roster and published periods."""

from collections import Counter

import pandas as pd
import streamlit as st

import database as db


def sex_group(value):
    value = str(value or "").strip().casefold()
    if value in {"f", "female"}:
        return "Female"
    if value in {"m", "male"}:
        return "Male"
    return "Not recorded"


def local_roster():
    """Read the current active roster from the laptop in two queries."""
    classes = [dict(row) for row in db.rows(
        "SELECT id,level,class_name,arm,class_teacher FROM classes WHERE active=1 "
        "ORDER BY level,class_name,arm")]
    students = [dict(row) for row in db.rows(
        "SELECT s.class_id,s.admission_no,s.name,s.sex FROM students s "
        "JOIN classes c ON c.id=s.class_id WHERE s.active=1 AND c.active=1 "
        "ORDER BY s.name COLLATE NOCASE,s.admission_no COLLATE NOCASE")]
    by_class = {}
    for student in students:
        by_class.setdefault(student["class_id"], []).append(student)
    return make_roster(classes, lambda class_id: by_class.get(class_id, []))


def make_roster(classes, students_for_class):
    """Build a consistent roster from either the laptop or a published period."""
    roster = []
    for cls in classes:
        students = sorted(students_for_class(cls["id"]),
                          key=lambda s: (str(s.get("name") or "").casefold(),
                                         str(s.get("admission_no") or "").casefold()))
        for number, student in enumerate(students, 1):
            roster.append({
                "class_id": cls["id"], "level": cls["level"], "class_name": cls["class_name"],
                "arm": cls.get("arm") or "", "teacher": cls.get("class_teacher") or "",
                "roster_number": number, "admission_no": student.get("admission_no") or "",
                "name": student.get("name") or "", "sex": sex_group(student.get("sex")),
            })
    return classes, roster


def population(roster):
    counts = Counter(student["sex"] for student in roster)
    return {"Total": len(roster), "Female": counts["Female"], "Male": counts["Male"],
            "Not recorded": counts["Not recorded"]}


def class_breakdown(classes, roster):
    grouped = {}
    for student in roster:
        grouped.setdefault(student["class_id"], []).append(student)
    return [{"Level": cls["level"], "Class": cls["class_name"], "Arm": cls.get("arm") or "",
             "Class teacher": cls.get("class_teacher") or "Not assigned",
             **population(grouped.get(cls["id"], []))} for cls in classes]


def render(user, classes, roster):
    if user.get("role") != "Administrator":
        st.error("School queries are available to administrators only.")
        return
    st.subheader("School population")
    counts = population(roster)
    for column, (label, value) in zip(st.columns(2) + st.columns(2), counts.items()):
        column.metric(label + " students" if label != "Not recorded" else "Sex not recorded", value)
    st.caption("These are active roster counts. Daily presence cannot be calculated from the roster alone.")

    st.subheader("Filter classes and arms")
    levels = sorted({c["level"] for c in classes}, key=str.casefold)
    level = st.selectbox("Education level", [None, *levels],
                         format_func=lambda value: value or "All levels", key="query_level")
    level_classes = [c for c in classes if level is None or c["level"] == level]
    names = sorted({c["class_name"] for c in level_classes}, key=str.casefold)
    # Reset dependent selections when an earlier filter removes their options.
    if st.session_state.get("query_class") not in [None, *names]:
        st.session_state["query_class"] = None
    name = st.selectbox("Class", [None, *names], format_func=lambda value: value or "All classes",
                        key="query_class")
    named_classes = [c for c in level_classes if name is None or c["class_name"] == name]
    arms = sorted({c.get("arm") or "" for c in named_classes}, key=str.casefold)
    arm_options = [None, *arms]
    if st.session_state.get("query_arm") not in arm_options:
        st.session_state["query_arm"] = None
    arm = st.selectbox("Arm", arm_options,
                       format_func=lambda value: "All arms" if value is None else value or "No arm", key="query_arm")
    arm_classes = [c for c in named_classes if arm is None or (c.get("arm") or "") == arm]
    teachers = sorted({c.get("class_teacher") or "" for c in arm_classes}, key=str.casefold)
    teacher_options = [None, *teachers]
    if st.session_state.get("query_teacher") not in teacher_options:
        st.session_state["query_teacher"] = None
    teacher = st.selectbox("Class teacher", teacher_options,
                           format_func=lambda value: "All teachers" if value is None else value or "Not assigned",
                           key="query_teacher")
    selected = [c for c in arm_classes if teacher is None or (c.get("class_teacher") or "") == teacher]
    selected_ids = {c["id"] for c in selected}
    filtered = [s for s in roster if s["class_id"] in selected_ids]

    st.subheader("Class and arm breakdown")
    st.caption(f"{len(selected)} class arm(s) · {len(filtered)} student(s) in the selected classes")
    if selected:
        st.dataframe(pd.DataFrame(class_breakdown(selected, filtered)), hide_index=True, width="stretch")
    else:
        st.info("No classes match these filters.")

    st.subheader("Student roster search")
    search = st.text_input("Search name, admission number or class teacher", key="query_search").strip().casefold()
    sex = st.selectbox("Student sex", ["All", "Female", "Male", "Not recorded"], key="query_sex")
    matches = [s for s in filtered if (sex == "All" or s["sex"] == sex) and
               (not search or any(search in str(s[field]).casefold()
                                  for field in ("name", "admission_no", "teacher", "class_name", "arm")))]
    st.caption(f"{len(matches)} matching student(s)")
    if matches:
        frame = pd.DataFrame([{"Roster No.": s["roster_number"], "Student": s["name"],
                               "Admission No.": s["admission_no"], "Sex": s["sex"], "Level": s["level"],
                               "Class": s["class_name"], "Arm": s["arm"],
                               "Class teacher": s["teacher"] or "Not assigned"} for s in matches])
        st.dataframe(frame, hide_index=True, width="stretch")
    else:
        st.info("No students match this search.")
