import unittest

from principal_comments import automatic_principal_comment
from reporting import render_report, render_report_batch


class PrincipalCommentTests(unittest.TestCase):
    def test_waits_for_complete_results(self):
        for status in ("Pending", "Incomplete", "Review"):
            self.assertEqual(automatic_principal_comment(80, status, []), "")
        self.assertEqual(automatic_principal_comment(None, "Pass", []), "")

    def test_uses_performance_and_unique_strongest_subject(self):
        rows = [{"subject": "Mathematics", "adjusted_total": 90},
                {"subject": "English", "adjusted_total": 72}]
        comment = automatic_principal_comment(81, "Pass", rows)
        self.assertIn("excellent", comment.lower())
        self.assertIn("Mathematics", comment)
        rows[1]["adjusted_total"] = 90
        self.assertNotIn("strongest", automatic_principal_comment(90, "Pass", rows))
        self.assertIn("improvement", automatic_principal_comment(30, "Fail", []))

    def test_report_and_batch_escape_comments(self):
        data = {
            "school": {}, "student": {"level": "Junior"}, "details": {"principal_comment": "A & B < C"},
            "report_type": "Term Report", "score_rows": [], "ratings": {}, "grade_keys": [],
        }
        self.assertIn("A &amp; B &lt; C", render_report(data))
        batch = render_report_batch([data, data])
        self.assertEqual(batch.count("A &amp; B &lt; C"), 2)
        self.assertEqual(batch.count('<main class="sheet">'), 2)


if __name__ == "__main__":
    unittest.main()
