import pathlib
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import backup_service
import cloud_store
import database as db
import governance
import session_transition as transition


class TransitionTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        temp = self.stack.enter_context(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))
        self.root = pathlib.Path(temp)
        self.stack.enter_context(patch.multiple(db, DATA_DIR=self.root, DB_PATH=self.root / "test.sqlite3"))
        self.stack.enter_context(patch.object(backup_service, "BACKUP_DIR", self.root / "backups"))
        self.stack.enter_context(patch.object(cloud_store, "mode", return_value=""))
        db.init_db()
        for level, name in (("Junior", "JSS 1"), ("Junior", "JSS 2"), ("Senior", "SSS 3")):
            db.run("INSERT INTO classes(level,class_name,arm) VALUES (?,?,?)", (level, name, "A"))
        for cid, number, name in ((1, "001", "Ada"), (2, "001", "Ben"), (3, "003", "Cora"), (1, "004", "Dan")):
            db.run("INSERT INTO students(class_id,admission_no,name) VALUES (?,?,?)", (cid, number, name))
        db.run("INSERT INTO reports(student_id,session,term,report_type,class_id_snapshot,class_level_snapshot,"
               "class_name_snapshot,class_arm_snapshot) VALUES (1,'2026/2027','Third Term','Term Report',1,'Junior','JSS 1','A')")
        self.user = {"username": "test-admin", "role": "Administrator"}
        self.actions = {1: "class:2", 2: "repeat", 3: "graduate"}

    def test_move_chain_preserves_history_and_backup(self):
        # The occupant of class 2 moves away, so the same admission number can move in.
        actions = {1: "class:2", 2: "class:1", 3: "graduate"}
        plan = transition.make_plan("2026/2027", "2027/2028", actions, {4: "repeat"})
        self.assertFalse(plan["errors"])
        backup, counts = transition.apply_transition("2026/2027", "2027/2028", actions, {4: "repeat"}, plan["digest"], self.user)
        self.assertTrue(backup.exists())
        self.assertEqual(counts, {"move": 2, "graduate": 1, "repeat": 1})
        self.assertEqual(db.one("SELECT class_id FROM students WHERE id=1")[0], 2)
        self.assertEqual(db.one("SELECT class_id FROM students WHERE id=2")[0], 1)
        self.assertEqual(db.one("SELECT active FROM students WHERE id=3")[0], 0)
        self.assertEqual(tuple(db.one("SELECT class_id_snapshot,class_name_snapshot FROM reports")), (1, "JSS 1"))
        self.assertEqual(db.one("SELECT COUNT(*) FROM session_transition_items")[0], 4)
        with self.assertRaisesRegex(ValueError, "already"):
            transition.make_plan("2026/2027", "2027/2028", actions, {})
        with self.assertRaisesRegex(ValueError, "last completed"):
            transition.make_plan("2029/2030", "2030/2031", actions, {})

    def test_collision_stale_preview_and_permission_are_blocked(self):
        plan = transition.make_plan("2026/2027", "2027/2028", self.actions, {})
        self.assertTrue(any("duplicate" in e for e in plan["errors"]))
        actions = {1: "repeat", 2: "repeat", 3: "graduate"}
        plan = transition.make_plan("2026/2027", "2027/2028", actions, {})
        with self.assertRaisesRegex(ValueError, "administrator"):
            transition.apply_transition("2026/2027", "2027/2028", actions, {}, plan["digest"], {"role": "Teacher"})
        db.run("UPDATE students SET name='Changed' WHERE id=1")
        with self.assertRaisesRegex(ValueError, "changed"):
            transition.apply_transition("2026/2027", "2027/2028", actions, {}, plan["digest"], self.user)
        self.assertEqual(db.one("SELECT COUNT(*) FROM session_transitions")[0], 0)

    def test_cloud_requires_pause_withdrawal_and_receipts(self):
        with patch.object(cloud_store, "mode", return_value="local"), \
             patch.object(governance, "require_bound", return_value={"payload": {"maintenance": False}}):
            with self.assertRaisesRegex(ValueError, "Pause"):
                transition.check_cloud_ready()
        with patch.object(cloud_store, "mode", return_value="local"), \
             patch.object(governance, "require_bound", return_value={"payload": {"maintenance": True}}), \
             patch.object(cloud_store, "list_documents", return_value=[{}]):
            with self.assertRaisesRegex(ValueError, "Remove all"):
                transition.check_cloud_ready()
        with patch.object(cloud_store, "mode", return_value="local"), \
             patch.object(governance, "require_bound", return_value={"payload": {"maintenance": True}}), \
             patch.object(cloud_store, "list_documents", side_effect=[[], [{}]]):
            with self.assertRaisesRegex(ValueError, "pending"):
                transition.check_cloud_ready()
        with patch.object(cloud_store, "mode", return_value=""):
            db.set_setting("_school_id", "previously-linked")
            with self.assertRaisesRegex(ValueError, "Reconnect"):
                transition.check_cloud_ready()

    def test_suggestions_and_session_validation(self):
        classes, _, _ = transition.roster()
        self.assertEqual(transition.suggest_action(classes[0], classes), "class:2")
        self.assertEqual(transition.suggest_action(classes[2], classes), "graduate")
        with self.assertRaises(ValueError):
            transition.make_plan("2026/2027", "2028/2029", {}, {})
        with self.assertRaises(ValueError):
            transition.session_year("2026/2028")

    def test_existing_new_session_reports_block_transition(self):
        db.run("INSERT INTO reports(student_id,session,term,report_type) VALUES (1,'2027/2028','First Term','Term Report')")
        with self.assertRaisesRegex(ValueError, "already has reports"):
            transition.make_plan("2026/2027", "2027/2028", self.actions, {})


if __name__ == "__main__":
    unittest.main()
