"""Check cut planning and application without touching real recordings."""

import csv
import base64
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from auto_cut import AmmoReader, active_mask, analyze, apply_report, group_ranges, original_frames
from annotate import Labels, cv2, np


class AutoCutTests(unittest.TestCase):
    def test_firing_padding_unknown_and_reload(self):
        values = [40] * 6 + [38, 36, None, 32, 30] + [0] * 5 + [40] * 6
        active = active_mask(values)
        self.assertFalse(active[0])
        self.assertTrue(all(active[4:12]))
        self.assertFalse(any(active[12:]))
        self.assertFalse(any(active_mask([40, 40, None, 40, 40])))

    def test_unknown_hud_is_not_recognized_as_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            digits = {}
            for digit in "0123456789":
                image = np.zeros((40, 24), np.uint8)
                cv2.putText(image, digit, (2, 30), cv2.FONT_HERSHEY_SIMPLEX, .8, 255, 2)
                digits[digit] = [base64.b64encode(cv2.imencode('.png', image)[1]).decode('ascii')]
            path = Path(tmp) / "profile.json"
            path.write_text(json.dumps({"version": 1, "digits": digits, "max_ammo": 100,
                                        "roi_ltrb": [.49, .919, .512, .947]}), encoding="utf-8")
            reader = AmmoReader(path)
            value, _ = reader.read(np.zeros((1440, 2560, 3), np.uint8))
            self.assertIsNone(value)

    def test_range_grouping_stops_at_kept_frame(self):
        frames = [{"frame_index": str(i), "file": str(i)} for i in (10, 11, 20, 21, 22)]
        self.assertEqual(group_ranges(frames, {"10", "11", "21", "22"}), [
            {"first": "10", "last": "11", "count": 2}, {"first": "21", "last": "22", "count": 2}])

    def make_session(self, folder):
        (folder / "frames").mkdir()
        with (folder / "frames.csv").open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["frame_index", "file"])
            for i in range(8):
                name = f"frames/{i}.png"
                (folder / name).write_bytes(bytes([i]))
                writer.writerow([i, name])
        labels = Labels(folder)
        report = {"version": 1, "session": str(folder), "manifest": labels.manifest,
                  "proposed_frames": 3, "ranges": [{"first": "2", "last": "4", "count": 3}]}
        path = folder / "report.json"
        path.write_text(json.dumps(report), encoding="utf-8")
        return path, report

    def test_apply_uses_recycle_and_marks_automatic_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            report, _ = self.make_session(folder)
            apply_report(folder, report)
            labels = Labels(folder)
            self.assertEqual([f["frame_index"] for f in labels.frames], ["0", "1", "5", "6", "7"])
            frames, manual = original_frames(folder, labels.frames)
            self.assertEqual(len(frames), 8)
            self.assertEqual(manual, [])
            journal = next((folder / "deleted_frames").glob("*/deletion.json"))
            self.assertEqual(json.loads(journal.read_text())["source"], "auto_cut")
            with self.assertRaises(ValueError):
                apply_report(folder, report)

    def test_invalid_reports_do_not_move_any_images(self):
        for kind in ("count", "overlap", "stale", "all"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp).resolve()
                path, report = self.make_session(folder)
                if kind == "count":
                    report["ranges"][0]["count"] = 2
                elif kind == "overlap":
                    report["ranges"].append(report["ranges"][0])
                elif kind == "stale":
                    report["manifest"] = []
                else:
                    report["ranges"] = [{"first": "0", "last": "7", "count": 8}]
                path.write_text(json.dumps(report), encoding="utf-8")
                with self.assertRaises(ValueError):
                    apply_report(folder, path)
                self.assertEqual(len(list((folder / "frames").glob("*.png"))), 8)
                self.assertFalse((folder / "deleted_frames").exists())

    def test_analysis_protects_manual_prefix_and_filters_short_ranges(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            self.make_session(folder)
            for i in range(8):
                cv2.imencode(".png", np.zeros((40, 60, 3), np.uint8))[1].tofile(str(folder / f"frames/{i}.png"))
            Labels(folder).delete_range("2", "2")
            with patch("auto_cut.AmmoReader") as reader:
                reader.return_value.read.return_value = (40, .99)
                first = analyze(folder, folder / "profile.json", folder / "report1", min_cut=6)
                self.assertEqual(json.loads(first.read_text())["ranges"], [])
                second = analyze(folder, folder / "profile.json", folder / "report2", min_cut=5)
            report = json.loads(second.read_text())
            self.assertEqual(report["ranges"], [{"first": "3", "last": "7", "count": 5}])
            self.assertEqual(report["comparison"]["reviewed_prefix_end"], 2)
            self.assertEqual(len(Labels(folder).frames), 7)


if __name__ == "__main__":
    unittest.main()
