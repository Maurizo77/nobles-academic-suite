import os
import pathlib
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import auth
import cloud_bridge
import cloud_store
import database as db
import governance
import published_catalog as publications


class TeacherClassPickerTests(unittest.TestCase):
    def test_all_published_arms_are_listed_without_opening_unassigned_rosters(self):
        from streamlit.testing.v1 import AppTest

        classes = [
            {"id": i, "level": "Junior", "class_name": "JSS 3", "arm": arm}
            for i, arm in enumerate(("A", "B", "C"), 1)
        ]
        access = {"revision": 1, "payload": {"grants": {"7": [
            {"class": {"level": "Junior", "name": "JSS 3", "arm": "B"}, "subjects": []}
        ]}}}
        period = {"key": "catalog_period:test", "revision": 1}
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory, ExitStack() as stack:
            root = pathlib.Path(directory)
            stack.enter_context(patch.multiple(db, DATA_DIR=root, DB_PATH=root / "test.sqlite3"))
            stack.enter_context(patch.dict(os.environ, {"NOBLES_SYNC_MODE": ""}))
            stack.enter_context(patch.object(auth, "require_login", return_value={"id": 7, "role": "Teacher"}))
            stack.enter_context(patch.object(auth, "sidebar_controls"))
            stack.enter_context(patch.multiple(cloud_store, mode=lambda: "online", configure=lambda _: None,
                                               get_revision=lambda _: 1))
            stack.enter_context(patch.multiple(governance, check_binding=lambda: None, require_bound=lambda: access,
                                               require_writable=lambda: access))
            stack.enter_context(patch.object(cloud_bridge, "prepare_online"))
            stack.enter_context(patch.multiple(publications, activate=lambda *args: period, classes=lambda: classes))
            students = stack.enter_context(patch.object(publications, "students", return_value=[]))

            db.init_db()
            app = AppTest.from_file(str(pathlib.Path(__file__).resolve().parents[1] / "app.py"))
            app.secrets = {}
            app.run(timeout=30)
            self.assertFalse(app.exception)
            picker = next(item for item in app.selectbox if item.label == "Class and arm")
            self.assertEqual(len(picker.options), 3)
            self.assertEqual(picker.value, 2)
            self.assertIn("Not assigned", picker.options[0])
            students.assert_called_with(2)
            students.reset_mock()

            picker.select(1).run(timeout=30)
            self.assertFalse(app.exception)
            self.assertTrue(any("not assigned" in item.value for item in app.info))
            students.assert_not_called()


if __name__ == "__main__":
    unittest.main()
