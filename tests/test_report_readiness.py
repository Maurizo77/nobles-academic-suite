import sqlite3
import unittest

from assessment_rules import DOMAIN_TRAITS
from report_readiness import class_report_readiness


class ClassReadinessTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript("""
            CREATE TABLE reports(id INTEGER PRIMARY KEY, student_id INTEGER,
                class_id_snapshot INTEGER, session TEXT, term TEXT, report_type TEXT,
                days_present INTEGER, days_open INTEGER);
            CREATE TABLE scores(report_id INTEGER, subject_id INTEGER,
                first_score REAL, second_score REAL, exam_score REAL);
            CREATE TABLE ratings(report_id INTEGER, domain TEXT, trait TEXT, rating INTEGER);
            INSERT INTO reports VALUES
                (1,1,10,'2026/2027','First Term','Term Report',20,21),
                (2,2,10,'2026/2027','First Term','Term Report',22,21),
                (3,3,11,'2026/2027','First Term','Term Report',20,21),
                (4,3,10,'2026/2027','First Term','Mid-term Report',9,10);
            INSERT INTO scores VALUES
                (1,1,0,NULL,0), (1,2,NULL,NULL,NULL),
                (2,1,20,NULL,NULL), (3,1,25,NULL,60), (4,1,15,20,NULL);
        """)
        for domain, traits in DOMAIN_TRAITS.items():
            self.conn.executemany("INSERT INTO ratings VALUES (1,?,?,4)",
                                  [(domain, trait) for trait in traits])
        self.conn.execute("INSERT INTO ratings VALUES (2,'Affective','Initiative',0)")

    def test_counts_only_recorded_scores_and_checks_attendance_and_ratings(self):
        before = self.conn.total_changes
        first, second, third = class_report_readiness(
            self.conn, [1, 2, 3], 10, "2026/2027", "First Term", "Term Report")
        self.assertTrue(first["ready_for_review"])
        self.assertEqual((first["recorded_subjects"], first["complete_subjects"]), (1, 1))
        self.assertEqual((second["recorded_subjects"], second["complete_subjects"]), (1, 0))
        self.assertFalse(second["attendance_complete"])
        self.assertEqual(second["Affective"], 0)
        self.assertFalse(third["scores_complete"])
        self.assertEqual(self.conn.total_changes, before)

    def test_midterm_uses_both_tests_and_respects_period_and_class(self):
        check, = class_report_readiness(self.conn, [3], 10, "2026/2027", "First Term", "Mid-term Report")
        self.assertTrue(check["scores_complete"])
        self.assertTrue(check["attendance_complete"])
        other, = class_report_readiness(self.conn, [3], 10, "2026/2027", "Second Term", "Mid-term Report")
        self.assertFalse(other["scores_complete"])
        with self.assertRaises(ValueError):
            class_report_readiness(self.conn, [], 10, "2026/2027", "First Term", "Other")


if __name__ == "__main__":
    unittest.main()
