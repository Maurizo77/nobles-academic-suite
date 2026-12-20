import copy
import pathlib
import tempfile
import unittest
from unittest.mock import patch

import cloud_bridge as bridge
import cloud_store as store
import database as db


class CloudBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.patches = patch.multiple(db, DATA_DIR=self.root, DB_PATH=self.root / "laptop.sqlite3")
        self.patches.start()
        self.addCleanup(self.patches.stop)
        self.docs = {}
        self.store_patches = patch.multiple(store, get_document=self.get, put_document=self.put,
                                            list_documents=self.list, mode=lambda: "")
        self.store_patches.start()
        self.addCleanup(self.store_patches.stop)
        db.init_db()
        db.run("INSERT INTO classes(level,class_name,arm,class_teacher) VALUES ('Junior','JSS 1','Star','Teacher')")
        self.cid = db.one("SELECT id FROM classes")[0]
        for admission, name in (("001", "Ada Example"), ("002", "Ben Example")):
            db.run("INSERT INTO students(class_id,admission_no,name) VALUES (?,?,?)", (self.cid, admission, name))
        bridge.publish_catalog(0)
        db.DB_PATH = self.root / "online.sqlite3"
        db.init_db()
        bridge.prepare_online()
        self.online_cid = db.one("SELECT id FROM classes WHERE class_name='JSS 1'")[0]
        self.subject = db.one("SELECT id FROM subjects WHERE level='Junior' AND name='Mathematics'")[0]
        self.students = [dict(r) for r in db.rows("SELECT * FROM students ORDER BY admission_no")]

    def get(self, key):
        return copy.deepcopy(self.docs.get(key))

    def put(self, key, payload, expected):
        current = self.docs.get(key, {}).get("revision", 0)
        if current != expected:
            raise store.CloudConflict("Changed elsewhere")
        self.docs[key] = {"key": key, "payload": copy.deepcopy(payload), "revision": current + 1}
        return current + 1

    def list(self, prefix, kind=None):
        return [copy.deepcopy(d) for k, d in self.docs.items() if k.startswith(prefix) and (not kind or d["payload"].get("kind") == kind)]

    def test_online_save_laptop_import_ack_and_later_partial_correction(self):
        cid, subject = self.online_cid, self.subject
        values = [(self.students[0]["id"], 20, None, 50), (self.students[1]["id"], 25, None, 55)]
        rev, _ = bridge.load_online_scores(cid, subject, "2026/2027", "First Term", "Term Report")
        rev = bridge.save_online_scores(cid, subject, "2026/2027", "First Term", "Term Report", values, rev)
        db.DB_PATH = self.root / "laptop.sqlite3"
        self.assertEqual(bridge.sync_downloads(), (1, []))
        self.assertEqual(db.one("SELECT COUNT(*) FROM scores")[0], 2)
        self.assertFalse(self.list("score:", "scores"))
        db.DB_PATH = self.root / "online.sqlite3"
        rev, cloud_values = bridge.load_online_scores(cid, subject, "2026/2027", "First Term", "Term Report")
        self.assertFalse(cloud_values)
        self.assertEqual(db.one("SELECT COUNT(*) FROM scores")[0], 0)
        bridge.save_online_scores(cid, subject, "2026/2027", "First Term", "Term Report", [(self.students[0]["id"], 23, None, None)], rev)
        db.DB_PATH = self.root / "laptop.sqlite3"
        self.assertEqual(bridge.sync_downloads(), (1, []))
        rows = [tuple(r) for r in db.rows("SELECT first_score,exam_score FROM scores ORDER BY report_id")]
        self.assertEqual(rows, [(23, 50), (25, 55)])

    def test_local_edit_blocks_cloud_overwrite(self):
        cid, subject = self.online_cid, self.subject
        bridge.save_online_scores(cid, subject, "2026/2027", "First Term", "Term Report", [(self.students[0]["id"], 20, None, 50)], 0)
        db.DB_PATH = self.root / "laptop.sqlite3"
        db.save_score_batch(self.cid, subject, "2026/2027", "First Term", "Term Report", [(db.one("SELECT id FROM students WHERE admission_no='001'")[0], 22, None, 50)])
        count, errors = bridge.sync_downloads()
        self.assertEqual(count, 0)
        self.assertEqual(len(errors), 1)
        self.assertEqual(db.one("SELECT first_score FROM scores")[0], 22)
        self.assertEqual(len(self.list("score:", "scores")), 1)

    def test_ratings_and_staff_persist(self):
        bridge.save_online_ratings(self.online_cid, "2026/2027", "First Term", "Term Report", "Affective", "Initiative", self.students, {self.students[0]["id"]: 4}, 0)
        db.DB_PATH = self.root / "laptop.sqlite3"
        self.assertEqual(bridge.sync_downloads(), (1, []))
        self.assertEqual(db.one("SELECT rating FROM ratings")[0], 4)
        db.DB_PATH = self.root / "online.sqlite3"
        db.run("INSERT INTO staff_accounts(username,display_name,password_hash,role) VALUES ('admin','Admin','hash','Administrator')")
        bridge.enable_staff_storage()
        bridge.change_staff("create", username="teacher", display_name="Teacher", password_hash="hash2", role="Teacher")
        self.assertEqual(db.staff_count(), 2)
        self.assertEqual(self.get("staff")["payload"]["accounts"][1]["role"], "Teacher")

    def test_concurrent_cloud_write_is_rejected(self):
        cid, subject = self.online_cid, self.subject
        args = (cid, subject, "2026/2027", "First Term", "Term Report", [(self.students[0]["id"], 20, None, 50)])
        bridge.save_online_scores(*args, 0)
        with self.assertRaises(store.CloudConflict):
            bridge.save_online_scores(*args, 0)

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
        import auth

        self.put("staff", {"kind": "staff", "accounts": [
            {"id": 1, "username": "online.admin", "display_name": "Online Admin",
             "password_hash": "existing-admin-hash", "role": "Administrator", "active": 1}
        ]}, 0)
        db.DB_PATH = self.root / "laptop.sqlite3"
        auth.create_account("laptop.admin", "Laptop Admin", "admin passphrase 123", "Administrator")
        auth.create_account("teacher.one", "Teacher One", "teacher passphrase 123", "Teacher")
        auth.create_account("disabled", "Disabled Teacher", "disabled passphrase 123", "Teacher")
        db.run("UPDATE staff_accounts SET active=0 WHERE username='disabled'")
        with patch.object(store, "mode", return_value="local"):
            self.assertEqual(bridge.publish_active_teachers(), (1, 0))
            self.assertEqual(bridge.publish_active_teachers(), (0, 1))
        accounts = self.get("staff")["payload"]["accounts"]
        self.assertEqual({a["username"] for a in accounts}, {"online.admin", "teacher.one"})
        self.assertEqual(accounts[0]["password_hash"], "existing-admin-hash")
        db.DB_PATH = self.root / "online.sqlite3"
        bridge.prepare_online()
        teacher = db.staff_by_username("teacher.one")
        self.assertTrue(teacher["active"])
        self.assertTrue(auth.verify_password("teacher passphrase 123", teacher["password_hash"]))

    def test_publish_teacher_conflict_does_not_overwrite_cloud(self):
        self.put("staff", {"kind": "staff", "accounts": [
            {"id": 1, "username": "teacher", "display_name": "Existing",
             "password_hash": "different", "role": "Teacher", "active": 1}
        ]}, 0)
        db.DB_PATH = self.root / "laptop.sqlite3"
        db.run("INSERT INTO staff_accounts(username,display_name,password_hash,role) VALUES ('teacher','Local','local-hash','Teacher')")
        with patch.object(store, "mode", return_value="local"), self.assertRaises(ValueError):
            bridge.publish_active_teachers()
        self.assertEqual(self.get("staff")["payload"]["accounts"][0]["password_hash"], "different")

    def test_online_roster_refresh_hides_archived_entries_and_preserves_sex(self):
        catalog = self.get("catalog")
        catalog["payload"]["classes"][0]["students"] = [{"admission_no": "001", "name": "Ada Example", "sex": "Female"}]
        catalog["payload"]["subjects"] = [s for s in catalog["payload"]["subjects"] if s["name"] == "Mathematics"]
        self.put("catalog", catalog["payload"], catalog["revision"])
        bridge.prepare_online()
        self.assertEqual(db.one("SELECT COUNT(*) FROM students WHERE active=1")[0], 1)
        self.assertEqual(db.one("SELECT sex FROM students WHERE admission_no='001'")[0], "Female")
        self.assertEqual(db.one("SELECT COUNT(*) FROM subjects WHERE active=1")[0], 2)

    def test_connection_probe_uses_only_synthetic_data(self):
        store.test_connection()
        probes = self.list("connection-test:")
        self.assertEqual(len(probes), 1)
        self.assertEqual(probes[0]["payload"], {"kind": "connection_test", "state": "complete"})
        self.assertEqual(probes[0]["revision"], 2)


if __name__ == "__main__":
    unittest.main()
