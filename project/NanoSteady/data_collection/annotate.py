"""Review horizontal/vertical background shifts, with multi-point manual correction."""

import argparse
import base64
import csv
from datetime import datetime
import json
import math
from pathlib import Path
import shutil
import sys
import time
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

import cv2
import numpy as np

from motion import HORIZONTAL, VERTICAL, EXCLUDE, ROI, estimate, fit_motion, pair_contexts, prepare
from waveforms import WaveformPanel, finite

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nanosteady_paths import DATASETS_DIR, REPOSITORY_ROOT


def number(value):
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("水平、垂直位移必须是有限数值")
    return result


class Labels:
    def __init__(self, folder):
        self.folder = Path(folder).resolve()
        with (self.folder / "frames.csv").open(encoding="utf-8-sig", newline="") as file:
            self.frames = list(csv.DictReader(file))
        if len(self.frames) < 2:
            raise ValueError("至少需要两帧")
        paths = []
        ids = []
        for frame in self.frames:
            path = (self.folder / frame["file"]).resolve()
            if not path.is_relative_to(self.folder) or not path.is_file():
                raise ValueError(f"无效或缺失的图像：{frame['file']}")
            paths.append(frame["file"])
            ids.append(frame["frame_index"])
        if len(set(paths)) != len(paths) or len(set(ids)) != len(ids):
            raise ValueError("frames.csv 中存在重复文件或帧序号")
        self.manifest = [[frame["frame_index"], frame["file"]] for frame in self.frames]
        self.path = self.folder / "displacement_labels.json"
        self.labels = {}
        self.cursor = 1
        self.history = []
        self.migration_pending = False
        self._context_frames = None
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if (data.get("version") not in (1, 2) or data.get("reference") != "previous_frame"
                    or data.get("frames") != self.manifest):
                raise ValueError("已有标注的版本、参考方式或帧列表与当前数据不一致")
            self.labels = data["labels"]
            for key, label in self.labels.items():
                if not key.isdigit() or not 0 <= int(key) < len(self.frames):
                    raise ValueError("已有标注的帧位置无效")
                self.labels[key] = self.normalize(int(key), label, legacy=data["version"] == 1)
            self.migration_pending = data["version"] == 1
            self.cursor = max(1, min(int(data.get("cursor", 1)), len(self.frames) - 1))

    @property
    def contexts(self):
        if self._context_frames is not self.frames:
            self._contexts = pair_contexts(self.frames)
            self._context_frames = self.frames
        return self._contexts

    def normalize(self, index, label, legacy=False):
        label = dict(label)
        if "dx" in label:
            label[HORIZONTAL], label[VERTICAL] = label.pop("dx"), label.pop("dy")
        label.setdefault("valid", True)
        label.setdefault("reviewed", True)
        label.setdefault("source", "manual")
        label.setdefault("reason", "")
        if legacy:
            label.update(valid=False, reviewed=False, source="legacy_single_point", reason="legacy_needs_review")
        for field in (HORIZONTAL, VERTICAL):
            if label.get(field) is not None:
                label[field] = number(label[field])
            elif label["valid"]:
                raise ValueError("有效标注必须包含水平和垂直位移")
            else:
                label[field] = None
        label.update(self.contexts[index])
        if not label["continuous"]:
            label.update({HORIZONTAL: None, VERTICAL: None, "valid": False, "reason": "segment_start"})
        return label

    def backup(self, reason):
        destination = self.folder / "label_backups" / (datetime.now().strftime("%Y%m%d_%H%M%S_%f") + "_" + reason)
        destination.mkdir(parents=True, exist_ok=False)
        for name in ("frames.csv", "displacement_labels.json", "displacement_labels.csv"):
            source = self.folder / name
            if source.exists():
                shutil.copy2(source, destination / name)
        return destination

    def persist(self):
        if self.migration_pending:
            self.backup("schema_v1")
            self.migration_pending = False
        self.labels = {key: self.normalize(int(key), label) for key, label in self.labels.items()}
        data = {"version": 2, "reference": "previous_frame", "units": "original_image_pixels",
                "direction": "current minus previous; +x right, +y down",
                "meaning": "representative background displacement at image center, not isolated jitter or control output",
                "frames": self.manifest, "labels": self.labels, "cursor": self.cursor}
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        temporary.replace(self.path)

    def change(self, index, label):
        key = str(index)
        previous = self.labels.get(key)
        if label is None:
            self.labels.pop(key, None)
        else:
            self.labels[key] = self.normalize(index, label)
        try:
            self.persist()
        except Exception:
            if previous is None:
                self.labels.pop(key, None)
            else:
                self.labels[key] = previous
            raise
        self.history.append((index, previous))

    def undo(self):
        if self.history:
            index, previous = self.history[-1]
            self.change(index, previous)
            self.history.pop()  # change() adds a reciprocal edit.
            self.history.pop()
            self.cursor = index

    def export(self):
        path = self.folder / "displacement_labels.csv"
        temporary = path.with_suffix(".csv.tmp")
        with temporary.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.writer(file)
            fields = ["frame_index", "file", "reference_frame_index", "reference_file", HORIZONTAL, VERTICAL,
                      "valid", "segment_id", "dt_ms", "continuous", "labeled", "reviewed", "source", "reason", "confidence"]
            writer.writerow(fields)
            for i, current in enumerate(self.frames):
                previous = self.frames[i - 1] if i else {}
                label = self.normalize(i, self.labels[str(i)]) if str(i) in self.labels else {}
                context = self.contexts[i]
                writer.writerow([current["frame_index"], current["file"], previous.get("frame_index", ""), previous.get("file", ""),
                                 label.get(HORIZONTAL), label.get(VERTICAL), int(label.get("valid", False)),
                                 context["segment_id"], context["dt_ms"], int(context["continuous"]), int(bool(label)),
                                 int(label.get("reviewed", False)), label.get("source", ""),
                                 label.get("reason", context["boundary_reason"]), label.get("confidence", "")])
        temporary.replace(path)
        return path

    def deletion_range(self, first, last):
        ids = [frame["frame_index"] for frame in self.frames]
        if str(first) not in ids or str(last) not in ids:
            raise ValueError("起止帧必须是数据集中现存的原始帧序号")
        start, stop = ids.index(str(first)), ids.index(str(last)) + 1
        if start >= stop:
            raise ValueError("起始帧不能晚于结束帧")
        if len(self.frames) - (stop - start) < 2:
            raise ValueError("删除后必须至少保留两帧")
        return start, stop

    def delete_range(self, first, last, origin="manual"):
        start, stop = self.deletion_range(first, last)
        old_frames, old_labels = self.frames, self.labels
        old_manifest, old_cursor = self.manifest, self.cursor
        removed = old_frames[start:stop]
        remaining = old_frames[:start] + old_frames[stop:]
        # Preserve labels only when BOTH endpoints of the original pair survive
        # and remain adjacent. Never reuse displacement against a new reference.
        pairs = {(old_frames[i - 1]["file"], old_frames[i]["file"]): label
                 for key, label in old_labels.items() for i in [int(key)] if i > 0}
        retained = {str(i): pairs[(remaining[i - 1]["file"], remaining[i]["file"])]
                    for i in range(1, len(remaining))
                    if (remaining[i - 1]["file"], remaining[i]["file"]) in pairs}
        recycle = self.folder / "deleted_frames" / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        recycle.mkdir(parents=True, exist_ok=False)
        names = ("frames.csv", "displacement_labels.json", "displacement_labels.csv")
        backups = {}
        for name in names:
            source = self.folder / name
            backups[name] = source.read_bytes() if source.exists() else None
            if backups[name] is not None:
                (recycle / name).write_bytes(backups[name])
        journal = {"status": "pending", "source": origin, "deleted": removed,
                   "invalidated_labels": len(old_labels) - len(retained)}
        journal_path = recycle / "deletion.json"
        journal_path.write_text(json.dumps(journal, ensure_ascii=False, indent=2), encoding="utf-8")
        moved = []
        try:
            for frame in removed:
                source = (self.folder / frame["file"]).resolve()
                destination = (recycle / frame["file"]).resolve()
                if not source.is_relative_to(self.folder) or not destination.is_relative_to(recycle.resolve()):
                    raise ValueError("图片路径超出会话或回收目录")
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(source), str(destination))
                moved.append((source, destination))
            self.frames, self.labels = remaining, retained
            self.manifest = [[frame["frame_index"], frame["file"]] for frame in remaining]
            current_file = old_frames[old_cursor]["file"]
            self.cursor = next((i for i, frame in enumerate(remaining) if frame["file"] == current_file), start)
            self.cursor = max(1, min(self.cursor, len(remaining) - 1))
            csv_path = self.folder / "frames.csv"
            temporary = csv_path.with_suffix(".csv.tmp")
            with temporary.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, fieldnames=list(old_frames[0]))
                writer.writeheader()
                writer.writerows(remaining)
            temporary.replace(csv_path)
            self.persist()
            self.export()
            journal["status"] = "complete"
            journal_path.write_text(json.dumps(journal, ensure_ascii=False, indent=2), encoding="utf-8")
        except BaseException:
            self.frames, self.labels = old_frames, old_labels
            self.manifest, self.cursor = old_manifest, old_cursor
            for source, destination in reversed(moved):
                source.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(destination), str(source))
            for name, data in backups.items():
                path = self.folder / name
                if data is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_bytes(data)
            journal["status"] = "rolled_back"
            journal_path.write_text(json.dumps(journal, ensure_ascii=False, indent=2), encoding="utf-8")
            raise
        self.history.clear()
        return len(removed), len(old_labels) - len(retained), recycle


class ImagePanel(ttk.Frame):
    def __init__(self, parent, title, changed):
        super().__init__(parent)
        ttk.Label(self, text=title).pack()
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(body, bg="#202020", highlightthickness=0)
        xbar = ttk.Scrollbar(body, orient="horizontal", command=self.canvas.xview)
        ybar = ttk.Scrollbar(body, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=xbar.set, yscrollcommand=ybar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        ybar.grid(row=0, column=1, sticky="ns")
        xbar.grid(row=1, column=0, sticky="ew")
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        self.changed = changed
        self.image = None
        self.point = None
        self.scale_x = self.scale_y = 1
        self.native = False
        self.matches = []
        self.show_evidence = True
        self.pending = None
        self.canvas.bind("<Button-1>", self.click)
        self.canvas.bind("<Configure>", self.resize)

    def resize(self, _event):
        if self.pending:
            self.after_cancel(self.pending)
        self.pending = self.after(100, self.render)

    def load(self, path, point=None):
        image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError(f"无法读取图像：{path}")
        self.image, self.point = image, point
        self.canvas.xview_moveto(0)
        self.canvas.yview_moveto(0)
        self.render()

    def render(self):
        self.pending = None
        if self.image is None:
            return
        h, w = self.image.shape[:2]
        scale = 1 if self.native else min(1, max(1, self.canvas.winfo_width()) / w, max(1, self.canvas.winfo_height()) / h)
        dw, dh = max(1, round(w * scale)), max(1, round(h * scale))
        self.scale_x, self.scale_y = dw / w, dh / h
        image = cv2.resize(self.image, (dw, dh), interpolation=cv2.INTER_AREA)
        ok, data = cv2.imencode(".png", image)
        if not ok:
            raise ValueError("图像显示编码失败")
        self.photo = tk.PhotoImage(data=base64.b64encode(data).decode("ascii"))
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, anchor="nw", image=self.photo)
        self.canvas.configure(scrollregion=(0, 0, dw, dh))
        self.crosshair()
        self.draw_evidence()

    def draw_evidence(self):
        self.canvas.delete("evidence")
        if self.image is None or not self.show_evidence:
            return
        h, w = self.image.shape[:2]
        for bounds, color in ((ROI, "#5abde8"), (EXCLUDE, "#cb7c60")):
            x1, y1, x2, y2 = bounds
            self.canvas.create_rectangle(x1 * w * self.scale_x, y1 * h * self.scale_y,
                                         x2 * w * self.scale_x, y2 * h * self.scale_y,
                                         outline=color, dash=(4, 3), tags="evidence")
        for point, inlier in self.matches:
            x, y = point[0] * self.scale_x, point[1] * self.scale_y
            self.canvas.create_oval(x - 3, y - 3, x + 3, y + 3, outline="#66ff66" if inlier else "#ff923b", tags="evidence")

    def crosshair(self):
        self.canvas.delete("point")
        if self.point is not None:
            x, y = self.point[0] * self.scale_x, self.point[1] * self.scale_y
            self.canvas.create_line(x - 10, y, x + 10, y, fill="#00ff00", width=2, tags="point")
            self.canvas.create_line(x, y - 10, x, y + 10, fill="#00ff00", width=2, tags="point")

    def click(self, event):
        if self.image is None:
            return
        x = self.canvas.canvasx(event.x) / self.scale_x
        y = self.canvas.canvasy(event.y) / self.scale_y
        h, w = self.image.shape[:2]
        if 0 <= x < w and 0 <= y < h:
            self.point = [round(x, 3), round(y, 3)]
            self.crosshair()
            self.changed()


class Annotator:
    def __init__(self, root, labels):
        self.root, self.data = root, labels
        self.dirty = False
        self.loading = False
        self.playing = False
        self.play_job = None
        self.draft = {}
        self.point_pairs = []
        root.title("NanoSteady · 水平/垂直背景位移标注")
        root.geometry("1700x980")
        self.status = tk.StringVar()
        ttk.Label(root, textvariable=self.status).pack(pady=6)
        ttk.Label(root, text="背景位移：右/下为正，单位为原始像素。蓝框为特征区域、橙框排除枪械；绿色匹配点为内点。自动结果需人工复核。").pack()
        workspace = ttk.Panedwindow(root, orient="horizontal")
        workspace.pack(fill="both", expand=True, padx=8, pady=8)
        panels = ttk.Frame(workspace)
        workspace.add(panels, weight=3)
        self.previous = ImagePanel(panels, "上一帧（参考）", self.points_changed)
        self.current = ImagePanel(panels, "当前帧", self.points_changed)
        self.previous.pack(side="left", fill="both", expand=True)
        self.current.pack(side="left", fill="both", expand=True)
        toolbar = ttk.Frame(root)
        toolbar.pack(fill="x", padx=10, pady=5)
        self.dx, self.dy = tk.StringVar(), tk.StringVar()
        for text, variable in (("水平位移 (px)", self.dx), ("垂直位移 (px)", self.dy)):
            ttk.Label(toolbar, text=text).pack(side="left", padx=5)
            ttk.Entry(toolbar, textvariable=variable, width=12).pack(side="left")
            variable.trace_add("write", lambda *_: self.mark_dirty())
        ttk.Button(toolbar, text="保存并下一帧 (Enter)", command=self.save).pack(side="left", padx=8)
        ttk.Button(toolbar, text="沿用上一组数值", command=self.copy_previous).pack(side="left")
        self.native = tk.BooleanVar()
        ttk.Checkbutton(toolbar, text="原始像素显示（用滚动条查看）", variable=self.native, command=self.zoom).pack(side="left", padx=8)
        quality = ttk.Frame(root)
        quality.pack(fill="x", padx=10, pady=3)
        self.valid = tk.BooleanVar(value=False)
        self.valid.trace_add("write", lambda *_: self.mark_dirty())
        ttk.Checkbutton(quality, text="有效位移", variable=self.valid).pack(side="left")
        self.reason = tk.StringVar()
        self.reason.trace_add("write", lambda *_: self.mark_dirty())
        ttk.Label(quality, text="无效原因").pack(side="left", padx=5)
        ttk.Combobox(quality, textvariable=self.reason, values=("motion_blur", "occluded", "mixed_motion", "insufficient_texture", "manual_invalid"), width=24).pack(side="left")
        ttk.Button(quality, text="重新自动估计", command=self.auto_estimate).pack(side="left", padx=4)
        ttk.Button(quality, text="加入对应点（至少 3 对）", command=self.add_pair).pack(side="left", padx=4)
        ttk.Button(quality, text="清空对应点", command=self.clear_pairs).pack(side="left")
        self.evidence = tk.BooleanVar(value=True)
        ttk.Checkbutton(quality, text="显示匹配点/区域", variable=self.evidence, command=self.show_evidence).pack(side="left", padx=5)
        self.details = tk.StringVar()
        ttk.Label(root, textvariable=self.details).pack(anchor="w", padx=12)
        nav = ttk.Frame(root)
        nav.pack(fill="x", padx=10, pady=8)
        for text, command in (("上一帧 (Alt+←)", lambda: self.move(-1)), ("下一帧 (Alt+→)", lambda: self.move(1)),
                              ("下一待复核", self.next_unlabeled), ("下一无效帧", self.next_invalid), ("清除本帧标注", self.clear),
                              ("撤销上次保存", self.undo), ("导出 CSV", self.export)):
            ttk.Button(nav, text=text, command=command).pack(side="left", padx=3)
        ttk.Label(nav, text="跳至帧序号").pack(side="left", padx=5)
        self.jump_value = tk.StringVar()
        ttk.Entry(nav, textvariable=self.jump_value, width=8).pack(side="left")
        ttk.Button(nav, text="跳转", command=self.jump).pack(side="left")
        playback = ttk.Frame(root)
        playback.pack(fill="x", padx=10, pady=5)
        self.play_button = ttk.Button(playback, text="▶ 播放 (Space)", command=self.toggle_play)
        self.play_button.pack(side="left", padx=3)
        ttk.Label(playback, text="回放 FPS").pack(side="left", padx=3)
        self.play_fps = tk.StringVar(value="10")
        ttk.Combobox(playback, textvariable=self.play_fps, values=(1, 2, 5, 10, 15, 30), width=5, state="readonly").pack(side="left")
        self.cut_start, self.cut_end = tk.StringVar(), tk.StringVar()
        for text, variable, side in (("标记起点 (Alt+I)", self.cut_start, "start"), ("标记终点 (Alt+O)", self.cut_end, "end")):
            ttk.Button(playback, text=text, command=lambda s=side: self.mark_cut(s)).pack(side="left", padx=5)
            ttk.Entry(playback, textvariable=variable, width=8).pack(side="left")
            variable.trace_add("write", lambda *_: self.draw_timeline())
        ttk.Button(playback, text="✂ 删除选段", command=self.cut).pack(side="left", padx=5)
        ttk.Button(playback, text="清空选段", command=self.clear_cut).pack(side="left")
        ttk.Button(playback, text="输入区间删除…", command=self.delete_range).pack(side="left", padx=5)
        self.timeline = tk.Canvas(root, height=58, bg="#252525", highlightthickness=0)
        self.timeline.pack(fill="x", padx=13, pady=5)
        self.timeline.bind("<Configure>", lambda _: self.draw_timeline())
        self.timeline.bind("<Button-1>", self.seek)
        self.cut_status = tk.StringVar(value="选段：未设置；起止值为原始帧序号，包含两端。")
        ttk.Label(root, textvariable=self.cut_status).pack(anchor="w", padx=13, pady=3)
        root.bind("<Return>", lambda _: self.save())
        root.bind("<space>", self.space)
        root.bind("<Alt-i>", lambda _: self.mark_cut("start"))
        root.bind("<Alt-o>", lambda _: self.mark_cut("end"))
        root.bind("<Alt-Left>", lambda _: self.move(-1))
        root.bind("<Alt-Right>", lambda _: self.move(1))
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.report_callback_exception = lambda _type, error, _tb: messagebox.showerror("操作失败", str(error), parent=root)
        self.waveforms = WaveformPanel(workspace, self.data, self.go, self.waveform_draft, self.edit_waveform)
        workspace.add(self.waveforms, weight=1)
        self.load()

    def mark_dirty(self):
        if self.loading:
            return
        self.pause()
        self.dirty = True
        if hasattr(self, "waveforms"):
            self.waveforms.refresh()

    def waveform_draft(self):
        if not self.dirty:
            return None
        values = {HORIZONTAL: finite(self.dx.get()), VERTICAL: finite(self.dy.get())}
        unchanged = all(values[field] == self.draft.get(field) for field in values)
        label = dict(self.draft) if unchanged else {}
        label.update(values)
        label.update(valid=self.valid.get(), reviewed=False)
        return label

    def edit_waveform(self, field, value):
        if not self.data.contexts[self.data.cursor]["continuous"]:
            self.details.set("片段起点不能调整为有效位移；请选择同一连续片段内的帧。")
            return False
        variable = self.dx if field == HORIZONTAL else self.dy
        variable.set(f"{value:.4f}")
        return True

    def load(self):
        i = self.data.cursor
        label = self.data.labels.get(str(i), {})
        self.draft = dict(label)
        self.point_pairs = list(label.get("points", []))
        self.previous.load(self.data.folder / self.data.frames[i - 1]["file"], label.get("previous_point"))
        self.current.load(self.data.folder / self.data.frames[i]["file"], label.get("current_point"))
        self.loading = True
        try:
            self.dx.set("" if label.get(HORIZONTAL) is None else str(label[HORIZONTAL]))
            self.dy.set("" if label.get(VERTICAL) is None else str(label[VERTICAL]))
            self.valid.set(bool(label.get("valid", False)))
            self.reason.set(label.get("reason", self.data.contexts[i]["boundary_reason"]))
        finally:
            self.loading = False
        self.dirty = False
        context = self.data.contexts[i]
        dt = f"{context['dt_ms']:.2f} ms" if context["dt_ms"] is not None else "时间未知"
        self.status.set(f"当前帧 {self.data.frames[i]['frame_index']} ← 上帧 {self.data.frames[i - 1]['frame_index']}"
                        f" | 第 {i}/{len(self.data.frames) - 1} 对 | 已标注 {len(self.data.labels)} 对"
                        f" | {context['segment_id']} | {dt} | {'连续' if context['continuous'] else '片段起点：禁止跨段估计'}"
                        f" | {'人工已确认' if label.get('reviewed') else '待复核' if label else '未标注'}")
        self.show_evidence()
        self.update_details()
        self.draw_timeline()
        self.waveforms.refresh()

    def update_details(self):
        self.details.set(f"来源：{self.draft.get('source', '未标注')} / {self.draft.get('method', '')} | "
                         f"匹配点 {len(self.point_pairs)} | 内点 {self.draft.get('inlier_count', '-')} | "
                         f"残差 {self.draft.get('residual_px', '-')} px | 质量分 {self.draft.get('confidence', '-')}（非概率）")

    def show_evidence(self):
        for panel, name in ((self.previous, "previous"), (self.current, "current")):
            panel.matches = [(point[name], point.get("inlier", True)) for point in self.point_pairs]
            panel.show_evidence = self.evidence.get()
            panel.draw_evidence()

    def set_estimate(self, label):
        self.draft = dict(label)
        self.point_pairs = list(label.get("points", []))
        self.dx.set("" if label.get(HORIZONTAL) is None else str(label[HORIZONTAL]))
        self.dy.set("" if label.get(VERTICAL) is None else str(label[VERTICAL]))
        self.valid.set(label["valid"])
        self.reason.set(label.get("reason", ""))
        self.show_evidence()
        self.update_details()

    def auto_estimate(self):
        self.pause()
        if not self.leave():
            return
        if not self.data.contexts[self.data.cursor]["continuous"]:
            messagebox.showwarning("非连续帧", "当前帧是片段起点，不估计跨段位移。", parent=self.root)
            return
        previous, current = self.previous.image, self.current.image
        if previous.shape != current.shape:
            messagebox.showwarning("图像尺寸变化", "两帧尺寸不一致，无法估计。", parent=self.root)
            return
        self.set_estimate(estimate(prepare(previous), prepare(current), previous.shape))

    def add_pair(self):
        self.pause()
        p, q = self.previous.point, self.current.point
        if p is None or q is None:
            messagebox.showwarning("缺少对应点", "先在左右图中点击同一静态背景特征，再加入对应点。", parent=self.root)
            return
        if self.draft.get("method") != "manual_points":
            self.point_pairs = []
        self.point_pairs.append({"previous": list(p), "current": list(q), "inlier": True})
        points = self.point_pairs
        label = fit_motion([point["previous"] for point in points], [point["current"] for point in points], self.previous.image.shape,
                           minimum=3, method="manual_points")
        if len(points) < 3:
            shifts = np.array([np.subtract(point["current"], point["previous"]) for point in points])
            label.update({HORIZONTAL: float(np.median(shifts[:, 0])), VERTICAL: float(np.median(shifts[:, 1])),
                          "points": points, "source": "manual"})
        self.previous.point = self.current.point = None
        self.previous.crosshair()
        self.current.crosshair()
        self.set_estimate(label)

    def clear_pairs(self):
        self.pause()
        self.point_pairs = []
        self.draft = {}
        self.previous.point = self.current.point = None
        self.previous.crosshair()
        self.current.crosshair()
        self.valid.set(False)
        self.reason.set("manual_invalid")
        self.show_evidence()
        self.update_details()

    def space(self, event):
        if isinstance(event.widget, (tk.Entry, ttk.Entry, tk.Spinbox, ttk.Spinbox, ttk.Combobox)):
            return
        self.toggle_play()
        return "break"

    def pause(self):
        was_playing = self.playing
        self.playing = False
        if self.play_job is not None:
            self.root.after_cancel(self.play_job)
            self.play_job = None
        self.play_button.configure(text="▶ 播放 (Space)")
        if was_playing:
            self.data.persist()

    def toggle_play(self):
        if self.playing:
            self.pause()
            return
        if not self.leave():
            return
        # Discarded edits must not remain in the numeric fields during playback.
        if self.data.cursor == len(self.data.frames) - 1:
            self.data.cursor = 1
        self.load()
        self.playing = True
        self.play_button.configure(text="⏸ 暂停 (Space)")
        self.play_job = self.root.after(max(1, round(1000 / float(self.play_fps.get()))), self.play_tick)

    def play_tick(self):
        self.play_job = None
        if not self.playing:
            return
        started = time.perf_counter()
        try:
            if self.data.cursor >= len(self.data.frames) - 1:
                self.pause()
                return
            self.data.cursor += 1
            self.load()
            if self.data.cursor >= len(self.data.frames) - 1:
                self.pause()
                return
            delay = max(1, round(1000 / float(self.play_fps.get()) - (time.perf_counter() - started) * 1000))
            self.play_job = self.root.after(delay, self.play_tick)
        except Exception:
            self.pause()
            raise

    def draw_timeline(self):
        if not hasattr(self, "timeline"):
            return
        canvas = self.timeline
        canvas.delete("all")
        width = max(50, canvas.winfo_width())
        count = len(self.data.frames)
        position = lambda i: 12 + i / max(1, count - 1) * (width - 24)
        canvas.create_rectangle(12, 17, width - 12, 34, fill="#505050", outline="")
        ids = [frame["frame_index"] for frame in self.data.frames]
        first, last = self.cut_start.get().strip(), self.cut_end.get().strip()
        if first in ids and last in ids and ids.index(first) <= ids.index(last):
            start, stop = ids.index(first), ids.index(last)
            canvas.create_rectangle(position(start), 17, max(position(start) + 3, position(stop)), 34, fill="#bd5939", outline="")
            self.cut_status.set(f"选段：{first} → {last}，共 {stop - start + 1} 帧（含两端）")
        else:
            self.cut_status.set("选段：请设置有效的起止原始帧序号；包含两端，可直接编辑数值。")
        for value, color in ((first, "#7aff9a"), (last, "#ffcd69")):
            if value in ids:
                x = position(ids.index(value))
                canvas.create_line(x, 8, x, 40, fill=color, width=2)
        x = position(self.data.cursor)
        canvas.create_line(x, 4, x, 42, fill="white", width=2)
        canvas.create_text(12, 48, text=ids[0], fill="white", anchor="w")
        canvas.create_text(width - 12, 48, text=ids[-1], fill="white", anchor="e")

    def seek(self, event):
        width = max(50, self.timeline.winfo_width())
        index = round((event.x - 12) / (width - 24) * (len(self.data.frames) - 1))
        self.go(index)

    def mark_cut(self, side):
        self.pause()
        variable = self.cut_start if side == "start" else self.cut_end
        variable.set(self.data.frames[self.data.cursor]["frame_index"])

    def clear_cut(self):
        self.cut_start.set("")
        self.cut_end.set("")

    def cut(self):
        self.pause()
        self.confirm_delete(self.cut_start.get().strip(), self.cut_end.get().strip())

    def points_changed(self):
        self.pause()
        self.dirty = True
        self.details.set("已选择特征点；请点击“加入对应点”，使用至少 3 对分散的背景特征。")

    def save(self, advance=True):
        self.pause()
        try:
            values = {HORIZONTAL: number(self.dx.get()) if self.dx.get().strip() else None,
                      VERTICAL: number(self.dy.get()) if self.dy.get().strip() else None}
            if self.valid.get() and any(value is None for value in values.values()):
                raise ValueError("有效标注不能留空")
        except ValueError:
            messagebox.showwarning("未保存", "请填写有限的水平和垂直位移；无可用估计时取消“有效位移”。", parent=self.root)
            return False
        if self.valid.get() and not self.data.contexts[self.data.cursor]["continuous"]:
            messagebox.showwarning("非连续帧", "片段起点只能保存为无效，不能跨删除区间计算位移。", parent=self.root)
            return False
        unchanged = all(values[field] == self.draft.get(field) for field in values)
        label = dict(self.draft) if unchanged else {"source": "manual_numeric", "method": "manual_numeric"}
        label.update(values)
        label.update(valid=self.valid.get(), reviewed=True, reason="" if self.valid.get() else self.reason.get().strip() or "manual_invalid",
                     updated_at=datetime.now().astimezone().isoformat())
        self.data.change(self.data.cursor, label)
        self.dirty = False
        if advance and self.data.cursor < len(self.data.frames) - 1:
            self.data.cursor += 1
        self.data.persist()
        self.load()
        return True

    def leave(self):
        if not self.dirty:
            return True
        answer = messagebox.askyesnocancel("未保存的修改", "保存本帧修改吗？\n是：保存；否：放弃；取消：留在本帧。", parent=self.root)
        return self.save(False) if answer is True else answer is False

    def go(self, index):
        self.pause()
        if self.leave():
            self.data.cursor = max(1, min(index, len(self.data.frames) - 1))
            self.data.persist()
            self.load()

    def move(self, step):
        self.go(self.data.cursor + step)

    def next_unlabeled(self):
        self.pause()
        indices = list(range(self.data.cursor + 1, len(self.data.frames))) + list(range(1, self.data.cursor + 1))
        for index in indices:
            if self.data.contexts[index]["continuous"] and not self.data.labels.get(str(index), {}).get("reviewed", False):
                self.go(index)
                return
        messagebox.showinfo("完成", "所有连续帧对均已人工复核。", parent=self.root)

    def next_invalid(self):
        self.pause()
        indices = list(range(self.data.cursor + 1, len(self.data.frames))) + list(range(1, self.data.cursor + 1))
        for index in indices:
            if self.data.contexts[index]["continuous"] and not self.data.labels.get(str(index), {}).get("valid", False):
                self.go(index)
                return
        messagebox.showinfo("完成", "没有需要检查的无效连续帧对。", parent=self.root)

    def copy_previous(self):
        self.pause()
        label = self.data.labels.get(str(self.data.cursor - 1))
        if label and label.get("valid") and self.data.contexts[self.data.cursor]["continuous"]:
            self.previous.point = self.current.point = None
            self.previous.crosshair()
            self.current.crosshair()
            self.draft = {}
            self.point_pairs = []
            self.dx.set(str(label[HORIZONTAL]))
            self.dy.set(str(label[VERTICAL]))
            self.valid.set(True)
            self.reason.set("")
            self.show_evidence()
            self.update_details()
        else:
            messagebox.showinfo("无可用标注", "上一组尚未标注。", parent=self.root)

    def zoom(self):
        for panel in (self.previous, self.current):
            panel.native = self.native.get()
            panel.render()

    def jump(self):
        self.pause()
        for index in range(1, len(self.data.frames)):
            if self.data.frames[index]["frame_index"] == self.jump_value.get().strip():
                self.go(index)
                return
        messagebox.showwarning("无法跳转", "请输入当前帧的有效帧序号；首帧仅作参考。", parent=self.root)

    def clear(self):
        self.pause()
        if self.leave():
            self.data.change(self.data.cursor, None)
            self.load()

    def undo(self):
        self.pause()
        if self.leave():
            self.data.undo()
            self.data.persist()
            self.load()

    def export(self):
        self.pause()
        if self.leave():
            messagebox.showinfo("已导出", str(self.data.export()), parent=self.root)

    def delete_range(self):
        self.pause()
        value = simpledialog.askstring("删除连续帧", "输入原始起止帧序号，包含两端，例如：100 250\n删除单帧可输入：100 100", parent=self.root)
        if value is None:
            return
        parts = value.replace(",", " ").split()
        if len(parts) != 2:
            raise ValueError("请输入两个帧序号，例如 100 250")
        first, last = parts
        self.confirm_delete(first, last)

    def confirm_delete(self, first, last):
        start, stop = self.data.deletion_range(first, last)
        if not messagebox.askyesno("确认删除连续帧", f"从当前数据集移除帧 {first} 至 {last}，共 {stop - start} 帧？\n\n"
                                  "图片将移入会话的 deleted_frames 回收目录。\n"
                                  "相关位移标注会清除；保留原始帧序号和时间戳。\n"
                                  "删除后边界帧的参考可能改变，需要重新标注。", parent=self.root):
            return
        if not self.leave():
            return
        count, invalidated, recycle = self.data.delete_range(first, last)
        self.clear_cut()
        self.load()
        messagebox.showinfo("删除完成", f"已移除 {count} 帧，清除 {invalidated} 组失效标注。\n"
                            f"回收和备份目录：\n{recycle}\n\n删除不能通过“撤销上次保存”恢复，恢复方法见使用说明。", parent=self.root)

    def close(self):
        self.pause()
        if self.leave():
            self.data.persist()
            self.data.export()
            self.root.destroy()


def main():
    parser = argparse.ArgumentParser(description="标注水平/垂直背景位移，复核自动估计（原始像素）")
    parser.add_argument("session", nargs="?", type=Path, help="包含 frames.csv 的采集会话目录；省略时弹窗选择")
    args = parser.parse_args()
    root = tk.Tk()
    root.withdraw()
    try:
        folder = args.session or filedialog.askdirectory(title="选择包含 frames.csv 的采集会话目录", parent=root,
                                                         initialdir=str(DATASETS_DIR if DATASETS_DIR.exists() else REPOSITORY_ROOT))
        if not folder:
            return
        labels = Labels(folder)
        Annotator(root, labels)
        root.deiconify()
        root.mainloop()
    except Exception as error:
        messagebox.showerror("无法打开标注工具", str(error), parent=root)
        raise
    finally:
        try:
            root.destroy()
        except tk.TclError:
            pass


if __name__ == "__main__":
    main()
