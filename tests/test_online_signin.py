import pathlib
import tempfile
import unittest
from unittest.mock import patch

import auth
import cloud_store
import database as db


class OnlineSignInTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        root = pathlib.Path(temp.name)
        self.db_patch = patch.multiple(db, DATA_DIR=root, DB_PATH=root / "online.sqlite3")
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        db.init_db()
        db.run("INSERT INTO staff_accounts(username,display_name,password_hash,role) VALUES ('admin','Admin','old','Administrator')")
        self.document = {"revision": 4, "payload": {"kind": "staff", "accounts": [
            {"id": 1, "username": "admin", "display_name": "Admin", "password_hash": "old", "role": "Administrator", "active": 1},
            {"id": 2, "username": "teacher.one", "display_name": "Teacher One", "password_hash": auth.hash_password("test passphrase 123"), "role": "Teacher", "active": 1},
        ]}}
        self.cloud_patch = patch.multiple(cloud_store, mode=lambda: "online", get_document=lambda key: self.document,
                                          login_guard=lambda *args, **kwargs: 0)
        self.cloud_patch.start()
        self.addCleanup(self.cloud_patch.stop)

    def test_online_login_uses_cloud_even_when_laptop_cache_is_stale(self):
        self.assertIsNone(db.staff_by_username("teacher.one"))
        self.assertIsNone(auth.authenticate_staff("teacher.one", "wrong password"))
        self.assertIsNone(db.staff_by_username("teacher.one"))
        account = auth.authenticate_staff(" TEACHER.ONE ", "test passphrase 123")
        self.assertEqual(account["role"], "Teacher")
        self.assertTrue(db.staff_by_username("teacher.one")["active"])
        self.assertEqual(db.setting("_cloud_staff_revision"), "4")

    def test_disabled_or_missing_cloud_teacher_cannot_sign_in(self):
        self.document["payload"]["accounts"][1]["active"] = 0
        self.assertIsNone(auth.authenticate_staff("teacher.one", "test passphrase 123"))
        self.assertIsNone(db.staff_by_username("teacher.one"))

    def test_sign_in_form_accepts_cloud_teacher(self):
        from streamlit.testing.v1 import AppTest

        app = AppTest.from_string('import auth\nimport streamlit as st\nauth.require_login()\nst.success("Signed in")').run(timeout=30)
        next(b for b in app.button if b.label == "Teacher").click().run(timeout=30)
        app.text_input[0].set_value("teacher.one")
        app.text_input[1].set_value("test passphrase 123")
        next(b for b in app.button if b.label == "Sign in").click().run(timeout=30)
        self.assertFalse(app.exception)
        self.assertEqual(app.success[0].value, "Signed in")

    def test_sign_in_shows_public_introduction_and_both_roles(self):
        from streamlit.testing.v1 import AppTest

        app = AppTest.from_string("import auth\nauth._render_login_form()").run(timeout=30)
        self.assertFalse(app.exception)
        self.assertTrue(any("School reporting made simpler" in item.value for item in app.markdown))
        self.assertTrue(any("school demonstration" in item.value for item in app.caption))
        self.assertTrue({"Administrator", "Teacher", "Sign in"} <= {button.label for button in app.button})


if __name__ == "__main__":
    unittest.main()
