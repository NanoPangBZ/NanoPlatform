# 屏幕实时推理与悬浮波形

Windows 10 2004 或更新版本，使用现有训练虚拟环境中的 PyTorch、NumPy、OpenCV，以及 DXcam、tkinter。程序只采集和展示模型输出，不控制鼠标，不保存屏幕图像。

在本目录的 PowerShell 中推荐使用启动入口，自动选择训练虚拟环境：

```powershell
.\run_realtime.bat
```

测试使用 `.\run_tests.bat`。`test_realtime.py` 是测试代码，实际推理程序为 `realtime.py`。直接执行系统 `python.exe` 可能因未安装 PyTorch 报错；无需重复安装，在本目录也可用 `..\training\.venv\Scripts\python.exe .\realtime.py` 启动。启动入口可转发 `--model`、`--region`、`--fps` 等参数，参数中的相对路径按当前工作目录解析。

在仓库根目录运行：

```powershell
project/NanoSteady/training/.venv/Scripts/python.exe project/NanoSteady/host_validation/realtime.py
```

CLI 首先列出本地 SEA-RAFT S，回车默认使用它；随后列出根目录 `models/NanoSteady/*/model_float32.ts` 中的旧模型。之后仍选择主显示器上的采集区域：鼠标拖框或输入 `left top right bottom`。区域坐标使用原始屏幕像素，右/下边界不包含在区域内。拖框时 Esc 可取消。

也可直接指定：

```powershell
project/NanoSteady/training/.venv/Scripts/python.exe project/NanoSteady/host_validation/realtime.py --model models/SEA-RAFT/Tartan-C-T432x960-S/model.safetensors --region 100 100 1380 820 --fps 6 --history 10
```

窗口默认位于屏幕左上角并置顶，显示水平位移、垂直位移、位移大小的滚动波形，以及方向角、实际帧间隔、处理耗时。单位为所选采集区域的原始像素，向右、向下为正；角度右=0°、下=90°。可调整窗口大小和位置，查看最近 5/10/20/60 秒数据。

左右并排显示原始位移与低通滤波后的位移，时间轴和纵轴范围保持一致。下方滑块实时调整截止频率（0.05–10 Hz，默认 1 Hz），调整后会重新计算保留的历史曲线。频率越低越平滑，响应延迟也越明显；截止频率接近或超过实际采样率的一半时，离散采样下的滤波作用有限。

低通采用一阶指数平滑，按实际时间间隔计算系数 `α = 1 - exp(-2πfcΔt)`；分别滤波水平、垂直位移后计算位移大小。缺失输出、暂停、超过 1 秒的间隔会断开并重建滤波状态，清空同时清除两侧波形。顶部数值仍显示原始估计。该滤波只平滑位移，未分离正常运镜和抖动。

- 红框标记采集范围。红框和悬浮窗均通过 Windows 自身窗口的 `WDA_EXCLUDEFROMCAPTURE` 属性排除出截图，避免反馈；设置失败时报告错误，不继续叠加采集。
- 暂停/继续会重新建立连续帧对，不把暂停前后的画面计算为一次位移。关闭窗口、点击退出或按 Esc 结束并释放采集设备。
- 首帧、尺寸变化、异常长间隔或无法拟合一致全局运动时显示缺口，不补零。
- 默认目标 6 Hz，可用 `--fps` 设置 1–60 Hz。实际速度受采集和推理耗时影响，窗口显示实际帧率；推理较慢时不会积压历史帧。
- SEA-RAFT 的内点比例用于判断运动一致性，不是正确率。人物、遮挡、低纹理、运动模糊、静止 HUD 和大面积运动前景仍可能导致错误。

SEA-RAFT 使用本地 `models/SEA-RAFT/source` 官方代码和完整的 S 型 safetensors 权重，加载过程不访问网络、不下载 ImageNet 权重。配置采用官方 `config/eval/sintel-S.json`，迭代 4 次。首次推理可能较慢。

默认 `--device auto`，优先 CUDA，无 GPU 时使用 CPU；可显式指定 `--device cuda` 或 `--device cpu`。默认 `--max-side 640`，图像保持比例缩小（每个轴最少 128 像素），RGB 输入范围 0–255，内部自动补齐到 8 的倍数。可降低为 `--max-side 320` 以提高速度。CPU 推理可能明显低于目标采样频率。

从光流均匀采样点，用 RANSAC 拟合包含平移、旋转和缩放的相似变换，显示区域中心的水平/垂直位移；分别还原横纵缩放后的原始像素单位。至少 50% 采样点须满足 1.5 输入像素内点阈值。界面显示的是画面内容的运动方向，包含正常运镜；没有做时间频率分离，也不是摄像头物理位移或独立抖动评分。建议选择背景占多数的区域。

仍可选择旧 `.ts` 模型：该路径保留原有 160×96 灰度、固定背景遮罩、时间差归一化、瞄准镜检查、CPU 推理以及 `split.json` / `assessment.json` 提示。SEA-RAFT 不沿用这些训练专用规则。

依赖已安装在现有训练环境；重建环境时运行：

```powershell
project/NanoSteady/training/.venv/Scripts/python.exe -m pip install -r project/NanoSteady/host_validation/requirements.txt
```

置顶窗口适用于桌面窗口或无边框全屏；独占全屏应用可能遮住它。第一版只支持主显示器。重新选择区域或模型请退出后重启。

测试使用合成图像和模拟采集设备，不会读取桌面或修改训练集：

```powershell
project/NanoSteady/training/.venv/Scripts/python.exe -m unittest discover -s project/NanoSteady/host_validation -p "test_*.py" -v
```
