"""Linked Tk waveforms for reviewing numeric motion labels; no extra packages."""

import math
import tkinter as tk
from tkinter import ttk

from motion import HORIZONTAL, VERTICAL

MOTION_PLOTS = [((HORIZONTAL,), "水平位移 / px"), ((VERTICAL,), "垂直位移 / px"),
                (("dt_ms",), "实际帧间隔 / ms"), (("valid", "reviewed"), "有效 / 人工确认")]
QUALITY_PLOTS = [(("confidence",), "质量分（非概率）"), (("residual_px",), "拟合残差 / px"),
                 (("inlier_ratio",), "内点比例"), (("tracked_points", "inlier_count"), "跟踪 / 内点数量"),
                 (("rotation_deg",), "拟合旋转 / °"), (("scale",), "拟合缩放")]
COLORS = {HORIZONTAL: "#66caff", VERTICAL: "#7fe0a1", "valid": "#7fe0a1", "reviewed": "#ca9bff",
          "tracked_points": "#66caff", "inlier_count": "#7fe0a1"}


def finite(value):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (ValueError, TypeError):
        return None


def samples(data, start, stop, time_axis=False, draft=None):
    """Retain original IDs/time gaps; segment IDs control curve connectivity."""
    rows = []
    times = []
    for frame in data.frames:
        try:
            times.append((int(frame["grab_start_ns"]) + int(frame["grab_end_ns"])) / 2e9)
        except (KeyError, ValueError, TypeError):
            times.append(None)
    use_time = time_axis and all(value is not None for value in times) and all(b > a for a, b in zip(times, times[1:]))
    for index in range(start, stop):
        frame, context = data.frames[index], data.contexts[index]
        label = dict(data.labels.get(str(index), {}))
        pending = index == data.cursor and draft is not None
        if pending:
            label = dict(draft)
        label.update(context)
        if not context["continuous"]:
            label.update({HORIZONTAL: None, VERTICAL: None, "valid": False})
        rows.append({"index": index, "x": times[index] - times[0] if use_time else float(frame["frame_index"]),
                     "label": label, "draft": pending})
    return rows, use_time


def line_runs(rows, field):
    """Never connect displacements across cuts, invalid estimates or missing data."""
    runs, current = [], []
    segment = None
    for row in rows:
        label = row["label"]
        value = finite(label.get(field))
        eligible = value is not None and (field not in (HORIZONTAL, VERTICAL) or label.get("valid", False))
        if not eligible or label["segment_id"] != segment or not label["continuous"]:
            if current:
                runs.append(current)
            current = []
        if eligible:
            current.append((row["x"], value))
        segment = label["segment_id"]
    if current:
        runs.append(current)
    return runs


class WaveformPanel(ttk.Frame):
    def __init__(self, parent, data, seek, draft, edit):
        super().__init__(parent, width=470)
        self.data, self.seek_callback, self.draft_callback, self.edit_callback = data, seek, draft, edit
        self.pending = None
        self.drag_axis = None
        self.axes = []
        self.rows = []
        ttk.Label(self, text="参数波形 · 点击定位帧", font=("Arial", 11, "bold")).pack(anchor="w", padx=8, pady=3)
        controls = ttk.Frame(self)
        controls.pack(fill="x", padx=6)
        ttk.Label(controls, text="范围").pack(side="left")
        self.window = tk.StringVar(value="100")
        ttk.Combobox(controls, textvariable=self.window, values=("50", "100", "200", "500", "全部"), width=5, state="readonly").pack(side="left", padx=4)
        self.axis = tk.StringVar(value="原始帧号")
        ttk.Combobox(controls, textvariable=self.axis, values=("原始帧号", "采集时间(s)"), width=11, state="readonly").pack(side="left")
        options = ttk.Frame(self)
        options.pack(fill="x", padx=6)
        self.show_invalid = tk.BooleanVar(value=True)
        self.shared_scale = tk.BooleanVar(value=True)
        ttk.Checkbutton(options, text="无效候选", variable=self.show_invalid).pack(side="left")
        ttk.Checkbutton(options, text="水平/垂直同量程", variable=self.shared_scale).pack(side="left", padx=4)
        ttk.Label(self, text="橙：无效候选  黄：未保存  白线：当前帧\nShift+拖动位移图：调整当前帧，保存后生效", justify="left").pack(anchor="w", padx=8, pady=3)
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=4, pady=4)
        self.canvases = []
        for title in ("位移 / 时序", "质量 / 模型"):
            canvas = tk.Canvas(self.notebook, bg="#1d222b", highlightthickness=0, width=460)
            self.notebook.add(canvas, text=title)
            self.canvases.append(canvas)
            canvas.bind("<Configure>", lambda _: self.refresh())
            canvas.bind("<Button-1>", self.click)
            canvas.bind("<Shift-Button-1>", self.begin_drag)
            canvas.bind("<Shift-B1-Motion>", self.drag)
            canvas.bind("<ButtonRelease-1>", self.end_drag)
        self.notebook.bind("<<NotebookTabChanged>>", lambda _: self.refresh())
        for variable in (self.window, self.axis, self.show_invalid, self.shared_scale):
            variable.trace_add("write", lambda *_: self.refresh())

    def refresh(self):
        if self.pending is not None:
            self.after_cancel(self.pending)
        self.pending = self.after(35, self.draw)

    def destroy(self):
        if self.pending is not None:
            self.after_cancel(self.pending)
            self.pending = None
        super().destroy()

    def draw(self):
        if self.pending is not None:
            self.after_cancel(self.pending)
        self.pending = None
        if not self.winfo_exists():
            return
        tab = self.notebook.index("current")
        canvas = self.canvases[tab]
        canvas.delete("all")
        plots = MOTION_PLOTS if tab == 0 else QUALITY_PLOTS
        width, height = max(280, canvas.winfo_width()), max(280, canvas.winfo_height())
        count = len(self.data.frames)
        size = count if self.window.get() == "全部" else min(count, int(self.window.get()))
        start = max(0, min(self.data.cursor - size // 2, count - size))
        self.rows, using_time = samples(self.data, start, start + size, self.axis.get() == "采集时间(s)", self.draft_callback())
        xmin, xmax = self.rows[0]["x"], self.rows[-1]["x"]
        if xmax == xmin:
            xmax = xmin + 1
        self.x_bounds = xmin, xmax
        self.pixel_bounds = 56, width - 14
        xp = lambda value: 56 + (value - xmin) / (xmax - xmin) * (width - 70)
        row_height = (height - 25) / len(plots)
        self.axes = []
        shift_values = [finite(row["label"].get(field)) for row in self.rows for field in (HORIZONTAL, VERTICAL)
                        if self.show_invalid.get() or row["label"].get("valid", False)]
        shift_max = max([1] + [abs(value) for value in shift_values if value is not None]) * 1.1
        for slot, (fields, title) in enumerate(plots):
            top, bottom = slot * row_height + 24, (slot + 1) * row_height - 12
            values = [finite(row["label"].get(field)) for row in self.rows for field in fields
                      if field not in (HORIZONTAL, VERTICAL) or self.show_invalid.get() or row["label"].get("valid", False)]
            values = [value for value in values if value is not None]
            low, high = (min(values), max(values)) if values else (-1, 1)
            if fields[0] in (HORIZONTAL, VERTICAL) and self.shared_scale.get():
                low, high = -shift_max, shift_max
            elif fields[0] in ("valid", "confidence", "inlier_ratio"):
                low, high = -.1, 1.1
            else:
                minimum_pad = {"scale": .001, "rotation_deg": .1, "residual_px": .1}.get(fields[0], 1)
                pad = max((high - low) * .1, minimum_pad)
                low, high = low - pad, high + pad
            if self.drag_axis is not None and fields[0] in (HORIZONTAL, VERTICAL):
                if fields[0] == self.drag_axis[0] or self.shared_scale.get():
                    low, high = self.drag_axis[3:5]
            yp = lambda value: bottom - (value - low) / (high - low) * (bottom - top)
            self.axes.append((fields, top, bottom, low, high))
            canvas.create_text(8, top - 12, text=title, fill="#dde6f4", anchor="w", tags="title")
            for value in (low, (low + high) / 2, high):
                y = yp(value)
                canvas.create_line(56, y, width - 14, y, fill="#35404d")
                canvas.create_text(51, y, text=f"{value:.3g}", fill="#9daabc", anchor="e", font=("Arial", 8))
            if low < 0 < high:
                canvas.create_line(56, yp(0), width - 14, yp(0), fill="#596778", dash=(2, 3))
            for field in fields:
                color = COLORS.get(field, "#b6a0ed")
                for run in line_runs(self.rows, field):
                    coordinates = [coordinate for x, value in run for coordinate in (xp(x), yp(value))]
                    if len(coordinates) >= 4:
                        canvas.create_line(*coordinates, fill=color, width=1.4, tags=("curve", field))
                    elif coordinates:
                        x, y = coordinates
                        canvas.create_oval(x - 2, y - 2, x + 2, y + 2, outline=color, tags=("curve", field))
                for row in self.rows:
                    value = finite(row["label"].get(field))
                    if value is None:
                        continue
                    invalid = not row["label"].get("valid", False) and field in (HORIZONTAL, VERTICAL)
                    if invalid and not self.show_invalid.get():
                        continue
                    x, y = xp(row["x"]), yp(value)
                    if invalid:
                        canvas.create_line(x - 2, y - 2, x + 2, y + 2, fill="#f28c54", tags="invalid")
                        canvas.create_line(x - 2, y + 2, x + 2, y - 2, fill="#f28c54", tags="invalid")
                    if row["draft"]:
                        canvas.create_oval(x - 4, y - 4, x + 4, y + 4, fill="#ffd665", outline="#ffd665", tags="draft")
            current = next(row for row in self.rows if row["index"] == self.data.cursor)
            canvas.create_line(xp(current["x"]), top, xp(current["x"]), bottom, fill="white", dash=(3, 2), tags="cursor")
            if fields == ("valid", "reviewed"):
                value_text = "绿=有效  紫=人工确认"
            elif fields == ("tracked_points", "inlier_count"):
                value_text = f"蓝 {current['label'].get('tracked_points', '—')} / 绿 {current['label'].get('inlier_count', '—')}"
            else:
                value = finite(current["label"].get(fields[0]))
                value_text = "—" if value is None else f"{value:.4g}"
            canvas.create_text(width - 15, top - 12, text=value_text, anchor="e", fill="#ffd665" if current["draft"] else "#dce6f4")
        for x, anchor in ((xmin, "w"), ((xmin + xmax) / 2, "center"), (xmax, "e")):
            canvas.create_text(xp(x), height - 11, text=f"{x:.2f}" if using_time else f"{x:.0f}", fill="#aebdce", anchor=anchor)
        canvas.create_text(width / 2, height - 1, text="采集时间 / s" if using_time else "原始帧序号", fill="#aebdce", anchor="s", font=("Arial", 8))

    def click(self, event):
        if not self.rows or not hasattr(self, "pixel_bounds"):
            return
        left, right = self.pixel_bounds
        if not left <= event.x <= right:
            return
        xmin, xmax = self.x_bounds
        value = xmin + (event.x - left) / (right - left) * (xmax - xmin)
        row = min(self.rows, key=lambda row: abs(row["x"] - value))
        self.seek_callback(row["index"])

    def begin_drag(self, event):
        for fields, top, bottom, low, high in self.axes:
            if fields[0] in (HORIZONTAL, VERTICAL) and top <= event.y <= bottom:
                self.drag_axis = fields[0], top, bottom, low, high
                self.drag(event)
                break
        return "break"

    def drag(self, event):
        if self.drag_axis is not None:
            field, top, bottom, low, high = self.drag_axis
            y = max(top, min(bottom, event.y))
            if self.edit_callback(field, high - (y - top) / (bottom - top) * (high - low)) is False:
                self.drag_axis = None
        return "break"

    def end_drag(self, _event):
        self.drag_axis = None
        self.refresh()
