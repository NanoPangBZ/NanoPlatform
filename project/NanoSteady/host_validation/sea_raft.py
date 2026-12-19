"""Local SEA-RAFT inference and robust image-plane camera motion estimation."""

import argparse
import json
from pathlib import Path
import sys
import time
from unittest.mock import patch

import cv2
import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[3]
MODEL_ROOT = ROOT / "models" / "SEA-RAFT"
DEFAULT_MODEL = MODEL_ROOT / "Tartan-C-T432x960-S" / "model.safetensors"


def global_motion(flow, original_shape):
    """Fit a similarity transform; return displacement at the image center."""
    h, w = flow.shape[:2]
    yy, xx = np.mgrid[4:h-4:8, 4:w-4:8]
    points = np.column_stack((xx.ravel(), yy.ravel())).astype(np.float32)
    vectors = flow[yy, xx].reshape(-1, 2)
    valid = np.isfinite(vectors).all(axis=1)
    points, vectors = points[valid], vectors[valid]
    if len(points) < 12:
        return None
    matrix, inliers = cv2.estimateAffinePartial2D(
        points, points + vectors, method=cv2.RANSAC,
        ransacReprojThreshold=1.5, maxIters=2000, confidence=.99)
    if matrix is None or inliers is None or not np.isfinite(matrix).all():
        return None
    ratio = float(inliers.mean())
    if ratio < .5 or inliers.sum() < 12:
        return None
    center = np.array([(w - 1) / 2, (h - 1) / 2])
    displacement = matrix[:, :2] @ center + matrix[:, 2] - center
    oh, ow = original_shape[:2]
    return float(displacement[0] * ow / w), float(displacement[1] * oh / h), ratio


class SeaRaftEstimator:
    def __init__(self, model_path=DEFAULT_MODEL, device="auto", max_side=640, max_gap_ms=1000):
        source = MODEL_ROOT / "source"
        if not (source / "core" / "raft.py").is_file():
            raise ValueError(f"SEA-RAFT 官方代码不存在：{source}")
        sys.path.insert(0, str(source / "core"))
        from raft import RAFT
        from extractor import ResNetFPN
        from safetensors.torch import load_file

        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu") if device == "auto" else torch.device(device)
        if self.device.type == "cuda" and not torch.cuda.is_available():
            raise ValueError("CUDA 不可用，请使用 --device cpu")
        config = json.loads((source / "config" / "eval" / "sintel-S.json").read_text())
        # The complete checkpoint replaces every parameter/buffer. Skip the
        # upstream ImageNet initialization so local loading never downloads it.
        with patch.object(ResNetFPN, "_init_weights", lambda *_: None):
            self.model = RAFT(argparse.Namespace(**config))
        state = load_file(str(model_path))
        # Safetensors omits duplicate names for BasicBlock.bn3, which is also
        # registered as downsample[1] in the official architecture.
        for key in self.model.state_dict():
            if key not in state and ".downsample.1." in key:
                alias = key.replace(".downsample.1.", ".bn3.")
                if alias in state:
                    state[key] = state[alias]
        self.model.load_state_dict(state, strict=True)
        self.model.to(self.device).eval()
        self.max_side, self.max_gap_ms = max_side, max_gap_ms
        self.previous = None

    def reset(self):
        self.previous = None

    def prepare(self, frame):
        h, w = frame.shape[:2]
        scale = min(1., self.max_side / max(h, w))
        # >=128 pixels per axis keeps the four-level correlation pyramid valid.
        ih, iw = max(128, round(h * scale)), max(128, round(w * scale))
        rgb = cv2.cvtColor(cv2.resize(frame, (iw, ih), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
        return torch.from_numpy(np.ascontiguousarray(rgb.transpose(2, 0, 1))).unsqueeze(0).to(self.device, dtype=torch.float32)

    def update(self, frame, timestamp):
        started = time.perf_counter()
        current = (self.prepare(frame), frame.shape, timestamp)
        previous, self.previous = self.previous, current
        result = dict(timestamp=timestamp, horizontal=None, vertical=None, magnitude=None,
                      direction=None, dt_ms=None, processing_ms=None, input_ok=False, reason="等待第二帧")
        if previous is None:
            return result
        dt = (timestamp - previous[2]) * 1000
        result["dt_ms"] = dt
        if previous[1] != frame.shape:
            return dict(result, reason="区域尺寸变化，已重建帧对")
        if dt <= 0 or dt > self.max_gap_ms:
            return dict(result, reason="采样间隔异常，已重建帧对")
        with torch.inference_mode():
            output = self.model(previous[0], current[0], test_mode=True)
            flow = output["flow"][-1][0].permute(1, 2, 0).cpu().numpy()
        motion = global_motion(flow, frame.shape)
        cost = (time.perf_counter() - started) * 1000
        if motion is None:
            return dict(result, reason="全局运动不一致，无法可靠估计", processing_ms=cost)
        x, y, ratio = motion
        magnitude = float(np.hypot(x, y))
        return dict(result, horizontal=x, vertical=y, magnitude=magnitude,
                    direction=float(np.degrees(np.arctan2(y, x)) % 360) if magnitude else None,
                    input_ok=True, processing_ms=cost,
                    reason=f"SEA-RAFT · {self.device} · 全局运动内点 {ratio:.0%}（非精度保证）")
