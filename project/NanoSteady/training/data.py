"""Audited real frame pairs and on-the-fly synthetic motion, split before augmentation."""

from collections import defaultdict
import csv
import hashlib
import json
from pathlib import Path
import random
import sys

import cv2
import numpy as np
import torch
from torch.utils.data import Dataset

from model import HEIGHT, OUTPUT_SCALE, WIDTH

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "data_collection"))
from motion import HORIZONTAL, VERTICAL, background_mask, pair_contexts


MASK = background_mask((HEIGHT, WIDTH)) > 0


def preprocess(pair):
    result = (pair.astype(np.float32) - 128) / 128
    result[:, ~MASK] = 0
    return result


def collect(session, reviewed_only=False, block_size=300):
    session = Path(session).resolve()
    csv_bytes = (session / "frames.csv").read_bytes()
    label_bytes = (session / "displacement_labels.json").read_bytes()
    with (session / "frames.csv").open(encoding="utf-8-sig", newline="") as file:
        frames = list(csv.DictReader(file))
    labels = json.loads(label_bytes)
    if labels.get("version") != 2 or labels.get("reference") != "previous_frame":
        raise ValueError("训练要求 v2 previous_frame 标签")
    if labels["frames"] != [[f["frame_index"], f["file"]] for f in frames]:
        raise ValueError("标注与帧索引不一致")
    contexts = pair_contexts(frames)
    pairs = []
    for index in range(1, len(frames)):
        label = labels["labels"].get(str(index), {})
        if not label.get("valid") or not contexts[index]["continuous"]:
            continue
        if reviewed_only and not label.get("reviewed"):
            continue
        dt = contexts[index]["dt_ms"]
        target = [label.get(HORIZONTAL), label.get(VERTICAL)]
        if dt is None or dt <= 0 or any(value is None or not np.isfinite(value) for value in target):
            continue
        segment = contexts[index]["segment_id"]
        segment_start = int(segment.split("_")[-1])
        pair = {"index": index, "frame_index": frames[index]["frame_index"],
                "reference_frame_index": frames[index - 1]["frame_index"],
                "current": frames[index]["file"], "previous": frames[index - 1]["file"],
                "segment_id": segment, "group": segment_start // block_size,
                "dt_ms": dt, "target_px": target, "reviewed": bool(label.get("reviewed"))}
        for name in ("previous", "current"):
            path = (session / pair[name]).resolve()
            if not path.is_relative_to(session) or not path.is_file():
                raise ValueError(f"无效图像路径：{path}")
        pairs.append(pair)
    if not pairs:
        raise ValueError("没有满足条件的有效连续帧对；尚无人工确认标签时请不要启用 --reviewed-only")
    fingerprint = hashlib.sha256(csv_bytes + label_bytes).hexdigest()
    return session, pairs, {"sha256": fingerprint, "valid_pairs": len(pairs), "frames": len(frames),
                            "human_reviewed_pairs": sum(pair["reviewed"] for pair in pairs),
                            "reference": labels["reference"], "label_version": 2}


def split_pairs(pairs):
    """Chronological coarse blocks; keep every segment and source frame disjoint."""
    groups = defaultdict(list)
    for pair in pairs:
        groups[pair["group"]].append(pair)
    keys = sorted(groups)
    if len(keys) < 3:
        raise ValueError("至少需要 3 个时间分组；请补充数据或调整 --block-size")
    total = len(pairs)
    first = min(range(1, len(keys) - 1), key=lambda i: abs(sum(len(groups[k]) for k in keys[:i]) - .70 * total))
    second = min(range(first + 1, len(keys)), key=lambda i: abs(sum(len(groups[k]) for k in keys[first:i]) - .15 * total))
    result = {name: [p for key in subset for p in groups[key]]
              for name, subset in zip(("train", "val", "test"), (keys[:first], keys[first:second], keys[second:]))}
    sources = [{p[name] for p in subset for name in ("previous", "current")} for subset in result.values()]
    if any(sources[a] & sources[b] for a in range(3) for b in range(a + 1, 3)):
        raise ValueError("数据划分共享原始帧，已停止以避免泄漏")
    return result


def load_images(session, splits):
    names = sorted({p[key] for subset in splits.values() for p in subset for key in ("previous", "current")})
    images, sizes, checksums = {}, {}, {}
    for i, name in enumerate(names):
        content = (session / name).read_bytes()
        image = cv2.imdecode(np.frombuffer(content, np.uint8), cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise ValueError(f"无法读取图像：{name}")
        sizes[name] = (image.shape[1], image.shape[0])
        images[name] = cv2.resize(image, (WIDTH, HEIGHT), interpolation=cv2.INTER_AREA)
        checksums[name] = hashlib.sha256(content).hexdigest()
        if i % 100 == 0 or i == len(names) - 1:
            print(f"\r准备图像 {i + 1}/{len(names)}", end="", flush=True)
    print()
    for subset in splits.values():
        for pair in subset:
            if sizes[pair["previous"]] != sizes[pair["current"]]:
                raise ValueError("有效帧对图像尺寸不一致")
            pair["size"] = list(sizes[pair["current"]])
    return images, checksums


class RealPairs(Dataset):
    def __init__(self, pairs, images, augment=False):
        self.pairs, self.images, self.augment = pairs, images, augment

    def __len__(self):
        return len(self.pairs)

    def __getitem__(self, index):
        pair = self.pairs[index]
        image = np.stack((self.images[pair["previous"]], self.images[pair["current"]]))
        target = np.array(pair["target_px"], np.float32) * np.array([WIDTH, HEIGHT]) / np.array(pair["size"]) / OUTPUT_SCALE
        if self.augment:
            if random.random() < .5:
                image = image[:, :, ::-1].copy()
                target[0] *= -1
            gain, offset = random.uniform(.9, 1.1), random.uniform(-8, 8)
            image = np.clip(image.astype(np.float32) * gain + offset, 0, 255)
        return (torch.from_numpy(preprocess(image)), torch.tensor([pair["dt_ms"] / 200], dtype=torch.float32),
                torch.tensor(target, dtype=torch.float32), torch.tensor(pair["size"], dtype=torch.float32))


class SyntheticPairs(Dataset):
    def __init__(self, images, count, seed, augment=True):
        self.images = list(images)
        self.count, self.seed, self.epoch, self.augment = count, seed, 0, augment

    def __len__(self):
        return self.count

    def __getitem__(self, index):
        rng = np.random.default_rng(self.seed + self.epoch * self.count + index)
        source = self.images[int(rng.integers(len(self.images)))].copy()
        dx, dy = rng.uniform(-11, 11, 2)
        matrix = cv2.getRotationMatrix2D((WIDTH / 2, HEIGHT / 2), float(rng.uniform(-1.5, 1.5)), float(rng.uniform(.98, 1.02)))
        matrix[:, 2] += [dx, dy]
        target = cv2.warpAffine(source, matrix, (WIDTH, HEIGHT), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)
        pair = np.stack((source, target)).astype(np.float32)
        if self.augment:
            pair = np.clip(pair * rng.uniform(.8, 1.2) + rng.uniform(-12, 12), 0, 255)
            pair += rng.normal(0, 1.5, pair.shape).astype(np.float32)
            # Independent transient foreground patches: never encode the target in the mask.
            if rng.random() < .2:
                side = int(rng.integers(2))
                x, y = int(rng.integers(35, 120)), int(rng.integers(20, 55))
                pair[side, y:y + 6, x:x + 8] = rng.uniform(0, 255)
        return (torch.from_numpy(preprocess(pair)), torch.tensor([rng.uniform(.45, 1.2)], dtype=torch.float32),
                torch.tensor([dx / OUTPUT_SCALE, dy / OUTPUT_SCALE], dtype=torch.float32),
                torch.tensor([WIDTH, HEIGHT], dtype=torch.float32))
