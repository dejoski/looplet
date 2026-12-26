"""Failure recovery tests for the JSON checkpoint store."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from looplet.checkpoint import Checkpoint, FileCheckpointStore


def checkpoint(step: int) -> Checkpoint:
    return Checkpoint(step, {}, None, {}, {}, {"task": "café"})


class CheckpointFilesTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)
        self.store = FileCheckpointStore(self.directory)
        self.original = checkpoint(2)
        self.store.save(self.original, "latest")

    def test_replace_failure_preserves_original_and_cleans_up(self) -> None:
        def fail(source: Path, target: Path) -> None:
            self.assertEqual(source.parent, target.parent)
            self.assertEqual(json.loads(source.read_text(encoding="utf-8"))["step_number"], 3)
            self.assertEqual(self.store.load_latest(), self.original)
            raise OSError("interrupted")

        with patch("looplet.checkpoint.os.replace", side_effect=fail):
            with self.assertRaises(OSError):
                self.store.save(checkpoint(3), "latest")
        self.assertEqual(self.store.load("latest"), self.original)
        self.assertEqual(list(self.directory.iterdir()), [self.directory / "latest.json"])

    def test_partial_serialization_is_never_visible(self) -> None:
        invalid = checkpoint(4)
        invalid.metadata["value"] = object()
        with self.assertRaises(TypeError):
            self.store.save(invalid, "latest")
        self.assertEqual(self.store.load_latest(), self.original)
        self.assertFalse(list(self.directory.glob("*.tmp")))

    def test_skips_malformed_files_before_and_after_good_checkpoint(self) -> None:
        bad = self.directory / "a.json"
        for value in ["many", None, True, -2, [], {}]:
            with self.subTest(step=value):
                bad.write_text(json.dumps({"step_number": value}), encoding="utf-8")
                self.assertEqual(self.store.load_latest(), self.original)
                with self.assertRaises(ValueError):
                    self.store.load("a")
        bad.write_text('{"step_number":9,"session_log_data":{"entries":[{}]}}', encoding="utf-8")
        (self.directory / "z.json").write_bytes(b"{")
        self.assertEqual(self.store.load_latest(), self.original)

    def test_replacement_is_visible_to_subsequent_readers(self) -> None:
        updated = checkpoint(11)
        self.store.save(updated, "latest")
        self.assertEqual(self.store.load_latest(), updated)
        self.assertEqual(self.store.load("latest"), updated)
