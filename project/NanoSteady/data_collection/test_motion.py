"""Numerical checks against known synthetic background motion."""

import unittest

import cv2
import numpy as np

from motion import HORIZONTAL, VERTICAL, background_mask, estimate, fit_motion, has_scope, pair_contexts, prepare


class MotionTests(unittest.TestCase):
    def test_center_shift_with_rotation_and_outliers(self):
        rng = np.random.default_rng(123)
        shape = (720, 1280)
        p = rng.uniform([250, 150], [1000, 480], size=(100, 2)).astype(np.float32)
        matrix = cv2.getRotationMatrix2D((640, 360), 2, 1.01)
        matrix[:, 2] += [12, -7]
        q = p @ matrix[:, :2].T + matrix[:, 2]
        q[:20] = rng.uniform([0, 0], [1280, 720], size=(20, 2))
        label = fit_motion(p, q, shape)
        self.assertTrue(label["valid"], label)
        self.assertAlmostEqual(label[HORIZONTAL], 12, delta=.05)
        self.assertAlmostEqual(label[VERTICAL], -7, delta=.05)
        self.assertEqual(label["inlier_count"], 80)

    def test_optical_flow_recovers_original_pixel_units(self):
        rng = np.random.default_rng(42)
        image = rng.integers(0, 256, (900, 1600), dtype=np.uint8)
        image = cv2.GaussianBlur(image, (5, 5), 0)
        other = cv2.warpAffine(image, np.float32([[1, 0, 12], [0, 1, -8]]), (1600, 900))
        # A stationary foreground object must not dominate the masked estimate.
        image[400:, 690:910] = 200
        other[400:, 690:910] = 200
        result = estimate(prepare(image, 800), prepare(other, 800), image.shape)
        self.assertTrue(result["valid"], result)
        self.assertAlmostEqual(result[HORIZONTAL], 12, delta=.3)
        self.assertAlmostEqual(result[VERTICAL], -8, delta=.3)

    def test_untextured_image_is_invalid_not_zero(self):
        image = np.zeros((360, 640), np.uint8)
        result = estimate(image, image, image.shape)
        self.assertFalse(result["valid"])
        self.assertIsNone(result[HORIZONTAL])
        mask = background_mask(image.shape)
        self.assertEqual(mask[250, 320], 0)
        self.assertEqual(mask[0, 0], 0)

    def test_segments_break_on_cuts_and_time_jumps(self):
        rows = [{"frame_index": str(i), "grab_start_ns": str(t), "grab_end_ns": str(t)}
                for i, t in ((8, 0), (9, 100000000), (20, 1200000000), (21, 1300000000),
                             (22, 2300000000), (23, 2400000000))]
        contexts = pair_contexts(rows)
        self.assertEqual([c["continuous"] for c in contexts], [False, True, False, True, False, True])
        self.assertEqual(contexts[1]["dt_ms"], 100)
        self.assertNotEqual(contexts[1]["segment_id"], contexts[2]["segment_id"])

    def test_scope_ring_is_not_accepted_as_stationary_background(self):
        image = np.full((540, 960), 180, np.uint8)
        cv2.circle(image, (480, 254), 116, 15, 18)
        self.assertTrue(has_scope(image))
        label = estimate(image, image, image.shape)
        self.assertFalse(label["valid"])
        self.assertEqual(label["reason"], "scoped_view_requires_calibration")
        image[:] = 180
        cv2.circle(image, (480, 254), 20, 15, 3)
        self.assertFalse(has_scope(image))


if __name__ == "__main__":
    unittest.main()
