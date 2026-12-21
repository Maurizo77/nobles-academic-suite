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
import local_vault
import published_catalog as publications
import school_queries as queries


CLASSES = [
    {"id": 1, "level": "Junior", "class_name": "JSS 1", "arm": "A", "class_teacher": "Teacher A"},
    {"id": 2, "level": "Senior", "class_name": "SSS 1", "arm": "B", "class_teacher": "Teacher B"},
    {"id": 3, "level": "Senior", "class_name": "SSS 2", "arm": "A", "class_teacher": ""},
]
STUDENTS = {
    1: [{"name": "Zara Example", "admission_no": "001", "sex": "F"},
        {"name": "Ada Example", "admission_no": "002", "sex": "Female"}],
    2: [{"name": "Ben Example", "admission_no": "003", "sex": "Male"},
        {"name": "Chris Example", "admission_no": "004", "sex": ""}],
}


class SchoolQueriesTests(unittest.TestCase):
    def test_counts_roster_numbers_and_empty_arms(self):
        classes, roster = queries.make_roster(CLASSES, lambda cid: STUDENTS.get(cid, []))
        self.assertEqual(queries.population(roster), {"Total": 4, "Female": 2, "Male": 1, "Not recorded": 1})
        self.assertEqual([(s["name"], s["roster_number"]) for s in roster[:2]],
                         [("Ada Example", 1), ("Zara Example", 2)])
        breakdown = queries.class_breakdown(classes, roster)
        self.assertEqual([row["Total"] for row in breakdown], [2, 2, 0])
        self.assertEqual(breakdown[2]["Class teacher"], "Not assigned")

    def test_local_page_filters_and_searches_active_roster(self):
        from streamlit.testing.v1 import AppTest

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory, ExitStack() as stack:
            root = pathlib.Path(directory)
            stack.enter_context(patch.multiple(db, DATA_DIR=root, DB_PATH=root / "test.sqlite3"))
            stack.enter_context(patch.dict(os.environ, {"NOBLES_SYNC_MODE": ""}))
            stack.enter_context(patch.object(local_vault, "read_connection", return_value=None))
            stack.enter_context(patch.object(auth, "require_login", return_value={"id": 1, "role": "Administrator"}))
            stack.enter_context(patch.object(auth, "sidebar_controls"))
            db.init_db()
            db.run("INSERT INTO classes(level,class_name,arm,class_teacher) VALUES ('Junior','JSS 1','A','Teacher A')")
            db.run("INSERT INTO students(class_id,admission_no,name,sex) VALUES (1,'001','Ada Example','Female')")
            db.run("INSERT INTO students(class_id,admission_no,name,sex,active) VALUES (1,'002','Inactive','Male',0)")
            app = AppTest.from_file(str(pathlib.Path(__file__).resolve().parents[1] / "app.py"))
            app.secrets = {}
            app.session_state["main_navigation"] = "School Queries"
            app.run(timeout=30)
            self.assertFalse(app.exception)
            self.assertEqual([m.value for m in app.metric], ["1", "1", "0", "0"])
            next(t for t in app.text_input if t.label == "Search name, admission number or class teacher").set_value("001").run(timeout=30)
            self.assertFalse(app.exception)
            self.assertEqual(app.dataframe[-1].value.iloc[0]["Student"], "Ada Example")
            next(t for t in app.text_input if t.label == "Search name, admission number or class teacher").set_value("missing").run(timeout=30)
            self.assertTrue(any("No students match" in item.value for item in app.info))

    def test_online_admin_page_uses_only_published_roster(self):
        from streamlit.testing.v1 import AppTest

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory, ExitStack() as stack:
            root = pathlib.Path(directory)
            stack.enter_context(patch.multiple(db, DATA_DIR=root, DB_PATH=root / "test.sqlite3"))
            stack.enter_context(patch.dict(os.environ, {"NOBLES_SYNC_MODE": ""}))
            stack.enter_context(patch.object(auth, "require_login", return_value={"id": 1, "role": "Administrator"}))
            stack.enter_context(patch.object(auth, "sidebar_controls"))
            stack.enter_context(patch.multiple(cloud_store, mode=lambda: "online", configure=lambda _: None,
                                               get_revision=lambda _: 1))
            stack.enter_context(patch.object(governance, "check_binding", return_value=None))
            stack.enter_context(patch.object(cloud_bridge, "prepare_online"))
            stack.enter_context(patch.multiple(publications, activate=lambda *args: {"key": "test", "revision": 1},
                                               classes=lambda: CLASSES, students=lambda cid: STUDENTS.get(cid, [])))
            db.init_db()
            app = AppTest.from_file(str(pathlib.Path(__file__).resolve().parents[1] / "app.py"))
            app.secrets = {}
            app.session_state["main_navigation"] = "School Queries"
            app.run(timeout=30)
            self.assertFalse(app.exception)
            self.assertEqual([m.value for m in app.metric], ["4", "2", "1", "1"])
            next(s for s in app.selectbox if s.label == "Class").select("SSS 1").run(timeout=30)
            self.assertFalse(app.exception)
            self.assertEqual(app.dataframe[0].value.iloc[0]["Class teacher"], "Teacher B")
            self.assertEqual(len(app.dataframe[-1].value), 2)

    def test_teacher_cannot_render_queries(self):
        from streamlit.testing.v1 import AppTest

        app = AppTest.from_string('import school_queries\nschool_queries.render({"role":"Teacher"}, [], [])').run(timeout=30)
        self.assertFalse(app.exception)
        self.assertEqual(len(app.error), 1)
        self.assertEqual(len(app.dataframe), 0)


if __name__ == "__main__":
    unittest.main()
