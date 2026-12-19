# Motion V1 训练与离线推理

工具代码在本目录；数据集统一位于仓库根目录 `datasets/NanoSteady/`，所有权重、训练过程和评估产物位于根目录 `models/NanoSteady/`，两个目录均不参与 Git 提交。Python 虚拟环境仍留在本目录的 `.venv/`，由局部忽略规则排除。

网络、标签和部署规划见 [MODEL_PLAN.md](MODEL_PLAN.md)。此处训练的是相邻两张已采集画面之间的背景运动，不是尚未采集帧的未来预测。

## 环境

Python 3.12，PyTorch 2.7.1。建议使用独立虚拟环境。已有 NumPy/OpenCV 可通过 `--system-site-packages` 复用：

```powershell
python -m venv --system-site-packages project/NanoSteady/training/.venv
project/NanoSteady/training/.venv/Scripts/python.exe -m pip install torch==2.7.1 --index-url https://download.pytorch.org/whl/cu126
```

上述命令用于驱动支持 CUDA 12.6 的 NVIDIA GPU。CPU 环境可安装 `requirements.txt` 中的依赖，并在训练时指定 `--device cpu`。更换安装平台时参考 [PyTorch 官方安装说明](https://pytorch.org/get-started/locally/)。

## 开始训练

在仓库根目录执行：

```powershell
project/NanoSteady/training/.venv/Scripts/python.exe project/NanoSteady/training/train.py datasets/NanoSteady/20261219_161442_905743 --device cuda
```

默认使用 707 对中的有效连续帧对（具体数量以当前标签为准）。`--reviewed-only` 可限定人工确认标签，没有此类标签时会明确报错。

训练流程：

1. 检查 v2 标签、连续性、帧列表及图像路径；保存标注和原图校验值。
2. 同一个连续片段完全放在同一组。按片段起始原始帧号的 300 帧时间块合并相邻片段，再按时间顺序划分训练、验证和测试。验证、测试都不与训练共享原始图像。
3. 从训练组原图在线合成已知平移、小角度旋转/缩放，预训练 12×4096=49152 对；合成验证仅取验证组的源图。
4. 使用真实有效帧对微调，最多 100 轮，验证 EPE 连续 20 轮无明显改善时早停。训练损失为归一化双分量 Huber，delta=0.1。
5. 使用真实验证集的二维端点误差选择最佳模型，全部训练结束后才计算测试指标；不会用测试集选择轮次。
6. 输出原始像素单位的水平/垂直 MAE、平均/中位数/P95 端点误差，并比较零位移、训练集均值/中位数常量、只使用时间差的线性回归，以及相位相关基线。额外用相同图片作为两帧输入检查零运动；若仍输出较大位移，说明模型可能依赖运动先验而非可靠的双帧匹配。

可通过 `--seed`、`--batch-size`、`--pretrain-epochs`、`--synthetic-per-epoch`、`--finetune-epochs`、`--patience`、`--block-size`、`--cpu-threads` 调整配置。`--output` 必须指定一个尚不存在的目录。运行期间不修改原始数据或标签。

## 输出文件

默认保存至 `models/NanoSteady/<时间>/`，不纳入版本控制：

- `best.pt`：按验证集选择的网络参数、配置和轮次。
- `model_float32.ts`：可直接加载的浮点 TorchScript 推理模型，两个输入为 `[N,2,96,160]` 图像和 `[N,1]` 时间差。
- `preprocessing.json`：灰度、屏蔽、归一化、时间差和输出解码约定。
- `golden_sample.npz`：导出模型一致性检查的输入/输出样本。
- `config.json`、`audit.json`、`split.json`、`image_checksums.json`：环境、标签版本、精确划分和原图校验值。
- `history.csv`、`status.json`：训练过程和运行状态。
- `train/val/test_predictions.csv` 与对应 `*_waveforms.png`：预测与标签的原始帧序号、位移、误差和波形。
- `report.json`、`REPORT.md`：最终指标与限制。

原始网络输出是缩放图像像素位移再除以 16，按 `output * 16 * [原宽/160, 原高/96]` 解码。模型没有置信度输出，不使用 Softmax。

## 离线推理

```powershell
project/NanoSteady/training/.venv/Scripts/python.exe project/NanoSteady/training/predict.py "models/NanoSteady/<训练时间>/model_float32.ts" datasets/NanoSteady/20261219_161442_905743 --frame-index 9
```

输入原始当前帧序号，自动读取其参考帧和实际时间差。片段起点、缺失时间、尺寸变化及检测到未校准大型瞄准镜画面时返回无效。输出水平/垂直位移、大小、方向和元数据，不产生鼠标动作。这里的 `valid` 只表示输入规则通过，不能当作学习到的可靠性分数。

## 结果的适用范围

这是单次采集会话的首轮实验，测试目标仍是未人工复核的伪标签。测得的是对标注结果的拟合程度，不是独立确认的位移准确率。标注器本身不能作为其生成标签的独立零误差基线，故额外报告简单的相位相关算法。

合成图像来自现有截图，枪械动画和遮挡只做近似扰动，不能代替可控渲染场景的真实相机运动。当前数据约 6 Hz，不验证 60 Hz；瞄准镜画面、端侧量化与 MCU 实时性也尚未验证。

测试命令：

```powershell
project/NanoSteady/training/.venv/Scripts/python.exe -m unittest discover -s project/NanoSteady/training -p test_training.py -v
```

## 首轮实验记录

`models/NanoSteady/20261219_183753_246676/`：RTX 3070 Ti 上完成 12 轮合成预训练、23 轮真实数据微调后早停。划分为训练 478 对、验证 134 对、测试 95 对。最终选择预训练第 11 轮，真实数据微调未改善验证结果。

测试平均端点误差：CNN 79.32 px，零位移 46.02 px，相位相关 12.18 px。同一张图输入两次的零运动检查，CNN 仍输出平均 60.03 px 的位移，说明首版网络没有可靠学习双帧对应关系。当前模型不适合部署或接入闭环；权重保留供复现和诊断，详见该目录的 `assessment.json`、`REPORT.md` 和预测波形。

下一轮应优先验证显式特征相关性结构和零运动约束，补充人工真值、不同场景与采样间隔。已查看的本轮测试集只能继续作为诊断集，不能反复调整后仍称其为未使用的独立测试集。
