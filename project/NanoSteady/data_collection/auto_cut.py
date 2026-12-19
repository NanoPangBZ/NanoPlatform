"""Preview/apply inactive-frame cuts using an explicitly calibrated ammo HUD profile."""

import argparse
import base64
import csv
from datetime import datetime
import json
from pathlib import Path

import cv2
import numpy as np

from annotate import Labels
from nanosteady_paths import AMMO_PROFILE


def glyphs(image, roi, threshold):
    h, w = image.shape[:2]
    left, top, right, bottom = roi
    crop = image[round(top * h):round(bottom * h), round(left * w):round(right * w)]
    if not crop.size:
        return []
    b, g, r = cv2.split(crop)
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    neutral = crop.max(2).astype(int) - crop.min(2).astype(int) < 65
    mask = (((gray > threshold) & neutral) | ((r > 130) & (g < 90) & (b < 90))).astype(np.uint8) * 255
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    boxes = sorted((int(x), int(y), int(cw), int(ch)) for x, y, cw, ch, area in stats[1:]
                   if ch >= crop.shape[0] * .48 and 2 <= cw <= crop.shape[1] * .55 and area >= 15)
    if not 1 <= len(boxes) <= 2:
        return []
    result = []
    for x, y, cw, ch in boxes:
        scale = min(20 / cw, 36 / ch)
        dw, dh = max(1, round(cw * scale)), max(1, round(ch * scale))
        patch = cv2.resize(mask[y:y + ch, x:x + cw], (dw, dh), interpolation=cv2.INTER_NEAREST)
        normalized = np.zeros((40, 24), np.uint8)
        normalized[(40 - dh) // 2:(40 - dh) // 2 + dh, (24 - dw) // 2:(24 - dw) // 2 + dw] = patch
        result.append(normalized)
    return result


class AmmoReader:
    def __init__(self, path):
        if not Path(path).is_file():
            raise ValueError(f"未找到本地 HUD 配置：{path}；请通过 --profile 指定配置。配置属于私有数据，不随仓库提交。")
        self.profile = json.loads(Path(path).read_text(encoding="utf-8"))
        if self.profile.get("version") != 1:
            raise ValueError("不支持的 HUD 配置版本")
        self.templates = {}
        for digit, samples in self.profile["digits"].items():
            self.templates[digit] = [cv2.imdecode(np.frombuffer(base64.b64decode(s), np.uint8), 0) > 0 for s in samples]
        self.masks = np.stack([mask for samples in self.templates.values() for mask in samples])
        self.sizes = np.count_nonzero(self.masks, axis=(1, 2))
        self.digit_indices = {}
        offset = 0
        for digit, samples in self.templates.items():
            self.digit_indices[digit] = slice(offset, offset + len(samples))
            offset += len(samples)

    def read(self, image):
        best = (None, 0.0)
        for threshold in (85, 110, 130, 155, 180):
            chars = glyphs(image, self.profile["roi_ltrb"], threshold)
            if not chars:
                continue
            text, confidence = "", 1.0
            for char in chars:
                mask = char > 0
                intersection = np.count_nonzero(self.masks & mask, axis=(1, 2))
                similarities = intersection / np.maximum(1, self.sizes + np.count_nonzero(mask) - intersection)
                scores = [(float(similarities[indices].max()), digit) for digit, indices in self.digit_indices.items()]
                scores.sort(reverse=True)
                if scores[0][0] - scores[1][0] < .06:
                    confidence = 0
                    break
                text += scores[0][1]
                confidence = min(confidence, scores[0][0])
            if text and confidence > best[1] and int(text) <= self.profile["max_ammo"]:
                best = (int(text), confidence)
        return best if best[1] >= .64 else (None, best[1])


def original_frames(session, current):
    """Recover original temporal context, including completed manual deletions."""
    frames = {frame["file"]: dict(frame, path=str(session / frame["file"]), deleted=False) for frame in current}
    completed = []
    for journal in sorted((session / "deleted_frames").glob("*/deletion.json")):
        data = json.loads(journal.read_text(encoding="utf-8"))
        if data["status"] != "complete":
            continue
        if data.get("source", "manual") == "manual":
            completed.append(data)
        for frame in data["deleted"]:
            if frame["file"] not in frames:
                path = (journal.parent / frame["file"]).resolve()
                if not path.is_relative_to(journal.parent.resolve()):
                    raise ValueError("回收目录图像路径无效")
                frames[frame["file"]] = dict(frame, path=str(path), deleted=True)
    return sorted(frames.values(), key=lambda frame: int(frame["frame_index"])), completed


def active_mask(readings, max_gap=2, lead=2, tail=1):
    """Decrease events, brief interruptions, and padded boundaries."""
    active = [False] * len(readings)
    previous = None
    for i, value in enumerate(readings):
        if value is None:
            continue
        if previous is not None:
            j, before = previous
            if i - j <= max_gap + 1 and 0 < before - value <= 12:
                for k in range(max(0, j + 1 - lead), min(len(readings), i + tail + 1)):
                    active[k] = True
        previous = i, value
    events = [i for i, flag in enumerate(active) if flag]
    for first, last in zip(events, events[1:]):
        if last - first <= max_gap + 1:
            for i in range(first, last + 1):
                active[i] = True
    return active


def group_ranges(current, proposed):
    ranges, group = [], []
    for frame in current:
        if frame["file"] in proposed:
            group.append(frame)
        elif group:
            ranges.append({"first": group[0]["frame_index"], "last": group[-1]["frame_index"], "count": len(group)})
            group = []
    if group:
        ranges.append({"first": group[0]["frame_index"], "last": group[-1]["frame_index"], "count": len(group)})
    return ranges


def analyze(session, profile, output=None, min_cut=5):
    labels = Labels(session)
    session = labels.folder
    reader = AmmoReader(profile)
    frames, history = original_frames(session, labels.frames)
    # Only the prefix actually traversed by manual cuts supplies comparison data.
    reviewed_end = max((int(row["frame_index"]) for batch in history for row in batch["deleted"]), default=-1)
    rows, readings = [], []
    for i, frame in enumerate(frames):
        image = cv2.imdecode(np.fromfile(frame["path"], np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError(f"无法读取图像：{frame['path']}")
        ammo, confidence = reader.read(image)
        readings.append(ammo)
        rows.append(dict(frame_index=frame["frame_index"], file=frame["file"], ammo=ammo,
                         confidence=round(confidence, 4), manually_deleted=frame["deleted"]))
        if i % 100 == 0 or i == len(frames) - 1:
            print(f"\r分析 {i + 1}/{len(frames)}", end="", flush=True)
    active = active_mask(readings)
    proposed = set()
    comparison = {"reviewed_prefix_end": reviewed_end, "deleted_and_predicted_inactive": 0,
                  "deleted_but_predicted_active_or_unknown": 0, "kept_but_predicted_inactive": 0,
                  "kept_and_predicted_active_or_unknown": 0}
    for i, row in enumerate(rows):
        # Ambiguous OCR is retained for manual review rather than automatically cut.
        inactive = not active[i] and readings[i] is not None
        row["classification"] = "shooting_or_tail" if active[i] else "inactive" if inactive else "unknown_keep"
        row["protected_reviewed_prefix"] = int(row["frame_index"]) <= reviewed_end
        row["proposed_delete"] = bool(inactive and not row["manually_deleted"] and not row["protected_reviewed_prefix"])
        if row["proposed_delete"]:
            proposed.add(row["file"])
        if row["protected_reviewed_prefix"]:
            key = ("deleted_and_predicted_inactive" if inactive else "deleted_but_predicted_active_or_unknown") if row["manually_deleted"] else (
                "kept_but_predicted_inactive" if inactive else "kept_and_predicted_active_or_unknown")
            comparison[key] += 1
    ranges = [item for item in group_ranges(labels.frames, proposed) if item["count"] >= min_cut]
    proposed = set()
    ids = [frame["frame_index"] for frame in labels.frames]
    for item in ranges:
        start, stop = ids.index(item["first"]), ids.index(item["last"]) + 1
        proposed.update(frame["file"] for frame in labels.frames[start:stop])
    for row in rows:
        row["proposed_delete"] = row["file"] in proposed
    output = Path(output).resolve() if output else session / "analysis" / ("auto_cut_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
    output.mkdir(parents=True, exist_ok=False)
    report = {"version": 1, "session": str(session), "manifest": labels.manifest,
              "rule": "ammo decreases; bridge <=2 frames; retain 2 lead and 1 tail frames; unknown OCR retained; reviewed prefix protected",
              "limitations": "Ammo change indicates firing, not proof of ADS. Fixed HUD layout; scope/weapon changes may cause unknown results.",
              "profile": str(Path(profile).resolve()), "comparison": comparison,
              "current_frames": len(labels.frames), "proposed_frames": len(proposed),
              "minimum_cut_frames": min_cut,
              "unknown_frames": sum(row["classification"] == "unknown_keep" for row in rows),
              "ranges": ranges}
    report_path = output / "report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    with (output / "frames.csv").open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    previews = []
    for item in ranges[:60]:
        start, stop = ids.index(item["first"]), ids.index(item["last"])
        middle = labels.frames[(start + stop) // 2]
        image = cv2.imdecode(np.fromfile(str(session / middle["file"]), np.uint8), cv2.IMREAD_COLOR)
        image = cv2.resize(image, (320, 180))
        image = cv2.copyMakeBorder(image, 25, 0, 0, 0, cv2.BORDER_CONSTANT)
        cv2.putText(image, f"{item['first']}..{item['last']} ({item['count']})", (6, 18), cv2.FONT_HERSHEY_SIMPLEX, .5, (0, 220, 255), 1)
        previews.append(image)
    if previews:
        while len(previews) % 4:
            previews.append(np.zeros_like(previews[0]))
        sheet = np.vstack([np.hstack(previews[i:i + 4]) for i in range(0, len(previews), 4)])
        cv2.imencode(".jpg", sheet)[1].tofile(str(output / "preview.jpg"))
    print(f"\n候选移除 {len(proposed)}/{len(labels.frames)} 帧，{len(report['ranges'])} 个区间；尚未删除。")
    print(json.dumps(comparison, ensure_ascii=False))
    print(f"报告：{report_path}")
    return report_path


def apply_report(session, report_path):
    labels = Labels(session)
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    if report.get("version") != 1 or Path(report["session"]).resolve() != labels.folder or report["manifest"] != labels.manifest:
        raise ValueError("报告与当前会话不一致或索引已经变化，请重新分析")
    ranges = report["ranges"]
    selected = set()
    for item in ranges:
        first, stop = labels.deletion_range(item["first"], item["last"])
        if stop - first != item["count"] or selected.intersection(range(first, stop)):
            raise ValueError("报告区间数量有误或重叠")
        selected.update(range(first, stop))
    if len(selected) != report["proposed_frames"] or len(labels.frames) - len(selected) < 2:
        raise ValueError("报告帧数不一致，或删除后不足两帧")
    # Each interval uses the same backed-up, reversible operation as manual cuts.
    for item in reversed(ranges):
        count, invalidated, recycle = labels.delete_range(item["first"], item["last"], origin="auto_cut")
        print(f"移除 {item['first']}..{item['last']}：{count} 帧；失效标注 {invalidated}；回收目录 {recycle}")
    print(f"完成，剩余 {len(labels.frames)} 帧。")


def main():
    parser = argparse.ArgumentParser(description="识别非射击片段；默认仅生成报告，--apply 显式执行回收删除")
    parser.add_argument("session", type=Path, help="采集会话目录")
    parser.add_argument("--profile", type=Path, default=AMMO_PROFILE)
    parser.add_argument("--output", type=Path, help="新建的报告目录")
    parser.add_argument("--min-cut", type=int, default=5, help="候选删除段的最少帧数（默认 5）")
    parser.add_argument("--apply", type=Path, metavar="REPORT", help="执行已生成的 report.json；数据索引必须未变化")
    args = parser.parse_args()
    if args.min_cut < 1:
        parser.error("--min-cut 必须大于 0")
    if args.apply:
        apply_report(args.session, args.apply)
    else:
        analyze(args.session, args.profile, args.output, args.min_cut)


if __name__ == "__main__":
    main()
