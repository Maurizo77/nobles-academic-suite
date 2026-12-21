"""Administrator controls for reviewing and applying a year-end transition."""

import sqlite3

import streamlit as st

import database as db
import session_transition as transition


def page(user, default_session):
    st.title("Session Transition")
    st.write("Promote students, keep repeaters in their class and archive graduates. Past reports and CGPA history stay with each student.")
    if notice := st.session_state.pop("transition_notice", None):
        st.success(notice)
    if next_source := st.session_state.pop("transition_next_source", None):
        st.session_state["transition_source"] = next_source
    with db.connect() as conn:
        history = [dict(r) for r in conn.execute("SELECT * FROM session_transitions ORDER BY id DESC")]
    if history:
        with st.expander("Completed transitions"):
            st.dataframe([{k: h[k] for k in ("source_session", "target_session", "created_at", "actor")}
                          for h in history], hide_index=True)
    classes, students, _ = transition.roster()
    active_classes = [c for c in classes if c["active"]]
    active_students = [s for s in students if s["active"]]
    if not active_classes or not active_students:
        st.info("Add active classes and students before preparing a transition.")
        return
    if "transition_source" not in st.session_state:
        st.session_state["transition_source"] = history[0]["target_session"] if history else default_session
    source = st.text_input("Current academic session", key="transition_source")
    try:
        target = f"{transition.session_year(source) + 1}/{transition.session_year(source) + 2}"
    except ValueError as err:
        st.warning(str(err))
        return
    st.caption(f"New academic session · {target}")
    st.info("Before applying, receive all teacher submissions, pause academic entry and remove published periods in Cloud Sync. Review the suggested destinations carefully.")
    by_class = {c["id"]: c for c in classes}
    by_student = {s["id"]: s for s in active_students}
    counts = {}
    for student in active_students:
        counts[student["class_id"]] = counts.get(student["class_id"], 0) + 1
    options = ["review", "repeat", "graduate", "archive"] + [f'class:{c["id"]}' for c in active_classes]

    def action_label(value):
        labels = {"review": "Choose a decision", "repeat": "Repeat current class",
                  "graduate": "Graduate and archive", "archive": "Archive / left school"}
        return labels.get(value) or "Move to " + transition.class_label(by_class[int(value.split(":")[1])])

    st.subheader("Class and arm decisions")
    class_actions = {}
    with st.expander("Review each class and arm", expanded=True):
        for cls in active_classes:
            if not counts.get(cls["id"]):
                continue
            suggestion = transition.suggest_action(cls, active_classes)
            class_actions[cls["id"]] = st.selectbox(
                f'{transition.class_label(cls)} · {counts[cls["id"]]} students',
                options, index=options.index(suggestion), format_func=action_label,
                key=f'transition_class_{source}_{cls["id"]}')
    st.subheader("Individual exceptions")
    st.caption("Use this for repeaters, transfers or students moving to a different arm.")
    def student_label(student_id):
        student = by_student[student_id]
        return f'{student["name"]} · {student["admission_no"]} · {transition.class_label(by_class[student["class_id"]])}'
    selected = st.multiselect("Students with a different decision", list(by_student), format_func=student_label,
                              key=f"transition_exceptions_{source}")
    overrides = {}
    for student_id in selected:
        choices = ["use_class"] + options
        chosen = st.selectbox(student_label(student_id), choices,
                              format_func=lambda a: "Use class decision" if a == "use_class" else action_label(a),
                              key=f"transition_student_{source}_{student_id}")
        if chosen != "use_class":
            overrides[student_id] = chosen
    try:
        plan = transition.make_plan(source, target, class_actions, overrides)
    except ValueError as err:
        st.warning(str(err))
        return
    st.subheader("Review before applying")
    st.write(" · ".join(f"{plan['counts'].get(k, 0)} {label}" for k, label in
                       (("move", "moving"), ("repeat", "repeating"), ("graduate", "graduating"), ("archive", "archiving"))))
    with st.expander("View student-by-student preview"):
        rows = []
        for item in plan["items"]:
            student = plan["students"][item["student_id"]]
            rows.append({"Student": student["name"], "Admission no.": student["admission_no"],
                         "Current class": transition.class_label(by_class[item["from_class_id"]]),
                         "Decision": item["action"].title(),
                         "Destination": transition.class_label(by_class[item["to_class_id"]]) if item["to_class_id"] else "Archive"})
        st.dataframe(sorted(rows, key=lambda r: (r["Current class"], r["Student"].casefold())), hide_index=True)
    for error in plan["errors"]:
        st.error(error)
    if plan["errors"]:
        return
    digest = plan["digest"]
    confirmed = st.checkbox(f"I confirm this is the current {source} roster and have reviewed the decisions.",
                            key=f"transition_confirm_{digest}")
    typed = st.text_input("Type TRANSITION to apply", key=f"transition_type_{digest}")
    if st.button("Back up and apply transition", type="primary", disabled=not confirmed or typed != "TRANSITION"):
        try:
            backup, counts = transition.apply_transition(source, target, class_actions, overrides, digest, user)
            st.session_state["transition_notice"] = f"Transition to {target} completed. Backup saved to {backup}."
            st.session_state["transition_next_source"] = target
            st.rerun()
        except (ValueError, OSError, sqlite3.Error) as err:
            st.error(f"Transition was not applied. {err}")
