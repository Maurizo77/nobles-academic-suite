import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import database as db
import school_package


class SchoolPackageTests(unittest.TestCase):
    def test_package_is_clean_and_can_package_another_school(self):
        content = school_package.build_package("Example Academy", "Example Street")
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = set(archive.namelist())
            self.assertIn("app.py", names)
            self.assertIn("start_school.bat", names)
            self.assertIn("supabase_period_publication.sql", names)
            self.assertFalse(any("sqlite" in n or "secrets" in n or "identity" in n or
                                 n == ".git" or n.startswith(("data/", "assets/", ".git/", "school_data/")) for n in names))
            details = json.loads(archive.read("school_setup.json"))
            self.assertEqual(details["school_name"], "Example Academy")
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                root = pathlib.Path(folder)
                archive.extractall(root)
                with patch.object(school_package, "ROOT", root):
                    self.assertTrue(school_package.build_package("Second School"))
                with patch.multiple(db, DATA_DIR=root / "school_data", DB_PATH=root / "school_data" / "test.sqlite3"), \
                     patch.object(db, "setup_details", return_value=details):
                    db.init_db()
                    self.assertEqual(db.setting("school_name"), "Example Academy")
                    self.assertEqual(db.one("SELECT COUNT(*) FROM students")[0], 0)
                    self.assertEqual(db.one("SELECT COUNT(*) FROM staff_accounts")[0], 0)
                    self.assertEqual(db.one("SELECT COUNT(*) FROM subjects")[0], 0)
                    db.set_setting("school_name", "Edited Academy")
                    db.init_db()
                    self.assertEqual(db.setting("school_name"), "Edited Academy")

    def test_validation_and_safe_filename(self):
        with self.assertRaises(ValueError):
            school_package.build_package("")
        with self.assertRaises(ValueError):
            school_package.build_package("School", "Line one\nLine two")
        self.assertEqual(school_package.package_name("../../Example School"), "example-school-academic-suite.zip")

    def test_clean_install_starts_with_its_own_admin_and_branding(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            root = pathlib.Path(folder)
            with zipfile.ZipFile(io.BytesIO(school_package.build_package("Example Academy"))) as archive:
                archive.extractall(root)
            env = {k: v for k, v in os.environ.items() if not k.startswith(("NOBLES_SYNC_", "NOBLES_INITIAL_ADMIN_"))}
            env.update(NOBLES_DATA_DIR=str(root / "school_data"), NOBLES_LOCAL_SETUP="1",
                       NOBLES_IGNORE_HOST_SECRETS="1")
            code = """
from streamlit.testing.v1 import AppTest
import database as db
app = AppTest.from_file("app.py")
app.secrets = {}
app.run(timeout=30)
assert not app.exception, app.exception
for widget in app.text_input:
    if widget.label == "Administrator name":
        widget.set_value("Example Admin")
    elif widget.label == "School username":
        widget.set_value("exampleadmin")
    elif "password" in widget.label.lower():
        widget.set_value("sample-test-passphrase")
next(b for b in app.button if b.label == "Create administrator account").click().run(timeout=30)
assert not app.exception, app.exception
assert db.setting("school_name") == "Example Academy"
assert db.staff_count() == 1
assert db.one("SELECT COUNT(*) FROM students")[0] == 0
assert db.one("SELECT COUNT(*) FROM subjects")[0] == 0
"""
            result = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True,
                                    text=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr[-4000:] + result.stdout[-2000:])


if __name__ == "__main__":
    unittest.main()
