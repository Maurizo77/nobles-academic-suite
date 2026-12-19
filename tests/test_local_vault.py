import unittest
from unittest.mock import patch

import cloud_store
import local_vault


class ReplacementKeyTests(unittest.TestCase):
    def setUp(self):
        self.saved = {"mode": "local", "url": "https://example.supabase.co", "secret_key": "sb_secret_old"}
        self.read = patch.object(local_vault, "read_connection", return_value=self.saved).start()
        self.save = patch.object(local_vault, "save_connection").start()
        self.configure = patch.object(cloud_store, "configure").start()
        self.probe = patch.object(cloud_store, "get_document", return_value=None).start()
        self.addCleanup(patch.stopall)

    def test_saves_only_after_probe(self):
        local_vault.replace_connection_key(" sb_secret_new ")
        self.configure.assert_called_once_with({"mode": "local", "url": self.saved["url"], "secret_key": "sb_secret_new"})
        self.probe.assert_called_once_with("connection-probe")
        self.save.assert_called_once_with(self.saved["url"], "sb_secret_new")

    def test_failed_probe_preserves_existing_connection(self):
        self.probe.side_effect = cloud_store.CloudError("Connection failed")
        with self.assertRaises(cloud_store.CloudError):
            local_vault.replace_connection_key("sb_secret_new")
        self.save.assert_not_called()
        self.configure.assert_called_with(self.saved)

    def test_no_saved_connection_does_not_write(self):
        self.read.return_value = None
        with self.assertRaises(ValueError):
            local_vault.replace_connection_key("sb_secret_new")
        self.save.assert_not_called()
        self.configure.assert_not_called()


if __name__ == "__main__":
    unittest.main()
