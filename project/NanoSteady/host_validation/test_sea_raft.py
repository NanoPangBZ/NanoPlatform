"""Camera motion aggregation and pair lifecycle without desktop capture."""
import unittest

import numpy as np
import torch

from sea_raft import SeaRaftEstimator, global_motion


class MotionTests(unittest.TestCase):
    def test_translation_with_moving_foreground_and_original_units(self):
        flow = np.full((128, 256, 2), (3., -2.), np.float32)
        flow[20:60, 20:100] = (-20, 35)
        x, y, ratio = global_motion(flow, (512, 1024, 3))
        self.assertAlmostEqual(x, 12, places=4)
        self.assertAlmostEqual(y, -8, places=4)
        self.assertGreater(ratio, .8)

    def test_rotation_reports_center_motion(self):
        h, w = 128, 256
        yy, xx = np.mgrid[:h, :w]
        center = np.array([(w - 1) / 2, (h - 1) / 2])
        points = np.stack((xx, yy), axis=-1) - center
        theta = .05
        rotation = np.array([[np.cos(theta), -np.sin(theta)], [np.sin(theta), np.cos(theta)]])
        flow = (points @ rotation.T - points + (2, -3)).astype(np.float32)
        x, y, _ = global_motion(flow, (h, w))
        self.assertAlmostEqual(x, 2, places=3)
        self.assertAlmostEqual(y, -3, places=3)

    def test_invalid_and_incoherent_flow(self):
        self.assertIsNone(global_motion(np.full((128, 128, 2), np.nan), (128, 128)))
        noise = np.random.default_rng(1).uniform(-50, 50, (128, 128, 2)).astype(np.float32)
        self.assertIsNone(global_motion(noise, (128, 128)))

    def test_rgb_scaling_reset_and_pair_gaps(self):
        estimator = SeaRaftEstimator.__new__(SeaRaftEstimator)
        estimator.device = torch.device('cpu')
        estimator.max_side, estimator.max_gap_ms, estimator.previous = 256, 1000, None
        class FakeFlow:
            def __call__(self, first, second, **kwargs):
                return {'flow': [torch.zeros_like(first[:, :2])]}
        estimator.model = FakeFlow()
        frame = np.full((256, 512, 3), (10, 20, 30), dtype=np.uint8)
        prepared = estimator.prepare(frame)
        self.assertEqual(tuple(prepared.shape), (1, 3, 128, 256))
        self.assertEqual(prepared[0, :, 0, 0].tolist(), [30, 20, 10])
        self.assertIsNone(estimator.update(frame, 0)['horizontal'])
        self.assertTrue(estimator.update(frame, .1)['input_ok'])
        self.assertIsNone(estimator.update(frame, 3)['horizontal'])
        estimator.reset()
        self.assertIsNone(estimator.update(frame, 3.1)['horizontal'])
        self.assertIsNone(estimator.update(frame[:200], 3.2)['horizontal'])


if __name__ == '__main__':
    unittest.main()
