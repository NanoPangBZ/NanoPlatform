"""Windows screen-region inference with a top-left, always-on-top waveform viewer."""

import argparse
from collections import deque
import ctypes
from ctypes import wintypes
import json
import math
from pathlib import Path
import queue
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nanosteady_paths import MODELS_DIR
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "data_collection"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "training"))

import cv2
import numpy as np
import torch

from capture import ask, parse_region, select_region, selection_mode, show_border
from data import preprocess
from model import HEIGHT, WIDTH, decode
from motion import has_scope, prepare
from sea_raft import DEFAULT_MODEL, SeaRaftEstimator


def exclude_from_capture(window):
    """Exclude the waveform window from DXGI capture using its top-level HWND."""
    window.update_idletasks()
    api = ctypes.windll.user32
    api.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    api.GetAncestor.restype = wintypes.HWND
    api.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    api.SetWindowDisplayAffinity.restype = wintypes.BOOL
    hwnd = api.GetAncestor(window.winfo_id(), 2)
    if not hwnd or not api.SetWindowDisplayAffinity(hwnd, 0x11):
        raise RuntimeError("无法将波形窗口排除出截图，请使用 Windows 10 2004 或更新版本")
    return hwnd


def timing_range(model_path):
    path = Path(model_path).parent / "split.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    values = [float(pair["dt_ms"]) for pair in data.get("train", []) if pair.get("dt_ms", 0) > 0]
    return (min(values), max(values)) if values else None


def model_notice(model_path):
    if Path(model_path).suffix == ".safetensors":
        return "SEA-RAFT：显示相邻帧全局位移，包含正常运镜；非独立抖动评分"
    path = Path(model_path).parent / "assessment.json"
    if not path.is_file():
        return "模型质量尚未评估；波形为模型估计值"
    data = json.loads(path.read_text(encoding="utf-8"))
    return "实验模型：质量验证未通过，仅供观察" if not data.get("deployment_ready") else "离线评估通过；实时精度仍需验证"


class FrameEstimator:
    def __init__(self, model, supported_dt=None, max_gap_ms=1000):
        self.model = model
        self.supported_dt = supported_dt
        self.max_gap_ms = max_gap_ms
        self.previous = None

    def reset(self):
        self.previous = None

    def update(self, frame, timestamp):
        started = time.perf_counter()
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        current = {"small": cv2.resize(gray, (WIDTH, HEIGHT), interpolation=cv2.INTER_AREA),
                   "shape": gray.shape, "scope": has_scope(prepare(gray)), "timestamp": timestamp}
        previous, self.previous = self.previous, current
        result = {"timestamp": timestamp, "horizontal": None, "vertical": None, "magnitude": None,
                  "direction": None, "dt_ms": None, "processing_ms": None, "input_ok": False, "reason": "等待第二帧"}
        if previous is None:
            return result
        dt_ms = (timestamp - previous["timestamp"]) * 1000
        result["dt_ms"] = dt_ms
        if previous["shape"] != current["shape"]:
            return dict(result, reason="区域尺寸变化，已重建帧对")
        if dt_ms <= 0 or dt_ms > self.max_gap_ms:
            return dict(result, reason="采样间隔异常，已重建帧对")
        if previous["scope"] or current["scope"]:
            return dict(result, reason="瞄准镜画面尚未校准")
        pair = np.stack((previous["small"], current["small"]))
        with torch.inference_mode():
            output = self.model(torch.from_numpy(preprocess(pair))[None], torch.tensor([[dt_ms / 200]], dtype=torch.float32))
            if output.shape != (1, 2):
                raise ValueError("模型必须输出 [1, 2] 的水平/垂直归一化位移")
            h, w = gray.shape
            values = decode(output, torch.tensor([[w, h]], dtype=torch.float32)).reshape(-1).numpy()
        if len(values) != 2 or not np.isfinite(values).all():
            return dict(result, reason="模型输出无效")
        x, y = map(float, values)
        magnitude = math.hypot(x, y)
        reason = "输入检查通过（不代表估计准确）"
        input_ok = True
        if self.supported_dt is not None and not self.supported_dt[0] <= dt_ms <= self.supported_dt[1]:
            input_ok = False
            reason = "帧间隔超出训练范围；显示原始估计"
        return dict(result, horizontal=x, vertical=y, magnitude=magnitude,
                    direction=math.degrees(math.atan2(y, x)) % 360 if magnitude else None,
                    input_ok=input_ok, reason=reason, processing_ms=(time.perf_counter() - started) * 1000)


class CaptureWorker:
    """Keep camera creation, grabs and release on the same background thread."""
    def __init__(self, model_path, region, fps, screen_size, camera_factory=None, device="auto", max_side=640):
        self.model_path, self.region, self.fps, self.screen_size = model_path, region, fps, screen_size
        self.camera_factory = camera_factory
        self.device, self.max_side = device, max_side
        self.messages = queue.Queue(maxsize=8)
        self.stopping, self.paused = threading.Event(), threading.Event()
        self.reset_requested = threading.Event()
        self.thread = threading.Thread(target=self.run, name="NanoSteadyInference", daemon=True)

    def start(self):
        self.thread.start()

    def publish(self, value):
        try:
            self.messages.put_nowait(value)
        except queue.Full:
            try:
                self.messages.get_nowait()
            except queue.Empty:
                pass
            self.messages.put_nowait(value)

    def stop(self):
        self.stopping.set()
        if self.thread.is_alive():
            self.thread.join(timeout=3)
        return not self.thread.is_alive()

    def run(self):
        camera = None
        try:
            if Path(self.model_path).suffix == ".safetensors":
                estimator = SeaRaftEstimator(self.model_path, self.device, self.max_side)
            else:
                model = torch.jit.load(str(self.model_path), map_location="cpu").eval()
                estimator = FrameEstimator(model, timing_range(self.model_path))
            if self.camera_factory is None:
                import dxcam
                factory = dxcam.create
            else:
                factory = self.camera_factory
            camera = factory(output_color="BGR")
            if (camera.width, camera.height) != tuple(self.screen_size):
                raise RuntimeError("DXcam 输出与主显示器尺寸不一致，请检查显示器配置")
            deadline, last_success = time.perf_counter(), time.perf_counter()
            while not self.stopping.is_set():
                if self.reset_requested.is_set():
                    estimator.reset()
                    self.reset_requested.clear()
                if self.paused.is_set():
                    estimator.reset()
                    self.stopping.wait(.03)
                    deadline = time.perf_counter()
                    last_success = deadline
                    continue
                delay = deadline - time.perf_counter()
                if delay > 0:
                    self.stopping.wait(min(delay, .02))
                    continue
                before = time.perf_counter()
                frame = camera.grab(region=self.region, new_frame_only=False)
                after = time.perf_counter()
                if frame is None:
                    if after - last_success > 5:
                        raise RuntimeError("连续 5 秒未获得屏幕画面")
                    self.stopping.wait(.01)
                    continue
                last_success = after
                self.publish(estimator.update(frame, (before + after) / 2))
                deadline = max(deadline + 1 / self.fps, time.perf_counter())
        except Exception as error:
            self.publish({"error": str(error)})
        finally:
            if camera is not None:
                try:
                    camera.release()
                except Exception as error:
                    self.publish({"error": f"释放采集资源失败：{error}"})


def lowpass_rows(rows, cutoff_hz):
    """One-pole exponential low-pass using actual timestamps; restart at gaps."""
    if not math.isfinite(cutoff_hz) or cutoff_hz <= 0:
        raise ValueError("截止频率必须是正数")
    output, state, previous_time = [], None, None
    for row in rows:
        result = dict(row)
        x, y = row.get("horizontal"), row.get("vertical")
        timestamp = row["timestamp"]
        if x is None or y is None or not math.isfinite(x) or not math.isfinite(y):
            state, previous_time = None, None
            result.update(horizontal=None, vertical=None, magnitude=None)
        else:
            dt = timestamp - previous_time if previous_time is not None else 0
            if state is None or dt <= 0 or dt > 1:
                state = (x, y)
            else:
                alpha = -math.expm1(-2 * math.pi * cutoff_hz * dt)
                state = tuple(old + alpha * (new - old) for old, new in zip(state, (x, y)))
            previous_time = timestamp
            result.update(horizontal=state[0], vertical=state[1], magnitude=math.hypot(*state))
        output.append(result)
    return output


class LiveWindow:
    def __init__(self, root, tk, ttk, worker, notice, history_seconds=10):
        self.root, self.worker = root, worker
        self.history = deque(maxlen=4000)
        self.history_seconds = history_seconds
        self.after_id = None
        self.closed = False
        self.minimum_timestamp = 0
        self.status = tk.StringVar(value="正在加载模型与采集设备…")
        self.values = tk.StringVar(value="H: —    V: —    大小: —")
        self.timing = tk.StringVar(value=f"目标采样 {worker.fps:g} Hz | 区域 {worker.region}")
        root.title("NanoSteady 实时推理")
        root.geometry("1060x530+8+8")
        root.minsize(860, 450)
        root.attributes("-topmost", True)
        ttk.Label(root, text=notice, foreground="#b75913").pack(anchor="w", padx=8, pady=3)
        ttk.Label(root, textvariable=self.values, font=("Arial", 12, "bold")).pack(anchor="w", padx=8, pady=3)
        ttk.Label(root, textvariable=self.timing).pack(anchor="w", padx=8)
        ttk.Label(root, textvariable=self.status).pack(anchor="w", padx=8)
        plots = ttk.Frame(root)
        plots.pack(fill="both", expand=True, padx=6, pady=5)
        plots.columnconfigure(0, weight=1, uniform="plots")
        plots.columnconfigure(1, weight=1, uniform="plots")
        plots.rowconfigure(1, weight=1)
        ttk.Label(plots, text="原始位移").grid(row=0, column=0, sticky="w")
        ttk.Label(plots, text="低通滤波后位移").grid(row=0, column=1, sticky="w")
        self.canvas = tk.Canvas(plots, bg="#1d222b", highlightthickness=0)
        self.canvas.grid(row=1, column=0, sticky="nsew", padx=(0, 3))
        self.filtered_canvas = tk.Canvas(plots, bg="#1d222b", highlightthickness=0)
        self.filtered_canvas.grid(row=1, column=1, sticky="nsew", padx=(3, 0))
        filtering = ttk.Frame(root)
        filtering.pack(fill="x", padx=8, pady=3)
        self.cutoff = tk.DoubleVar(value=1.0)
        self.cutoff_text = tk.StringVar()
        ttk.Label(filtering, text="低通截止频率").pack(side="left")
        ttk.Scale(filtering, from_=.05, to=10., variable=self.cutoff,
                  command=lambda _: self.filter_changed()).pack(side="left", fill="x", expand=True, padx=8)
        ttk.Label(filtering, textvariable=self.cutoff_text, width=10).pack(side="left")
        ttk.Label(filtering, text="越低越平滑，延迟越大").pack(side="left", padx=8)
        controls = ttk.Frame(root)
        controls.pack(fill="x", padx=8, pady=5)
        self.pause_button = ttk.Button(controls, text="暂停", command=self.pause)
        self.pause_button.pack(side="left")
        ttk.Button(controls, text="清空波形", command=self.clear).pack(side="left", padx=5)
        ttk.Button(controls, text="退出", command=self.close).pack(side="right")
        ttk.Label(controls, text="显示最近秒数").pack(side="left", padx=5)
        self.span = tk.StringVar(value=str(history_seconds))
        ttk.Combobox(controls, textvariable=self.span, values=("5", "10", "20", "60"), width=4, state="readonly").pack(side="left")
        self.span.trace_add("write", lambda *_: self.draw())
        self.canvas.bind("<Configure>", lambda _: self.draw())
        self.filtered_canvas.bind("<Configure>", lambda _: self.draw())
        self.filter_changed()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Escape>", lambda _: self.close())

    def start(self):
        # The display stays visible, but cannot become its own model input.
        exclude_from_capture(self.root)
        self.worker.start()
        self.pump()

    def pump(self):
        changed = False
        while True:
            try:
                value = self.worker.messages.get_nowait()
            except queue.Empty:
                break
            if "error" in value:
                self.status.set("错误：" + value["error"])
                self.history.append({"timestamp": time.perf_counter(), "horizontal": None, "vertical": None, "magnitude": None})
                changed = True
                continue
            if self.worker.paused.is_set() or value["timestamp"] < self.minimum_timestamp:
                continue
            self.history.append(value)
            changed = True
            self.status.set(value["reason"])
            if value["horizontal"] is None:
                self.values.set("H: —    V: —    大小: —")
            else:
                direction = "—" if value["direction"] is None else f"{value['direction']:.1f}°"
                self.values.set(f"H: {value['horizontal']:+.2f}  V: {value['vertical']:+.2f}  大小: {value['magnitude']:.2f} px")
                dt, cost = value["dt_ms"], value["processing_ms"]
                self.timing.set(f"{1000 / dt:.1f} Hz | dt {dt:.1f} ms | 处理 {cost:.1f} ms | 方向 {direction}")
        if changed:
            self.draw()
        self.after_id = self.root.after(40, self.pump)

    def filter_changed(self):
        self.cutoff_text.set(f"{self.cutoff.get():.2f} Hz")
        self.draw()

    def draw(self):
        raw = list(self.history)
        filtered = lowpass_rows(raw, self.cutoff.get())
        span = float(self.span.get())
        end = raw[-1]["timestamp"] if raw else 0
        rows = [row for row in raw if row["timestamp"] >= end - span]
        smooth = [row for row in filtered if row["timestamp"] >= end - span]
        limits = {key: max([1.] + [abs(row[key]) for row in rows + smooth
                                   if row.get(key) is not None and math.isfinite(row[key])]) * 1.1
                  for key in ("horizontal", "vertical", "magnitude")}
        self.draw_panel(self.canvas, rows, end, span, limits)
        self.draw_panel(self.filtered_canvas, smooth, end, span, limits)

    def draw_panel(self, canvas, rows, end, span, limits):
        canvas.delete("all")
        width, height = max(300, canvas.winfo_width()), max(210, canvas.winfo_height())
        if not rows:
            canvas.create_text(width / 2, height / 2, text="等待推理数据", fill="#ccd6e8")
            return
        xp = lambda timestamp: 52 + (timestamp - end + span) / span * (width - 66)
        for slot, (key, title, color) in enumerate((("horizontal", "水平位移 / px", "#66caff"),
                                                  ("vertical", "垂直位移 / px", "#7fe0a1"),
                                                  ("magnitude", "位移大小 / px", "#c5a3fa"))):
            top, bottom = slot * (height - 20) / 3 + 20, (slot + 1) * (height - 20) / 3 - 8
            limit = limits[key]
            low, high = (0, limit) if key == "magnitude" else (-limit, limit)
            yp = lambda value: bottom - (value - low) / (high - low) * (bottom - top)
            canvas.create_text(6, top - 11, text=title, anchor="w", fill=color)
            for value in (low, (low + high) / 2, high):
                canvas.create_line(52, yp(value), width - 14, yp(value), fill="#394452")
                canvas.create_text(47, yp(value), text=f"{value:.1f}", anchor="e", fill="#aab8c9", font=("Arial", 8))
            previous = None
            for row in rows:
                value = row.get(key)
                if value is None or not math.isfinite(value):
                    previous = None
                    continue
                point = xp(row["timestamp"]), yp(value)
                shade = color if row.get("input_ok", False) else "#f3a353"
                if previous is not None and row["timestamp"] - previous[0] <= 1:
                    canvas.create_line(*previous[1], *point, fill=shade, width=1.6, tags="wave")
                canvas.create_oval(point[0] - 1.5, point[1] - 1.5, point[0] + 1.5, point[1] + 1.5, fill=shade, outline=shade)
                previous = row["timestamp"], point
        canvas.create_text(55, height - 8, text=f"-{span:g} s", fill="#aab8c9", anchor="w")
        canvas.create_text(width - 14, height - 8, text="现在", fill="#aab8c9", anchor="e")

    def pause(self):
        if self.worker.paused.is_set():
            self.minimum_timestamp = time.perf_counter()
            self.worker.reset_requested.set()
            self.worker.paused.clear()
            self.pause_button.configure(text="暂停")
            self.status.set("继续采集，等待新的连续帧对")
        else:
            self.worker.paused.set()
            self.pause_button.configure(text="继续")
            self.status.set("已暂停")
            self.history.append({"timestamp": time.perf_counter(), "horizontal": None, "vertical": None, "magnitude": None})
            self.draw()

    def clear(self):
        self.history.clear()
        self.draw()

    def close(self):
        if self.closed:
            return
        if not self.worker.stop():
            self.status.set("正在等待采集线程退出，请稍后再次关闭")
            return
        self.closed = True
        if self.after_id is not None:
            self.root.after_cancel(self.after_id)
        self.root.destroy()


def choose_model(argument):
    if argument is not None:
        path = argument.expanduser().resolve()
    else:
        models = ([DEFAULT_MODEL] if DEFAULT_MODEL.is_file() else []) + sorted(
            MODELS_DIR.glob("*/model_float32.ts"), key=lambda path: path.stat().st_mtime, reverse=True)
        if not models:
            raise ValueError("未找到本地模型，请使用 --model 指定 .safetensors 或 .ts 文件")
        print("可用模型：")
        for i, path in enumerate(models, 1):
            print(f"  {i}. {path.parent.name}/{path.name}")
        def selection(value):
            index = int(value)
            if not 1 <= index <= len(models):
                raise ValueError("请输入列表内的编号")
            return models[index - 1]
        path = ask("模型编号", selection, 1)
    if not path.is_file():
        raise ValueError(f"模型不存在：{path}")
    if path.suffix not in (".safetensors", ".ts"):
        raise ValueError("--model 必须是 SEA-RAFT S 的 .safetensors 或原有 .ts 文件")
    return path


def main():
    parser = argparse.ArgumentParser(description="屏幕区域实时推理，左上角置顶输出波形（无鼠标控制）")
    parser.add_argument("--model", type=Path, help="SEA-RAFT S .safetensors 或 TorchScript .ts；默认选择 SEA-RAFT")
    parser.add_argument("--device", choices=("auto", "cuda", "cpu"), default="auto", help="SEA-RAFT 设备；auto 优先 CUDA")
    parser.add_argument("--max-side", type=int, default=640, help="SEA-RAFT 输入最长边，默认 640；较小值更快")
    parser.add_argument("--region", type=int, nargs=4, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"))
    parser.add_argument("--fps", type=float, default=6, help="目标采样频率，默认 6 Hz，范围 1–60")
    parser.add_argument("--history", type=int, default=10, choices=(5, 10, 20, 60))
    args = parser.parse_args()
    if sys.platform != "win32" or sys.getwindowsversion().build < 19041:
        parser.error("需要 Windows 10 2004 或更新版本")
    if not math.isfinite(args.fps) or not 1 <= args.fps <= 60:
        parser.error("--fps 必须在 1–60 之间")
    if not 128 <= args.max_side <= 1280:
        parser.error("--max-side 必须在 128–1280 之间")
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    import tkinter as tk
    from tkinter import ttk
    torch.set_num_threads(2)
    cv2.setNumThreads(1)
    root = tk.Tk()
    root.withdraw()
    border, window = None, None
    try:
        model_path = choose_model(args.model)
        width, height = root.winfo_screenwidth(), root.winfo_screenheight()
        if args.region is not None:
            region = parse_region(" ".join(map(str, args.region)), width, height)
        else:
            mode = ask("区域选择：1=鼠标拖框，2=输入坐标", selection_mode, "1")
            region = select_region(root, tk, width, height) if mode == "1" else ask(
                "区域 left top right bottom", lambda text: parse_region(text, width, height))
        notice = model_notice(model_path)
        print(f"模型：{model_path}\n区域：{region}\n{notice}")
        border = show_border(root, tk, region, width, height)
        worker = CaptureWorker(model_path, region, args.fps, (width, height), device=args.device, max_side=args.max_side)
        window = LiveWindow(root, tk, ttk, worker, notice, args.history)
        root.deiconify()
        window.start()
        root.mainloop()
    finally:
        if window is not None:
            window.worker.stop()
        try:
            root.destroy()
        except tk.TclError:
            pass


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\n已停止。")
    except Exception as error:
        print(f"错误：{error}", file=sys.stderr)
        sys.exit(1)
