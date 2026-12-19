"""Validate waveform semantics independently of graphics rendering."""

from types import SimpleNamespace
import unittest

from motion import HORIZONTAL, VERTICAL, pair_contexts
from waveforms import line_runs, samples


class WaveformTests(unittest.TestCase):
    def data(self):
        frames = [{'frame_index': str(i), 'grab_start_ns': str(i * 100000000),
                   'grab_end_ns': str(i * 100000000)} for i in (0, 1, 2, 10, 11, 12)]
        labels = {str(i): {HORIZONTAL: i * 2, VERTICAL: -i, 'valid': True, 'reviewed': False}
                  for i in range(len(frames))}
        return SimpleNamespace(frames=frames, labels=labels, contexts=pair_contexts(frames), cursor=2)

    def test_curves_break_at_deletion_boundaries(self):
        data = self.data()
        rows, _ = samples(data, 0, 6)
        self.assertEqual([x['x'] for x in rows], [0, 1, 2, 10, 11, 12])
        runs = line_runs(rows, HORIZONTAL)
        self.assertEqual([[x for x, _ in run] for run in runs], [[1, 2], [11, 12]])
        self.assertIsNone(rows[3]['label'][HORIZONTAL])

    def test_invalid_and_missing_values_do_not_become_zero(self):
        data = self.data()
        data.labels['2']['valid'] = False
        data.labels['4'][HORIZONTAL] = None
        data.labels['5'][HORIZONTAL] = float('nan')
        rows, _ = samples(data, 0, 6)
        self.assertEqual(line_runs(rows, HORIZONTAL), [[(1.0, 2.0)]])

    def test_time_axis_retains_real_gaps_and_falls_back_if_missing(self):
        data = self.data()
        rows, using_time = samples(data, 0, 6, time_axis=True)
        self.assertTrue(using_time)
        self.assertAlmostEqual(rows[3]['x'] - rows[2]['x'], .8)
        data.frames[2].pop('grab_start_ns')
        rows, using_time = samples(data, 0, 6, time_axis=True)
        self.assertFalse(using_time)
        self.assertEqual(rows[3]['x'], 10)

    def test_draft_overlay_does_not_mutate_saved_data(self):
        data = self.data()
        rows, _ = samples(data, 0, 6, draft={HORIZONTAL: 7.5, VERTICAL: -3, 'valid': True})
        self.assertEqual(rows[2]['label'][HORIZONTAL], 7.5)
        self.assertTrue(rows[2]['draft'])
        self.assertEqual(data.labels['2'][HORIZONTAL], 4)


if __name__ == '__main__':
    unittest.main()
