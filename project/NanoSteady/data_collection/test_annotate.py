"""Deletion consistency checks using temporary datasets, never real recordings."""

import csv
import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from annotate import Annotator, Labels, cv2, np, tk
from motion import HORIZONTAL, VERTICAL


class DeletionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        (self.folder / "frames").mkdir()
        with (self.folder / "frames.csv").open("w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow(["frame_index", "file", "grab_start_ns", "grab_end_ns"])
            for i in range(8):
                relative = f"frames/{i:06d}.png"
                (self.folder / relative).write_bytes(bytes([i]))
                writer.writerow([i, relative, i * 100, i * 100 + 1])
        self.data = Labels(self.folder)
        for i in range(1, 8):
            self.data.change(i, {HORIZONTAL: float(i), VERTICAL: -float(i)})
        self.data.export()

    def test_middle_range_preserves_only_unchanged_pairs(self):
        count, invalidated, recycle = self.data.delete_range("2", "4")
        self.assertEqual((count, invalidated), (3, 4))
        loaded = Labels(self.folder)
        self.assertEqual([f["frame_index"] for f in loaded.frames], ["0", "1", "5", "6", "7"])
        self.assertEqual({key: (label[HORIZONTAL], label[VERTICAL]) for key, label in loaded.labels.items()},
                         {"1": (1.0, -1.0), "3": (6.0, -6.0), "4": (7.0, -7.0)})
        self.assertEqual(loaded.frames[2]["grab_start_ns"], "500")
        for i in range(2, 5):
            self.assertFalse((self.folder / f"frames/{i:06d}.png").exists())
            self.assertEqual((recycle / f"frames/{i:06d}.png").read_bytes(), bytes([i]))
        self.assertEqual(json.loads((recycle / "deletion.json").read_text())["status"], "complete")
        with (self.folder / "displacement_labels.csv").open(encoding="utf-8-sig") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual(rows[2]["frame_index"], "5")
        self.assertEqual(rows[2]["reference_frame_index"], "1")
        self.assertEqual(rows[2]["labeled"], "0")
        self.assertEqual(rows[2]["valid"], "0")
        self.assertEqual(rows[2]["reason"], "segment_start")
        self.assertFalse(self.data.history)

    def test_head_tail_and_single_frame(self):
        self.data.delete_range("0", "1")
        self.assertNotIn("0", self.data.labels)
        self.assertEqual(self.data.labels["1"][HORIZONTAL], 3.0)
        self.data.delete_range("7", "7")
        self.assertEqual(self.data.frames[-1]["frame_index"], "6")
        self.data.delete_range("3", "3")
        self.assertNotIn("1", self.data.labels)
        self.assertEqual(len(Labels(self.folder).frames), 4)

    def test_invalid_range_does_not_change_dataset(self):
        original = (self.folder / "frames.csv").read_bytes()
        for first, last in (("0", "7"), ("7", "1"), ("99", "100")):
            with self.assertRaises(ValueError):
                self.data.delete_range(first, last)
        self.assertEqual((self.folder / "frames.csv").read_bytes(), original)
        self.assertFalse((self.folder / "deleted_frames").exists())

    def test_write_failure_restores_images_and_all_metadata(self):
        names = ("frames.csv", "displacement_labels.json", "displacement_labels.csv")
        before = {name: (self.folder / name).read_bytes() for name in names}
        with patch.object(self.data, "export", side_effect=OSError("simulated disk failure")):
            with self.assertRaises(OSError):
                self.data.delete_range("2", "4")
        for name in names:
            self.assertEqual((self.folder / name).read_bytes(), before[name])
        self.assertEqual(len(Labels(self.folder).frames), 8)
        for i in range(8):
            self.assertEqual((self.folder / f"frames/{i:06d}.png").read_bytes(), bytes([i]))

    def make_app(self):
        for frame in self.data.frames:
            image = np.zeros((40, 60, 3), dtype=np.uint8)
            cv2.imencode(".png", image)[1].tofile(str(self.folder / frame["file"]))
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        return Annotator(root, self.data)

    def tick(self, app):
        if app.play_job is not None:
            app.root.after_cancel(app.play_job)
            app.play_job = None
        app.play_tick()

    def test_play_pause_end_and_edit_does_not_overwrite_labels(self):
        app = self.make_app()
        before = dict(self.data.labels)
        app.toggle_play()
        self.assertTrue(app.playing)
        self.tick(app)
        self.assertEqual(self.data.cursor, 2)
        self.assertTrue(app.playing)
        self.assertFalse(app.dirty)
        app.dx.set("123")
        self.assertFalse(app.playing)
        self.assertTrue(app.dirty)
        self.assertIsNone(app.play_job)
        self.assertEqual(self.data.labels, before)
        with patch("annotate.messagebox.askyesnocancel", return_value=False):
            app.toggle_play()
        self.assertFalse(app.dirty)
        while app.playing:
            self.tick(app)
        self.assertEqual(self.data.cursor, 7)
        self.assertEqual(self.data.labels, before)

    def test_markers_and_cut_remove_exact_selection(self):
        app = self.make_app()
        app.go(2)
        app.mark_cut("start")
        app.go(4)
        app.mark_cut("end")
        self.assertEqual((app.cut_start.get(), app.cut_end.get()), ("2", "4"))
        app.toggle_play()
        with patch("annotate.messagebox.askyesno", return_value=False):
            app.cut()
        self.assertFalse(app.playing)
        self.assertEqual(len(self.data.frames), 8)
        with patch("annotate.messagebox.askyesno", return_value=True), patch("annotate.messagebox.showinfo"):
            app.cut()
        self.assertEqual([f["frame_index"] for f in self.data.frames], ["0", "1", "5", "6", "7"])
        self.assertEqual((app.cut_start.get(), app.cut_end.get()), ("", ""))
        self.assertFalse(app.playing)

    def test_manual_multiple_points_and_invalid_boundary(self):
        app = self.make_app()
        app.clear_pairs()
        for p in ([10, 10], [40, 10], [15, 30]):
            app.previous.point = list(p)
            app.current.point = [p[0] + 3, p[1] - 2]
            app.add_pair()
        self.assertTrue(app.valid.get())
        self.assertAlmostEqual(float(app.dx.get()), 3.0, places=2)
        self.assertAlmostEqual(float(app.dy.get()), -2.0, places=2)
        self.assertTrue(app.save(False))
        label = Labels(self.folder).labels["1"]
        self.assertTrue(label["reviewed"])
        self.assertEqual(label["method"], "manual_points")
        self.assertEqual(len(label["points"]), 3)

    def test_legacy_migration_backs_up_and_requires_review(self):
        path = self.folder / "displacement_labels.json"
        old = {"version": 1, "reference": "previous_frame", "frames": self.data.manifest,
               "labels": {"1": {"dx": 3, "dy": -2}}, "cursor": 1}
        path.write_text(json.dumps(old), encoding="utf-8")
        loaded = Labels(self.folder)
        self.assertFalse(loaded.labels["1"]["valid"])
        self.assertFalse(loaded.labels["1"]["reviewed"])
        loaded.persist()
        backup = next((self.folder / "label_backups").glob("*/displacement_labels.json"))
        self.assertEqual(json.loads(backup.read_text()), old)
        self.assertEqual(json.loads(path.read_text())["version"], 2)

    def test_waveform_drag_is_a_draft_until_saved_and_click_seeks(self):
        app = self.make_app()
        panel = app.waveforms
        panel.draw()
        before = self.data.path.read_bytes()
        fields, top, bottom, _, _ = panel.axes[0]
        self.assertEqual(fields, (HORIZONTAL,))
        panel.begin_drag(SimpleNamespace(x=100, y=(top + bottom) / 2))
        panel.end_drag(None)
        panel.draw()
        self.assertTrue(app.dirty)
        self.assertEqual(self.data.path.read_bytes(), before)
        self.assertEqual(self.data.labels['1'][HORIZONTAL], 1)
        self.assertAlmostEqual(float(app.dx.get()), 0)
        self.assertTrue(panel.canvases[0].find_withtag('draft'))
        self.assertTrue(app.save(False))
        panel.draw()
        self.assertEqual(self.data.labels['1'][HORIZONTAL], 0)
        self.assertFalse(panel.canvases[0].find_withtag('draft'))
        panel.click(SimpleNamespace(x=panel.pixel_bounds[1], y=40))
        self.assertEqual(self.data.cursor, 7)

    def test_waveform_click_obeys_unsaved_edit_cancel(self):
        app = self.make_app()
        app.waveforms.draw()
        app.dx.set('123')
        with patch('annotate.messagebox.askyesnocancel', return_value=None):
            app.waveforms.click(SimpleNamespace(x=app.waveforms.pixel_bounds[1], y=40))
        self.assertEqual(self.data.cursor, 1)
        self.assertTrue(app.dirty)


if __name__ == "__main__":
    unittest.main()
