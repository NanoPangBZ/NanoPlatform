"""Training shape, unit, split and augmentation correctness checks."""

import random
import unittest
from unittest.mock import patch

import numpy as np
import torch

from data import MASK, RealPairs, SyntheticPairs, preprocess, split_pairs
from model import MotionNet, decode
from train import metrics


class TrainingTests(unittest.TestCase):
    def test_network_shape_parameters_and_backward(self):
        model = MotionNet()
        output = model(torch.zeros(2, 2, 96, 160), torch.ones(2, 1))
        self.assertEqual(tuple(output.shape), (2, 2))
        self.assertEqual(sum(p.numel() for p in model.parameters()), 39254)
        output.square().mean().backward()
        self.assertTrue(all(torch.isfinite(p.grad).all() for p in model.parameters() if p.grad is not None))

    def test_decode_original_pixels_and_mask(self):
        values = torch.tensor([[.5, -.25]])
        result = decode(values, torch.tensor([[2560, 1440]]))
        np.testing.assert_allclose(result.numpy(), [[128, -60]])
        pair = preprocess(np.full((2, 96, 160), 255, np.uint8))
        self.assertTrue(np.all(pair[:, ~MASK] == 0))
        self.assertTrue(np.all(pair[:, MASK] > 0))

    def test_temporal_splits_do_not_share_frames(self):
        pairs = [{"group": group, "previous": f"{group}/a", "current": f"{group}/b"} for group in range(10)]
        result = split_pairs(pairs)
        self.assertEqual([len(result[k]) for k in ("train", "val", "test")], [7, 1, 2])
        pairs[-1]["current"] = pairs[0]["previous"]
        with self.assertRaises(ValueError):
            split_pairs(pairs)

    def test_horizontal_flip_changes_only_horizontal_target(self):
        pair = {"previous": "a", "current": "b", "target_px": [32, -15], "size": [2560, 1440], "dt_ms": 160}
        images = {key: np.zeros((96, 160), np.uint8) for key in ("a", "b")}
        plain = RealPairs([pair], images)[0]
        with patch("data.random.random", return_value=0), patch("data.random.uniform", side_effect=[1, 0]):
            flipped = RealPairs([pair], images, augment=True)[0]
        self.assertAlmostEqual(float(plain[2][0]), -float(flipped[2][0]))
        self.assertAlmostEqual(float(plain[2][1]), float(flipped[2][1]))

    def test_synthetic_validation_is_repeatable_and_epoch_changes_training(self):
        image = np.random.default_rng(4).integers(0, 256, (96, 160), dtype=np.uint8)
        data = SyntheticPairs([image], 10, 123)
        a, b = data[3], data[3]
        self.assertTrue(all(torch.equal(x, y) for x, y in zip(a, b)))
        data.epoch = 1
        self.assertFalse(torch.equal(a[2], data[3][2]))

    def test_metrics_in_original_units(self):
        result = metrics(np.array([[3, 4], [0, 0]]), np.zeros((2, 2)))
        self.assertEqual(result["mean_epe_px"], 2.5)
        self.assertEqual(result["horizontal_mae_px"], 1.5)


if __name__ == "__main__":
    torch.set_num_threads(2)
    unittest.main()
