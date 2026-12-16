"""Offline tests for the public mirror. No remote data or credentials needed."""
import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import mirror_latest as mirror


PIN, HEAD, BASE = "a"*40, "b"*40, "c"*40
TREE = {"data/x.csv": ("100644", "1"*40), "Global/data/x.csv": ("100644", "2"*40)}


class PinnedMirrorTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"MIRROR_SOURCE":PIN, "MIRROR_BATCH":"mirror-1-1",
                                                  "GITHUB_STEP_SUMMARY":str(Path(root, "summary"))}, clear=True))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.git = self.enterContext(patch.object(mirror, "git", return_value=BASE.encode()))
        self.latest = self.enterContext(patch.object(mirror, "latest", return_value=PIN))
        self.source = self.enterContext(patch.object(mirror, "source_tree", return_value=TREE))
        self.remote = self.enterContext(patch.object(mirror, "archive_tree", return_value=TREE))
        self.push = self.enterContext(patch.object(mirror.subprocess, "run"))
        self.push.return_value.returncode = 0
        self.importer = self.enterContext(patch.object(mirror, "import_blob"))

    def test_bad_input_or_missing_pin_fails_before_checkout(self):
        for var, value in [("MIRROR_SOURCE", ""), ("MIRROR_SOURCE", "main"), ("MIRROR_BATCH", "unknown")]:
            with patch.dict(os.environ, {var:value}), self.assertRaises(ValueError):
                mirror.synchronize()
        self.git.assert_not_called()

    def test_same_tree_produces_no_commit(self):
        mirror.synchronize()
        self.push.assert_not_called()
        self.importer.assert_not_called()
        self.assertTrue(all(c.args[0] != "commit-tree" for c in self.git.call_args_list))

    def test_race_cannot_substitute_a_different_data_set(self):
        self.latest.return_value = HEAD
        self.source.side_effect = [TREE, {**TREE, "data/y.csv": ("100644", BASE)}]
        with self.assertRaisesRegex(RuntimeError, "superseded"):
            mirror.synchronize()
        self.push.assert_not_called()
        self.importer.assert_not_called()

    def test_unrelated_head_change_preserves_input_binding(self):
        self.latest.return_value = HEAD
        mirror.synchronize()
        self.push.assert_not_called()
        self.assertEqual(self.source.call_args_list[0].args, (PIN,))

    def test_one_change_written_and_confirmed(self):
        old = {**TREE, "data/x.csv": ("100644", "0"*40)}
        self.remote.side_effect = [old, TREE, TREE]
        mirror.synchronize()
        self.importer.assert_called_once_with("1"*40)
        self.push.assert_called_once()
        self.assertIn(BASE + ":refs/heads/main", self.push.call_args.args[0])

    def test_change_during_download_is_held(self):
        old = {**TREE, "data/x.csv": ("100644", "0"*40)}
        self.remote.side_effect = [old, TREE]
        self.latest.side_effect = [PIN, HEAD]
        self.source.side_effect = [TREE, old]
        with self.assertRaisesRegex(RuntimeError, "superseded"):
            mirror.synchronize()
        self.push.assert_not_called()

    def test_legacy_manual_run_without_batch_keeps_comparison(self):
        with patch.dict(os.environ, {"MIRROR_SOURCE":"", "MIRROR_BATCH":""}):
            mirror.synchronize()
        self.push.assert_not_called()


if __name__ == "__main__":
    unittest.main()
