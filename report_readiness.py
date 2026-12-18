"""Read-only class report preparation checks."""

from assessment_rules import DOMAIN_TRAITS


def class_report_readiness(conn, student_ids, class_id, session, term, report_type):
    """Summarize saved entries for each student in roster order.

    Only recorded subjects are counted. A subject that has never been entered
    cannot be identified as missing without a student subject allocation.
    """
    if report_type == "Mid-term Report":
        fields = ("first_score", "second_score")
    elif report_type == "Term Report":
        fields = ("first_score", "exam_score")
    else:
        raise ValueError("Choose a valid report type.")

    student_ids = list(student_ids)
    checks = {
        sid: {"student_id": sid, "recorded_subjects": 0, "complete_subjects": 0,
              "Affective": 0, "Psychomotor": 0, "attendance_complete": False}
        for sid in student_ids
    }
    context = (class_id, session, term, report_type)
    for row in conn.execute(
        "SELECT student_id,days_present,days_open FROM reports "
        "WHERE class_id_snapshot=? AND session=? AND term=? AND report_type=?", context
    ):
        if row["student_id"] not in checks:
            continue
        present, opened = row["days_present"], row["days_open"]
        checks[row["student_id"]]["attendance_complete"] = (
            present is not None and opened is not None and 0 <= present <= opened
        )

    for row in conn.execute(
        "SELECT r.student_id,sc.first_score,sc.second_score,sc.exam_score "
        "FROM reports r JOIN scores sc ON sc.report_id=r.id "
        "WHERE r.class_id_snapshot=? AND r.session=? AND r.term=? AND r.report_type=?", context
    ):
        check = checks.get(row["student_id"])
        if check is None:
            continue
        marks = [row[field] for field in fields]
        if any(mark is not None for mark in marks):
            check["recorded_subjects"] += 1
            if all(mark is not None for mark in marks):
                check["complete_subjects"] += 1

    for row in conn.execute(
        "SELECT r.student_id,ra.domain,ra.trait,ra.rating "
        "FROM reports r JOIN ratings ra ON ra.report_id=r.id "
        "WHERE r.class_id_snapshot=? AND r.session=? AND r.term=? AND r.report_type=?", context
    ):
        check = checks.get(row["student_id"])
        domain, trait, rating = row["domain"], row["trait"], row["rating"]
        if check is not None and trait in DOMAIN_TRAITS.get(domain, ()) and rating in (1, 2, 3, 4, 5):
            check[domain] += 1

    for check in checks.values():
        check["scores_complete"] = (
            check["recorded_subjects"] > 0
            and check["complete_subjects"] == check["recorded_subjects"]
        )
        check["ratings_complete"] = all(
            check[domain] == len(traits) for domain, traits in DOMAIN_TRAITS.items()
        )
        check["ready_for_review"] = (
            check["scores_complete"] and check["ratings_complete"] and check["attendance_complete"]
        )
    return [checks[sid] for sid in student_ids]
