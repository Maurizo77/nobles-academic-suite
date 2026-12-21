import os
import pathlib
import tempfile
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import auth
import backup_service
import database as db
import local_vault


class TransitionUITests(unittest.TestCase):
    def test_application_sign_in_shows_one_welcome(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            root = pathlib.Path(folder)
            with patch.multiple(db, DATA_DIR=root, DB_PATH=root / "test.sqlite3"), \
                 patch.object(local_vault, "read_connection", return_value=None), \
                 patch.dict(os.environ, {"NOBLES_SYNC_MODE": "", "NOBLES_IGNORE_HOST_SECRETS": "1"}):
                db.init_db()
                db.run("INSERT INTO staff_accounts(username,display_name,password_hash,role) "
                       "VALUES ('sampleadmin','Sample','test-hash','Administrator')")
                app = AppTest.from_file(str(pathlib.Path(__file__).resolve().parents[1] / "app.py"))
                app.secrets = {}
                app.run(timeout=30)
                self.assertFalse(app.exception)
                self.assertEqual(len([m for m in app.markdown if "School reporting made simpler" in m.value]), 1)
                self.assertEqual(len([t for t in app.title if t.value == "Nobles Academic Suite"]), 1)
                self.assertTrue({"Administrator", "Teacher", "Sign in"} <= {b.label for b in app.button})

    def test_admin_can_review_and_apply_with_sample_data(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            root = pathlib.Path(folder)
            with patch.multiple(db, DATA_DIR=root, DB_PATH=root / "test.sqlite3"), \
                 patch.object(backup_service, "BACKUP_DIR", root / "backups"), \
                 patch.object(local_vault, "read_connection", return_value=None), \
                 patch.object(auth, "require_login", return_value={"role": "Administrator", "username": "admin"}), \
                 patch.object(auth, "sidebar_controls"), \
                 patch.dict(os.environ, {"NOBLES_SYNC_MODE": "", "NOBLES_IGNORE_HOST_SECRETS": "1"}):
                db.init_db()
                for name in ("JSS 1", "JSS 2"):
                    db.run("INSERT INTO classes(level,class_name,arm) VALUES ('Junior',?,'A')", (name,))
                db.run("INSERT INTO students(class_id,admission_no,name) VALUES (1,'001','Ada Example')")
                app = AppTest.from_file(str(pathlib.Path(__file__).resolve().parents[1] / "app.py"))
                app.secrets = {}
                app.session_state["main_navigation"] = "Session Transition"
                app.run(timeout=30)
                self.assertFalse(app.exception)
                self.assertTrue(any(t.value == "Session Transition" for t in app.title))
                next(c for c in app.checkbox if "confirm" in c.label).check()
                next(t for t in app.text_input if "Type TRANSITION" in t.label).set_value("TRANSITION")
                app.run(timeout=30)
                next(b for b in app.button if b.label == "Back up and apply transition").click().run(timeout=30)
                self.assertFalse(app.exception)
                self.assertEqual(db.one("SELECT class_id FROM students WHERE id=1")[0], 2)
                self.assertEqual(db.one("SELECT COUNT(*) FROM session_transitions")[0], 1)
                app.session_state["main_navigation"] = "Set Up Another School"
                app.run(timeout=30)
                self.assertFalse(app.exception)
                self.assertTrue(any(t.value == "Set Up Another School" for t in app.title))


if __name__ == "__main__":
    unittest.main()
