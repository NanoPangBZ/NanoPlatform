"""Batch annotation safety, schema and temporal-boundary integration checks."""

import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from annotate import Labels, cv2, np
from auto_label import run
from motion import HORIZONTAL, VERTICAL


class AutoLabelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        (self.folder / "frames").mkdir()
        with (self.folder / "frames.csv").open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["frame_index", "file", "grab_start_ns", "grab_end_ns"])
            for i in (0, 1, 4, 5, 6):
                name = f"frames/{i}.png"
                cv2.imencode(".png", np.zeros((90, 160), np.uint8))[1].tofile(str(self.folder / name))
                writer.writerow([i, name, i * 100000000, i * 100000000 + 10000])
        self.labels = Labels(self.folder)
        self.labels.change(1, {HORIZONTAL: 99, VERTICAL: -88, "valid": True, "reviewed": True, "source": "manual"})
        self.labels.export()
        self.fake = {HORIZONTAL: 2, VERTICAL: -1, "valid": True, "reviewed": False,
                     "source": "auto", "reason": "", "points": [], "confidence": .9}

    def test_batch_preserves_manual_and_never_estimates_across_cuts(self):
        with patch("auto_label.estimate", side_effect=lambda *_: dict(self.fake)) as estimator:
            folder = run(self.folder)
        self.assertEqual(estimator.call_count, 2)
        labels = Labels(self.folder)
        self.assertEqual(len(labels.labels), 5)
        self.assertEqual(labels.labels["1"][HORIZONTAL], 99)
        self.assertTrue(labels.labels["1"]["reviewed"])
        for index in ("0", "2"):
            self.assertFalse(labels.labels[index]["valid"])
            self.assertIsNone(labels.labels[index][HORIZONTAL])
            self.assertEqual(labels.labels[index]["reason"], "segment_start")
        self.assertEqual(labels.labels["3"]["dt_ms"], 100)
        self.assertFalse(labels.labels["3"]["reviewed"])
        report = json.loads((folder / "report.json").read_text())
        self.assertEqual(report["preserved_manual_or_reviewed"], 1)
        self.assertEqual(report["segments"], 2)
        self.assertTrue((Path(report["backup"]) / "displacement_labels.json").is_file())
        with (self.folder / "displacement_labels.csv").open(encoding="utf-8-sig") as file:
            self.assertEqual(len(list(csv.DictReader(file))), 5)

    def test_export_failure_restores_exact_existing_files(self):
        names = ("frames.csv", "displacement_labels.json", "displacement_labels.csv")
        before = {name: (self.folder / name).read_bytes() for name in names}
        with patch("auto_label.estimate", side_effect=lambda *_: dict(self.fake)), patch.object(Labels, "export", side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):
                run(self.folder)
        for name in names:
            self.assertEqual((self.folder / name).read_bytes(), before[name])

    def test_concurrent_editor_changes_are_not_overwritten(self):
        path = self.folder / "displacement_labels.csv"
        json_before = (self.folder / "displacement_labels.json").read_bytes()

        def concurrent_edit(*_):
            path.write_bytes(b"newer editor export")
            return dict(self.fake)

        with patch("auto_label.estimate", side_effect=concurrent_edit):
            with self.assertRaises(RuntimeError):
                run(self.folder)
        self.assertEqual(path.read_bytes(), b"newer editor export")
        self.assertEqual((self.folder / "displacement_labels.json").read_bytes(), json_before)
        self.assertFalse((self.folder / "label_backups").exists())


if __name__ == "__main__":
    unittest.main()
