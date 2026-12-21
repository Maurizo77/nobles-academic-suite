import copy
import pathlib
import tempfile
import unittest
from unittest.mock import patch

import auth
import cloud_bridge as bridge
import cloud_store as store
import database as db
import published_catalog as publications


class CloudBridgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.root = pathlib.Path(temp.name)
        self.mode = "local"
        self.docs = {}
        self.school_id = "00000000-0000-4000-8000-000000000001"
        paths = patch.multiple(db, DATA_DIR=self.root, DB_PATH=self.root / "laptop.sqlite3")
        paths.start()
        self.addCleanup(paths.stop)
        cloud = patch.multiple(
            store, get_document=self.get, put_document=self.put, list_documents=self.list,
            get_revision=lambda key: (self.get(key) or {}).get("revision", 0), mode=lambda: self.mode,
            project_url=lambda: "https://example.supabase.co", school_pin=lambda: self.school_id,
            protocol_version=lambda: 3, expire_drafts=lambda: 0,
        )
        cloud.start()
        self.addCleanup(cloud.stop)
        self.addCleanup(publications.reset)
        self.addCleanup(publications.clear_cache)
        publications.clear_cache()
        db.init_db()
        db.set_setting("_school_id", self.school_id)
        db.run("INSERT INTO classes(level,class_name,arm,class_teacher) VALUES ('Junior','JSS 1','Star','Teacher')")
        self.cid = db.one("SELECT id FROM classes")[0]
        for admission, name in (("001", "Ada Example"), ("002", "Ben Example")):
            db.run("INSERT INTO students(class_id,admission_no,name) VALUES (?,?,?)", (self.cid, admission, name))
        self.subject = db.one("SELECT id FROM subjects WHERE level='Junior' AND name='Mathematics'")[0]
        self.students = [dict(r) for r in db.rows("SELECT * FROM students ORDER BY admission_no")]
        self.put("governance", {"kind": "governance", "school_id": self.school_id,
                               "school_name": db.setting("school_name"), "grants": {},
                               "license": {"status": "pilot"}}, 0)
        self.period = ("2026/2027", "First Term", "Term Report")
        self.period_key = publications.period_key(*self.period)
        self.put(self.period_key, publications.snapshot(*self.period, [self.cid]), 0)
        publications.activate(*self.period)
        self.use_online()

    def use_online(self):
        self.mode = "online"
        db.DB_PATH = self.root / "online.sqlite3"
        db.init_db()

    def use_laptop(self):
        self.mode = "local"
        db.DB_PATH = self.root / "laptop.sqlite3"

    def get(self, key):
        return copy.deepcopy(self.docs.get(key))

    def put(self, key, payload, expected):
        current = self.docs.get(key, {}).get("revision", 0)
        if current != expected:
            raise store.CloudConflict("Changed elsewhere")
        self.docs[key] = {"key": key, "payload": copy.deepcopy(payload), "revision": current + 1}
        return current + 1

    def list(self, prefix, kind=None):
        return [copy.deepcopy(d) for k, d in self.docs.items()
                if k.startswith(prefix) and (not kind or d["payload"].get("kind") == kind)]

    def save_scores(self, values, revision):
        return bridge.save_online_scores(self.cid, self.subject, *self.period, values, revision,
                                         staff_id=7, administrator=True)

    def test_online_save_laptop_import_ack_and_later_partial_correction(self):
        values = [(self.students[0]["id"], 20, None, 50), (self.students[1]["id"], 25, None, 55)]
        revision = self.save_scores(values, 0)
        self.use_laptop()
        self.assertEqual(bridge.sync_downloads(force=True), (1, []))
        self.assertEqual(db.one("SELECT COUNT(*) FROM scores")[0], 2)
        self.assertFalse(self.list("score:", "scores"))
        self.use_online()
        revision, values = bridge.load_online_scores(self.cid, self.subject, *self.period)
        self.assertFalse(values)
        self.save_scores([(self.students[0]["id"], 23, None, None)], revision)
        self.use_laptop()
        self.assertEqual(bridge.sync_downloads(force=True), (1, []))
        rows = [tuple(r) for r in db.rows("SELECT first_score,exam_score FROM scores ORDER BY report_id")]
        self.assertEqual(rows, [(23, 50), (25, 55)])

    def test_local_edit_blocks_cloud_overwrite(self):
        self.save_scores([(self.students[0]["id"], 20, None, 50)], 0)
        self.use_laptop()
        db.save_score_batch(self.cid, self.subject, *self.period, [(self.students[0]["id"], 22, None, 50)])
        count, errors = bridge.sync_downloads(force=True)
        self.assertEqual(count, 0)
        self.assertEqual(len(errors), 1)
        self.assertEqual(db.one("SELECT first_score FROM scores")[0], 22)
        self.assertEqual(len(self.list("score:", "scores")), 1)

    def test_ratings_and_staff_persist(self):
        bridge.save_online_ratings(self.cid, *self.period, "Affective", "Initiative", self.students,
                                   {self.students[0]["id"]: 4}, 0, staff_id=7, administrator=True)
        self.use_laptop()
        self.assertEqual(bridge.sync_downloads(force=True), (1, []))
        self.assertEqual(db.one("SELECT rating FROM ratings")[0], 4)
        self.use_online()
        db.run("INSERT INTO staff_accounts(username,display_name,password_hash,role) VALUES ('admin','Admin','hash','Administrator')")
        bridge.enable_staff_storage()
        bridge.change_staff("create", username="teacher", display_name="Teacher", password_hash="hash2", role="Teacher")
        self.assertEqual(db.staff_count(), 2)
        self.assertEqual(self.get("staff")["payload"]["accounts"][1]["role"], "Teacher")

    def test_concurrent_cloud_write_is_rejected(self):
        args = [(self.students[0]["id"], 20, None, 50)]
        self.save_scores(args, 0)
        with self.assertRaises(store.CloudConflict):
            self.save_scores(args, 0)

    def test_teacher_batch_is_saved_together_and_rejects_duplicates(self):
        db.run("INSERT INTO staff_accounts(username,display_name,password_hash,role) VALUES ('admin','Admin','hash','Administrator')")
        bridge.enable_staff_storage()
        batch = [{"username": f"teacher{n}", "display_name": f"Teacher {n}", "password_hash": "hash"} for n in range(21)]
        bridge.change_staff("create_many", accounts=batch)
        self.assertEqual(len(self.get("staff")["payload"]["accounts"]), 22)
        with self.assertRaises(ValueError):
            bridge.change_staff("create_many", accounts=[batch[0]])
        self.assertEqual(db.staff_count(), 22)

    def test_publish_laptop_teachers_preserves_online_admin_and_allows_sign_in(self):
        self.put("staff", {"kind": "staff", "accounts": [
            {"id": 1, "username": "online.admin", "display_name": "Online Admin",
             "password_hash": "existing-admin-hash", "role": "Administrator", "active": 1}
        ]}, 0)
        self.use_laptop()
        auth.create_account("laptop.admin", "Laptop Admin", "admin passphrase 123", "Administrator")
        auth.create_account("teacher.one", "Teacher One", "teacher passphrase 123", "Teacher")
        auth.create_account("disabled", "Disabled Teacher", "disabled passphrase 123", "Teacher")
        db.run("UPDATE staff_accounts SET active=0 WHERE username='disabled'")
        self.assertEqual(bridge.publish_active_teachers(), (1, 0))
        self.assertEqual(bridge.publish_active_teachers(), (0, 1))
        accounts = self.get("staff")["payload"]["accounts"]
        self.assertEqual({a["username"] for a in accounts}, {"online.admin", "teacher.one"})
        self.assertEqual(accounts[0]["password_hash"], "existing-admin-hash")
        self.use_online()
        bridge.prepare_online()
        teacher = db.staff_by_username("teacher.one")
        self.assertTrue(teacher["active"])
        self.assertTrue(auth.verify_password("teacher passphrase 123", teacher["password_hash"]))

    def test_publish_teacher_conflict_does_not_overwrite_cloud(self):
        self.put("staff", {"kind": "staff", "accounts": [
            {"id": 1, "username": "teacher", "display_name": "Existing",
             "password_hash": "different", "role": "Teacher", "active": 1}
        ]}, 0)
        self.use_laptop()
        db.run("INSERT INTO staff_accounts(username,display_name,password_hash,role) VALUES ('teacher','Local','local-hash','Teacher')")
        with self.assertRaises(ValueError):
            bridge.publish_active_teachers()
        self.assertEqual(self.get("staff")["payload"]["accounts"][0]["password_hash"], "different")

    def test_republished_period_uses_active_roster_without_changing_laptop(self):
        self.use_laptop()
        db.run("UPDATE students SET active=0 WHERE admission_no='002'")
        db.run("UPDATE students SET sex='Female' WHERE admission_no='001'")
        bridge.publish_period(*self.period, [self.cid], 1)
        self.use_online()
        publications.activate(*self.period)
        students = publications.students(self.cid)
        self.assertEqual(len(students), 1)
        self.assertEqual(students[0]["sex"], "Female")
        self.use_laptop()
        self.assertEqual(db.one("SELECT COUNT(*) FROM students")[0], 2)

    def test_connection_probe_uses_only_synthetic_data(self):
        store.test_connection()
        self.assertEqual(self.get("connection-test")["payload"], {"kind": "connection_test", "state": "complete"})
        self.assertEqual(self.get("connection-test")["revision"], 2)

    def test_saved_draft_is_submitted_and_cleared_after_import(self):
        payload = bridge.score_document(self.cid, self.subject, *self.period, [(self.students[0]["id"], 20, None, 50)])
        revision, _ = bridge.save_entry_draft(payload, 0, 0, 7, administrator=True)
        _, key, draft_key = bridge.entry_keys(payload)
        self.assertEqual(self.get(draft_key)["revision"], revision)
        self.assertTrue(bridge.submit_entry_draft(self.get(draft_key), 7, administrator=True))
        self.assertEqual(self.get(draft_key)["payload"]["kind"], "draft_ack")
        self.use_laptop()
        self.assertEqual(bridge.sync_downloads(force=True), (1, []))
        self.assertEqual(self.get(key)["payload"]["kind"], "ack")
        self.assertEqual(db.one("SELECT COUNT(*) FROM scores")[0], 1)


if __name__ == "__main__":
    unittest.main()
