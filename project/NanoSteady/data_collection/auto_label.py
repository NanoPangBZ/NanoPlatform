"""Automatically label background shifts, preserving reviewed/manual annotations."""

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path

import cv2
import numpy as np

from annotate import Labels
from motion import EXCLUDE, HORIZONTAL, ROI, VERTICAL, estimate, invalid, prepare


def read_image(path):
    image = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError(f"无法读取图像：{path}")
    return image


def preview(labels, folder):
    candidates = [(int(key), label) for key, label in labels.labels.items()
                  if int(key) > 0 and labels.contexts[int(key)]["continuous"]]
    failed = [item for item in candidates if not item[1]["valid"]][:12]
    valid = [item for item in candidates if item[1]["valid"]]
    valid.sort(key=lambda item: abs(item[1][HORIZONTAL]) + abs(item[1][VERTICAL]))
    if valid:
        valid = [valid[i] for i in np.linspace(0, len(valid) - 1, min(12, len(valid)), dtype=int)]
    tiles = []
    for index, label in failed + valid:
        left = read_image(labels.folder / labels.frames[index - 1]["file"])
        right = read_image(labels.folder / labels.frames[index]["file"])
        h, w = left.shape
        left = cv2.cvtColor(cv2.resize(left, (480, 270)), cv2.COLOR_GRAY2BGR)
        right = cv2.cvtColor(cv2.resize(right, (480, 270)), cv2.COLOR_GRAY2BGR)
        for point in label.get("points", []):
            color = (80, 220, 80) if point.get("inlier", True) else (0, 120, 255)
            for image, name in ((left, "previous"), (right, "current")):
                x, y = point[name]
                cv2.circle(image, (round(x / w * 480), round(y / h * 270)), 2, color, -1)
        tile = np.hstack((left, right))
        tile = cv2.copyMakeBorder(tile, 28, 0, 0, 0, cv2.BORDER_CONSTANT)
        text = f"{labels.frames[index - 1]['frame_index']} -> {labels.frames[index]['frame_index']}  "
        text += f"H={label.get(HORIZONTAL)} V={label.get(VERTICAL)} valid={label['valid']} {label.get('reason', '')}"
        cv2.putText(tile, text[:125], (7, 20), cv2.FONT_HERSHEY_SIMPLEX, .48, (0, 230, 255), 1)
        tiles.append(tile)
    if tiles:
        cv2.imencode(".jpg", np.vstack(tiles))[1].tofile(str(folder / "preview.jpg"))


def run(session, max_width=960):
    labels = Labels(session)
    names = ("frames.csv", "displacement_labels.json", "displacement_labels.csv")
    before = {name: (labels.folder / name).read_bytes() if (labels.folder / name).exists() else None for name in names}
    previous, previous_shape = None, None
    preserved = 0
    for index, frame in enumerate(labels.frames):
        image = read_image(labels.folder / frame["file"])
        current = prepare(image, max_width)
        existing = labels.labels.get(str(index))
        if existing and (existing.get("reviewed") or existing.get("source") == "legacy_single_point"):
            preserved += 1
        elif not labels.contexts[index]["continuous"]:
            labels.labels[str(index)] = invalid("segment_start", source="auto_boundary")
        elif previous_shape != image.shape:
            labels.labels[str(index)] = invalid("image_size_changed")
        else:
            label = estimate(previous, current, image.shape)
            label["updated_at"] = datetime.now().astimezone().isoformat()
            labels.labels[str(index)] = label
        previous, previous_shape = current, image.shape
        if index % 50 == 0 or index == len(labels.frames) - 1:
            print(f"\r自动标注 {index + 1}/{len(labels.frames)}", end="", flush=True)
    # A concurrently open editor must never have its newer changes overwritten.
    for name, content in before.items():
        path = labels.folder / name
        now = path.read_bytes() if path.exists() else None
        if now != content:
            raise RuntimeError(f"分析期间 {name} 已变化，未写入标注；请关闭标注窗口后重试")
    backup = labels.backup("auto_label")
    labels.migration_pending = False  # The explicit backup already contains v1 files.
    try:
        labels.persist()
        labels.export()
    except BaseException:
        for name, content in before.items():
            path = labels.folder / name
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(content)
        raise
    report_folder = labels.folder / "analysis" / ("auto_label_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
    report_folder.mkdir(parents=True, exist_ok=False)
    counts = Counter(label.get("reason", "") or "valid" for label in labels.labels.values())
    report = {"version": 2, "frames": len(labels.frames),
              "valid": sum(label["valid"] for label in labels.labels.values()),
              "invalid": sum(not label["valid"] for label in labels.labels.values()),
              "segments": len({context["segment_id"] for context in labels.contexts}),
              "preserved_manual_or_reviewed": preserved, "reasons": dict(counts),
              "backup": str(backup), "working_max_width": max_width,
              "feature_roi_ltrb": ROI, "exclude_ltrb": EXCLUDE,
              "scope_policy": "large central scope lenses are invalid until a separate lens ROI/projection is calibrated",
              "meaning": "estimated background shift at image center; +x right, +y down; original pixels",
              "confidence": "diagnostic quality score, not a calibrated probability",
              "caveats": "Heuristic background mask can include animations or scope edges. Valid means numerical checks passed, not human-confirmed truth."}
    (report_folder / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    preview(labels, report_folder)
    print(f"\n完成：{report['valid']} 帧有效估计，{report['invalid']} 帧无效或片段起点，{report['segments']} 个连续片段。")
    print(f"备份：{backup}\n报告：{report_folder / 'report.json'}")
    return report_folder


def main():
    parser = argparse.ArgumentParser(description="自动标注背景水平/垂直位移，并备份已有标注")
    parser.add_argument("session", type=Path, help="含 frames.csv 的会话目录；运行时请关闭标注窗口")
    parser.add_argument("--max-width", type=int, default=960, help="工作图像最大宽度，结果换算回原始像素")
    args = parser.parse_args()
    if args.max_width < 320:
        parser.error("--max-width 至少为 320")
    run(args.session, args.max_width)


if __name__ == "__main__":
    main()
