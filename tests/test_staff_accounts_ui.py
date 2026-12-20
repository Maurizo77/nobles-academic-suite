import pathlib
import tempfile
import unittest
from importlib.util import find_spec
from unittest.mock import patch

import database as db


@unittest.skipIf(find_spec("streamlit") is None, "Streamlit is not installed")
class StaffAccountFormTests(unittest.TestCase):
    def test_create_batch_from_class_teacher_names(self):
        from streamlit.testing.v1 import AppTest
        import auth
        import cloud_store

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            root = pathlib.Path(directory)
            with patch.multiple(db, DATA_DIR=root, DB_PATH=root / "test.sqlite3"), \
                 patch.object(cloud_store, "mode", return_value=""), \
                 patch.object(auth, "hash_password", return_value="test-hash"):
                db.init_db()
                for number in range(1, 22):
                    db.run("INSERT INTO classes(level,class_name,arm,class_teacher) VALUES ('Junior','JSS 1',?,?)",
                           (str(number), f"Teacher {number}"))
                app = AppTest.from_string(
                    'import auth\nauth.staff_management_page({"id": 999, "role": "Administrator"})'
                ).run(timeout=30)
                next(b for b in app.button if b.label == "Use class teacher names").click().run(timeout=30)
                self.assertEqual(len(app.text_area(key="teacher_batch_names").value.splitlines()), 21)
                next(b for b in app.button if b.label == "Review teacher list").click().run(timeout=30)
                next(b for b in app.button if b.label == "Create selected teacher accounts").click().run(timeout=30)
                self.assertFalse(app.exception)
                self.assertEqual(db.staff_count(), 21)
                credentials = app.session_state["teacher_batch_credentials"]
                self.assertEqual(len({item["username"] for item in credentials}), 21)
                self.assertEqual(len({item["password"] for item in credentials}), 21)
                self.assertTrue(all(len(item["password"]) >= 12 for item in credentials))
                self.assertEqual(db.one("SELECT COUNT(*) FROM staff_accounts WHERE role='Teacher'")[0], 21)

    def test_create_two_teachers_and_keep_invalid_entry_editable(self):
        from streamlit.testing.v1 import AppTest
        import auth
        import cloud_store

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            root = pathlib.Path(directory)
            with patch.multiple(db, DATA_DIR=root, DB_PATH=root / "test.sqlite3"), \
                 patch.object(cloud_store, "mode", return_value=""), \
                 patch.object(auth, "hash_password", return_value="test-hash"):
                db.init_db()
                app = AppTest.from_string(
                    'import auth\nauth.staff_management_page({"id": 999, "role": "Administrator"})'
                ).run(timeout=30)

                def submit(revision, name, username):
                    app.text_input(key=f"new_staff_name_{revision}").set_value(name)
                    app.text_input(key=f"new_staff_username_{revision}").set_value(username)
                    app.text_input(key=f"new_staff_password_{revision}").set_value("test passphrase 123")
                    app.text_input(key=f"new_staff_confirm_{revision}").set_value("test passphrase 123")
                    next(button for button in app.button if button.label == "Create staff account").click()
                    app.run(timeout=30)

                submit(0, "First Teacher", "first.teacher")
                self.assertFalse(app.exception)
                self.assertEqual(app.text_input(key="new_staff_name_1").value, "")
                self.assertTrue(app.success)
                submit(1, "Second Teacher", "first.teacher")
                self.assertFalse(app.exception)
                self.assertTrue(app.error)
                self.assertEqual(app.text_input(key="new_staff_name_1").value, "Second Teacher")
                submit(1, "Second Teacher", "second.teacher")
                self.assertFalse(app.exception)
                self.assertEqual(app.text_input(key="new_staff_name_2").value, "")
                self.assertEqual(db.one("SELECT COUNT(*) FROM staff_accounts")[0], 2)


if __name__ == "__main__":
    unittest.main()
