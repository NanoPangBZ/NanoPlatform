"""Run the exported model on one captured consecutive pair, without mouse output."""

import argparse
import csv
import json
from pathlib import Path
import sys

import cv2
import numpy as np
import torch

from data import preprocess
from model import WIDTH, HEIGHT, decode
from motion import has_scope, pair_contexts, prepare


def infer(model_path, session, frame_index):
    session = Path(session).resolve()
    with (session / "frames.csv").open(encoding="utf-8-sig", newline="") as file:
        frames = list(csv.DictReader(file))
    index = next((i for i, frame in enumerate(frames) if frame["frame_index"] == str(frame_index)), None)
    if index is None:
        raise ValueError("原始帧序号不存在")
    context = pair_contexts(frames)[index]
    result = {"frame_index": frame_index, "reference_frame_index": frames[index - 1]["frame_index"] if index else None,
              "segment_id": context["segment_id"], "dt_ms": context["dt_ms"], "valid": False,
              "horizontal_shift_px": None, "vertical_shift_px": None, "magnitude_px": None,
              "direction_deg": None, "model_version": "motion_v1"}
    if not context["continuous"] or context["dt_ms"] is None or context["dt_ms"] <= 0:
        return dict(result, reason="noncontinuous_or_missing_time")
    images = []
    for i in (index - 1, index):
        path = (session / frames[i]["file"]).resolve()
        if not path.is_relative_to(session):
            raise ValueError("图片路径超出会话目录")
        image = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise ValueError(f"无法读取图像：{path}")
        images.append(image)
    if images[0].shape != images[1].shape:
        return dict(result, reason="image_size_changed")
    if any(has_scope(prepare(image)) for image in images):
        return dict(result, reason="scoped_view_requires_calibration")
    sizes = torch.tensor([[images[1].shape[1], images[1].shape[0]]], dtype=torch.float32)
    pair = np.stack([cv2.resize(image, (WIDTH, HEIGHT), interpolation=cv2.INTER_AREA) for image in images])
    model = torch.jit.load(str(model_path), map_location="cpu").eval()
    with torch.inference_mode():
        output = model(torch.from_numpy(preprocess(pair))[None], torch.tensor([[context["dt_ms"] / 200]], dtype=torch.float32))
        displacement = decode(output, sizes)[0].numpy()
    if not np.isfinite(displacement).all():
        return dict(result, reason="nonfinite_prediction")
    x, y = map(float, displacement)
    magnitude = float(np.hypot(x, y))
    result.update(horizontal_shift_px=x, vertical_shift_px=y, magnitude_px=magnitude,
                  direction_deg=float(np.degrees(np.arctan2(y, x)) % 360) if magnitude > 0 else None,
                  valid=True, reason="", validity_note="Input checks only; prediction is not human-verified.")
    return result


def main():
    parser = argparse.ArgumentParser(description="NanoSteady 离线双帧位移推理")
    parser.add_argument("model", type=Path, help="训练生成的 model_float32.ts")
    parser.add_argument("session", type=Path)
    parser.add_argument("--frame-index", required=True, type=int)
    args = parser.parse_args()
    torch.set_num_threads(4)
    print(json.dumps(infer(args.model, args.session, args.frame_index), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
