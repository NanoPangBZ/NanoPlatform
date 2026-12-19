"""Interactive Windows primary-display capture. Run with Python 3.10+."""

import argparse
import csv
import ctypes
from ctypes import wintypes
from datetime import datetime
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nanosteady_paths import DATASETS_DIR


def positive_int(value):
    number = int(value)
    if number <= 0:
        raise ValueError("请输入大于 0 的整数")
    return number


def selection_mode(value):
    if value not in ("1", "2"):
        raise ValueError("请选择 1 或 2")
    return value


def ask(prompt, convert, default=None):
    while True:
        value = input(f"{prompt}" + (f" [{default}]" if default is not None else "") + ": ").strip()
        try:
            return convert(value or str(default))
        except ValueError as error:
            print(f"输入无效：{error}")


def parse_region(value, width, height):
    parts = tuple(int(part) for part in value.replace(",", " ").split())
    if len(parts) != 4:
        raise ValueError("格式为 left top right bottom，例如 100 100 740 580")
    left, top, right, bottom = parts
    if not (0 <= left < right <= width and 0 <= top < bottom <= height):
        raise ValueError(f"区域必须位于 {width}×{height} 主显示器内且宽高大于 0")
    return parts


def output_directory(value):
    # Accept paths pasted from Explorer, including quotes and spaces.
    try:
        path = Path(str(value).strip().strip('"')).expanduser().resolve()
        if path.exists():
            raise ValueError(f"目录已存在，请输入新的会话目录：{path}")
        for parent in path.parents:
            if parent.exists() and not parent.is_dir():
                raise ValueError(f"父路径不是目录：{parent}")
        return path
    except OSError as error:
        raise ValueError(f"无法使用此路径：{error}") from error


def select_region(root, tk, width, height):
    window = tk.Toplevel(root)
    window.overrideredirect(True)
    window.geometry(f"{width}x{height}+0+0")
    window.attributes("-topmost", True)
    window.attributes("-alpha", 0.3)
    canvas = tk.Canvas(window, bg="black", cursor="crosshair", highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    canvas.create_text(width // 2, 35, text="拖动鼠标选择采集区域；Esc 取消", fill="white", font=("Arial", 20))
    start = []
    result = []
    rectangle = None

    def press(event):
        nonlocal rectangle
        start[:] = [event.x_root, event.y_root]
        if rectangle is not None:
            canvas.delete(rectangle)
        rectangle = canvas.create_rectangle(*start, *start, outline="red", width=3)

    def drag(event):
        if start:
            canvas.coords(rectangle, *start, event.x_root, event.y_root)

    def release(event):
        if not start:
            return
        x, y = start
        region = (max(0, min(x, event.x_root)), max(0, min(y, event.y_root)),
                  min(width, max(x, event.x_root)), min(height, max(y, event.y_root)))
        if region[2] > region[0] and region[3] > region[1]:
            result.append(region)
            window.destroy()

    canvas.bind("<ButtonPress-1>", press)
    canvas.bind("<B1-Motion>", drag)
    canvas.bind("<ButtonRelease-1>", release)
    window.bind("<Escape>", lambda _: window.destroy())
    window.focus_force()
    root.wait_window(window)
    if not result:
        raise KeyboardInterrupt
    return result[0]


def show_border(root, tk, region, width, height):
    """Transparent, click-through overlay; draw the border outside the ROI."""
    left, top, right, bottom = region
    window = tk.Toplevel(root)
    window.overrideredirect(True)
    window.geometry(f"{width}x{height}+0+0")
    window.attributes("-topmost", True)
    window.attributes("-transparentcolor", "magenta")
    canvas = tk.Canvas(window, bg="magenta", highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    # At display edges the outside border is clipped, so draw those edges inside.
    strips = [(max(0, left - 3), max(0, top - 3), min(width, right + 3), top if top else 3),
              (max(0, left - 3), bottom if bottom < height else height - 3, min(width, right + 3), min(height, bottom + 3)),
              (max(0, left - 3), top, left if left else 3, bottom),
              (right if right < width else width - 3, top, min(width, right + 3), bottom)]
    for strip in strips:
        canvas.create_rectangle(*strip, fill="red", outline="")
    root.update()
    user32 = ctypes.windll.user32
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = wintypes.LONG
    user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
    user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
    hwnd = user32.GetParent(window.winfo_id())
    style = user32.GetWindowLongW(hwnd, -20)
    user32.SetWindowLongW(hwnd, -20, style | 0x80000 | 0x20 | 0x08000000)
    # Exclude the marker itself from DXGI capture, including screen-edge borders.
    if not user32.SetWindowDisplayAffinity(hwnd, 0x11):
        window.destroy()
        raise RuntimeError("无法将区域标记排除出截图，请使用 Windows 10 2004 或更新版本")
    return window


def capture(camera, cv2, root, region, count, fps, output):
    output.mkdir(parents=True, exist_ok=False)
    images = output / "frames"
    images.mkdir()
    metadata = {
        "created_at": datetime.now().astimezone().isoformat(),
        "region_ltrb": region, "requested_frames": count, "target_fps": fps,
        "display": "primary", "color_format": "BGR", "saved_frames": 0,
        "status": "capturing", "sampling": "synchronous; unchanged frames may repeat",
        "timestamp_clock": "time.perf_counter_ns; host grab start/end, not presentation time",
    }
    session_path = output / "session.json"
    saved = 0
    started = time.perf_counter()
    try:
        session_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
        with (output / "frames.csv").open("w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow(["frame_index", "file", "grab_start_ns", "grab_end_ns"])
            deadline = time.perf_counter()
            last_success = deadline
            while saved < count:
                root.update()
                remaining = deadline - time.perf_counter()
                if remaining > 0:
                    time.sleep(min(remaining, 0.01))
                    continue
                before = time.perf_counter_ns()
                frame = camera.grab(region=region, new_frame_only=False)
                after = time.perf_counter_ns()
                if frame is None:
                    if time.perf_counter() - last_success > 10:
                        raise RuntimeError("连续 10 秒无法获取画面")
                    time.sleep(0.01)
                    continue
                last_success = time.perf_counter()
                relative = f"frames/{saved:06d}.png"
                # imencode/tofile also supports Windows paths containing Chinese.
                ok, encoded = cv2.imencode(".png", frame)
                if not ok:
                    raise RuntimeError("PNG 编码失败")
                encoded.tofile(str(output / relative))
                writer.writerow([saved, relative, before, after])
                file.flush()
                saved += 1
                if saved == 1 or saved % max(1, fps) == 0 or saved == count:
                    print(f"\r已保存 {saved}/{count} 帧", end="", flush=True)
                # Do not burst to catch up when PNG writing exceeds the frame budget.
                deadline = max(deadline + 1 / fps, time.perf_counter())
        metadata["status"] = "complete"
    except KeyboardInterrupt:
        metadata["status"] = "cancelled"
        print("\n已停止，保留已保存的帧。")
    except Exception as error:
        metadata["status"] = "error"
        metadata["error"] = str(error)
        raise
    finally:
        metadata["saved_frames"] = saved
        metadata["elapsed_seconds"] = time.perf_counter() - started
        session_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n采集结果：{saved}/{count} 帧 → {output.resolve()}")


def main():
    parser = argparse.ArgumentParser(description="NanoSteady 主显示器交互采集工具")
    parser.add_argument("--output", type=Path, help="新建的会话目录（不可已存在）")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("仅支持 Windows 10 2004 或更新版本")
    if sys.getwindowsversion().build < 19041:
        parser.error("需要 Windows 10 2004（build 19041）或更新版本")
    # Set physical pixel coordinates before importing/initializing GUI libraries.
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    import tkinter as tk
    try:
        import cv2
        import dxcam
    except ImportError as error:
        raise RuntimeError("请先执行 python -m pip install -r project/NanoSteady/data_collection/requirements.txt") from error

    root = tk.Tk()
    root.withdraw()
    camera = None
    try:
        width, height = root.winfo_screenwidth(), root.winfo_screenheight()
        print(f"NanoSteady 采集工具 | 主显示器 {width}×{height} | Ctrl+C 停止")
        mode = ask("区域选择：1=鼠标拖框，2=输入坐标", selection_mode, "1")
        if mode == "1":
            region = select_region(root, tk, width, height)
        else:
            region = ask("区域 left top right bottom", lambda x: parse_region(x, width, height))
        count = ask("采集帧数", positive_int, 120)
        fps = ask("目标采样帧率 FPS", positive_int, 30)
        default_output = DATASETS_DIR / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        output = (output_directory(args.output) if args.output is not None else
                  ask("采集保存目录（新会话目录，回车使用默认值）", output_directory, default_output))
        print(f"保存目录：{output}")
        print(f"区域：{region}，尺寸：{region[2] - region[0]}×{region[3] - region[1]}")
        camera = dxcam.create(output_color="BGR")
        if (camera.width, camera.height) != (width, height):
            raise RuntimeError("DXcam 输出尺寸与主显示器不一致，请检查多显示器配置")
        show_border(root, tk, region, width, height)
        print("红框已显示；请切换到待采集画面，3 秒后开始。")
        until = time.perf_counter() + 3
        while time.perf_counter() < until:
            root.update()
            time.sleep(0.01)
        capture(camera, cv2, root, region, count, fps, output)
    finally:
        try:
            if camera is not None:
                camera.release()
        finally:
            root.destroy()


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\n已取消。")
    except Exception as error:
        print(f"\n错误：{error}", file=sys.stderr)
        sys.exit(1)
