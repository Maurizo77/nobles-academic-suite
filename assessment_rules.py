"""Shared assessment limits and report rating fields."""

import math
from decimal import Decimal, ROUND_HALF_UP


AFFECTIVE_TRAITS = [
    "Attendance in Class", "Initiative", "Honesty", "Organisational Ability", "Neatness",
    "Politeness", "Spirit of Cooperation", "Perseverance", "Sociability",
    "Sense of Responsibility", "Self Control", "Punctuality", "Leadership Role",
    "Obedience", "Creativity",
]
PSYCHOMOTOR_TRAITS = [
    "Indoor Games", "Outdoor Games", "Handling of Tools", "Handwriting",
    "Communication Skills", "Painting and Drawing", "Entertainment Skills",
]
DOMAIN_TRAITS = {"Affective": AFFECTIVE_TRAITS, "Psychomotor": PSYCHOMOTOR_TRAITS}


def validate_scores(report_type, first, second, exam):
    """Validate raw marks before saving or importing. Blank marks remain editable."""
    if report_type == "Term Report":
        limits = (("CAT", first, 30), ("Exams", exam, 70))
        unused = second
    elif report_type == "Mid-term Report":
        limits = (("Test 1", first, 50), ("Test 2", second, 50))
        unused = exam
    else:
        raise ValueError("Choose a valid report type.")
    if unused is not None:
        raise ValueError("This report type contains an unexpected assessment mark.")
    for label, value, maximum in limits:
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, (int, float))
            or not 0 <= value <= maximum or not math.isfinite(value)
        ):
            raise ValueError(f"{label} must be a number from 0 to {maximum}.")


def complete_total(score, report_type):
    if score is None:
        return None
    parts = (score.get("first_score"), score.get("second_score" if report_type == "Mid-term Report" else "exam_score"))
    if any(part is None for part in parts):
        return None
    return float(sum(Decimal(str(part)) for part in parts))


def moderate_class_scores(raw_scores, level):
    """Apply the benchmark rule and round final subject totals to whole marks."""
    complete = {int(student_id): Decimal(str(score)) for student_id, score in raw_scores.items() if score is not None}
    if not complete:
        return {}
    benchmark = Decimal(70 if level == "Junior" else 60)
    lowest = min(complete.values())
    gap = max(Decimal(0), benchmark - lowest)
    increment = gap / 10
    adjusted = {}
    for student_id, raw in complete.items():
        if raw == lowest and gap > 0:
            value = benchmark
        elif gap > 0:
            value = max(benchmark, raw + increment)
        else:
            value = raw
        adjusted[student_id] = int(min(Decimal(100), value).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    return adjusted
