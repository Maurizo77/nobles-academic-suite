import os
import pathlib
import tempfile
import unittest
from importlib.util import find_spec
from unittest.mock import patch

import database as db


@unittest.skipIf(find_spec("streamlit") is None, "Streamlit is not installed")
class ClassReadinessUITests(unittest.TestCase):
    def test_report_page_shows_class_checklist_with_synthetic_roster(self):
        from streamlit.testing.v1 import AppTest
        import auth
        import local_vault

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            root = pathlib.Path(directory)
            with patch.multiple(db, DATA_DIR=root, DB_PATH=root / "test.sqlite3"), \
                 patch.object(local_vault, "read_connection", return_value=None), \
                 patch.object(auth, "require_login", return_value={"role": "Administrator"}), \
                 patch.object(auth, "sidebar_controls"), \
                 patch.dict(os.environ, {"NOBLES_SYNC_MODE": ""}):
                db.init_db()
                db.run("INSERT INTO classes(level,class_name,arm) VALUES ('Junior','JSS 1','A')")
                class_id = db.one("SELECT id FROM classes")[0]
                db.run("INSERT INTO students(class_id,admission_no,name) VALUES (?,?,?)",
                       (class_id, "TEST-01", "Sample Student"))
                app = AppTest.from_string(
                    'import streamlit as st\nst.session_state["main_navigation"] = "Report Sheets"\nimport app'
                )
                app.secrets = {}
                app.run(timeout=30)
                self.assertFalse(app.exception)
                self.assertIn("Class report preparation", [item.label for item in app.expander])
                self.assertEqual([item.value for item in app.metric], ["0/1", "0/1", "0/1", "0/1"])
                self.assertEqual(app.dataframe[0].value.iloc[0]["Review"], "Needs entries")


if __name__ == "__main__":
    unittest.main()
