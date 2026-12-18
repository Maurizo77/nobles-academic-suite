import copy
import gc
import json
import pathlib
import tempfile
import unittest
from unittest.mock import patch

import database as db
import score_transfer as transfer
from assessment_rules import moderate_class_scores, validate_scores


class ScoreTransferTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.path_patch = patch.multiple(db, DATA_DIR=self.root, DB_PATH=self.root / "source.sqlite3")
        self.path_patch.start()
        self.addCleanup(self.path_patch.stop)
        db.init_db()
        self.source_class, self.source_students, self.subject = self.make_class()
        db.save_score_batch(self.source_class, self.subject, "2026/2027", "First Term", "Term Report",
                            [(self.source_students[0], 25, None, 55), (self.source_students[1], 20, None, 35)])
        rid = db.one("SELECT id FROM reports WHERE student_id=?", (self.source_students[0],))[0]
        db.run("INSERT INTO ratings(report_id,domain,trait,rating) VALUES (?,?,?,?)", (rid, "Affective", "Initiative", 4))
        self.payload = transfer.export_class(self.source_class, "2026/2027", "First Term", "Term Report")
        db.DB_PATH = self.root / "target.sqlite3"
        db.init_db()
        db.run("INSERT INTO classes(level,class_name,arm) VALUES ('Senior','SS 1','Other')")
        db.run("UPDATE subjects SET id=id+1000")
        self.target_class, self.target_students, self.target_subject = self.make_class(reverse=True)

    def tearDown(self):
        gc.collect()

    @staticmethod
    def make_class(reverse=False):
        db.run("INSERT INTO classes(level,class_name,arm,class_teacher) VALUES ('Junior','JSS 1','Star','Teacher')")
        cid = db.one("SELECT id FROM classes WHERE class_name='JSS 1'")[0]
        names = [("0001", "Ada Example"), ("0002", "Ben Example")]
        for admission, name in reversed(names) if reverse else names:
            db.run("INSERT INTO students(class_id,admission_no,name) VALUES (?,?,?)", (cid, admission, name))
        ids = [db.one("SELECT id FROM students WHERE class_id=? AND admission_no=?", (cid, admission))[0] for admission, _ in names]
        subject = db.one("SELECT id FROM subjects WHERE level='Junior' AND name='Mathematics'")[0]
        return cid, ids, subject

    def test_round_trip_matches_admission_not_database_id_or_order(self):
        payload = transfer.read_transfer(json.dumps(self.payload).encode())
        preview = transfer.import_class(payload)
        self.assertEqual((preview["students"], preview["scores"], preview["ratings"]), (2, 2, 1))
        self.assertEqual(db.one("SELECT COUNT(*) FROM scores")[0], 0)
        transfer.import_class(payload, apply=True)
        row = db.one("SELECT sc.first_score,sc.exam_score FROM scores sc JOIN reports r ON r.id=sc.report_id WHERE r.student_id=? AND sc.subject_id=?",
                     (self.target_students[0], self.target_subject))
        self.assertEqual(tuple(row), (25, 55))
        self.assertEqual(db.one("SELECT rating FROM ratings")[0], 4)
        self.assertEqual(transfer.import_class(payload)["conflicts"], 0)

    def test_conflicts_require_explicit_replacement_and_blank_does_not_erase(self):
        transfer.import_class(self.payload, apply=True)
        changed = copy.deepcopy(self.payload)
        changed["students"][0]["scores"][0].update(first=27, exam=None)
        self.assertEqual(transfer.import_class(changed)["conflicts"], 1)
        with self.assertRaises(ValueError):
            transfer.import_class(changed, apply=True)
        transfer.import_class(changed, apply=True, replace=True)
        row = db.one("SELECT first_score,exam_score FROM scores sc JOIN reports r ON r.id=sc.report_id WHERE r.student_id=?", (self.target_students[0],))
        self.assertEqual(tuple(row), (27, 55))

    def test_invalid_file_rolls_back_all_rows(self):
        for change in (lambda p: p["students"][1].update(name="Wrong name"),
                       lambda p: p["students"][1]["scores"][0].update(exam=71),
                       lambda p: p["students"].append(p["students"][0]),
                       lambda p: p.update(school="Another school")):
            payload = copy.deepcopy(self.payload)
            change(payload)
            with self.assertRaises(ValueError):
                transfer.import_class(payload, apply=True)
            self.assertEqual(db.one("SELECT COUNT(*) FROM scores")[0], 0)

    def test_midterm_limits_and_nonfinite_marks(self):
        validate_scores("Mid-term Report", 50, 50, None)
        for args in ((51, 0, None), (20, None, 50), (float("nan"), 0, None), (True, 0, None)):
            with self.assertRaises(ValueError):
                validate_scores("Mid-term Report", *args)
        with self.assertRaises(ValueError):
            db.save_score_batch(self.target_class, self.target_subject, "2026/2027", "First Term", "Term Report",
                                [(self.target_students[0], 31, None, 40)])
        self.assertEqual(db.one("SELECT COUNT(*) FROM scores")[0], 0)

    def test_midterm_import_and_benchmark_rules(self):
        payload = copy.deepcopy(self.payload)
        payload["report_type"] = "Mid-term Report"
        for student in payload["students"]:
            student["scores"][0].update(first=20, second=35, exam=None)
        transfer.import_class(payload, apply=True)
        self.assertEqual(db.one("SELECT COUNT(*) FROM reports WHERE report_type='Mid-term Report'")[0], 2)
        self.assertEqual(moderate_class_scores({1: 55, 2: 74, 3: None}, "Junior"), {1: 70, 2: 75.5})
        self.assertEqual(moderate_class_scores({1: 50, 2: 75}, "Senior"), {1: 60, 2: 76})


if __name__ == "__main__":
    unittest.main()
