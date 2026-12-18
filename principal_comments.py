"""Generate a principal's comment from the results shown on the report."""


def automatic_principal_comment(average, status, score_rows):
    """Return a comment only when all recorded assessments have been checked."""
    if average is None or status not in {"Pass", "Fail"}:
        return ""

    if average >= 95:
        opening, advice = "An exceptional performance this term.", "Keep aiming for excellence."
    elif average >= 85:
        opening, advice = "An outstanding performance this term.", "Keep up the excellent work."
    elif average >= 75:
        opening, advice = "An excellent performance this term.", "Continue to build on this achievement."
    elif average >= 70:
        opening, advice = "A very good performance this term.", "Keep working steadily towards excellence."
    elif average >= 60:
        opening, advice = "A good performance this term.", "Keep working towards even better results."
    elif average >= 50:
        opening, advice = "A fair performance this term.", "More consistent practice will help improve your results."
    else:
        opening, advice = "This term's results need improvement.", "Review the difficult topics and seek help where needed."

    ranked = sorted(
        ((float(row["adjusted_total"]), str(row["subject"])) for row in score_rows
         if row.get("adjusted_total") is not None and row.get("subject")),
        reverse=True,
    )
    if len(ranked) > 1 and ranked[0][0] >= 75 and ranked[0][0] > ranked[1][0]:
        return f"{opening} The strongest result was in {ranked[0][1]}. {advice}"
    return f"{opening} {advice}"
