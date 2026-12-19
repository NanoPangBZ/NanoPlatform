"""Reproducible synthetic pretraining + real-pair finetuning and held-out evaluation."""

import argparse
import csv
from datetime import datetime
import json
import os
from pathlib import Path
import platform
import random
import time

os.environ.setdefault("CUBLAS_WORKSPACE_CONFIG", ":4096:8")

import cv2
import numpy as np
import torch
from torch.utils.data import DataLoader

from data import MASK, RealPairs, SyntheticPairs, collect, load_images, split_pairs
from model import HEIGHT, OUTPUT_SCALE, WIDTH, MotionNet, decode

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from nanosteady_paths import MODELS_DIR


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def metrics(predicted, target):
    error = predicted - target
    epe = np.linalg.norm(error, axis=1)
    return {"count": len(target), "horizontal_mae_px": float(np.abs(error[:, 0]).mean()),
            "vertical_mae_px": float(np.abs(error[:, 1]).mean()), "mean_epe_px": float(epe.mean()),
            "median_epe_px": float(np.median(epe)), "p95_epe_px": float(np.percentile(epe, 95))}


@torch.inference_mode()
def predict(model, loader, device):
    model.eval()
    predictions, targets = [], []
    for frames, dt, target, sizes in loader:
        output = model(frames.to(device), dt.to(device)).cpu()
        predictions.append(decode(output, sizes).numpy())
        targets.append(decode(target, sizes).numpy())
    return np.concatenate(predictions), np.concatenate(targets)


def train_epoch(model, loader, optimizer, device):
    model.train()
    total, count = 0.0, 0
    for frames, dt, target, _sizes in loader:
        optimizer.zero_grad(set_to_none=True)
        prediction = model(frames.to(device), dt.to(device))
        loss = torch.nn.functional.huber_loss(prediction, target.to(device), delta=.1)
        if not torch.isfinite(loss):
            raise RuntimeError("训练损失非有限数，已停止")
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 5)
        optimizer.step()
        total += loss.item() * len(target)
        count += len(target)
    return total / count


def phase_baseline(pairs, images):
    window = cv2.createHanningWindow((WIDTH, HEIGHT), cv2.CV_32F)
    output = []
    for pair in pairs:
        a = images[pair["previous"]].astype(np.float32)
        b = images[pair["current"]].astype(np.float32)
        a[~MASK] = 128
        b[~MASK] = 128
        (x, y), response = cv2.phaseCorrelate(a - 128, b - 128, window)
        if not np.isfinite([x, y, response]).all():
            x, y = 0, 0
        output.append([x * pair["size"][0] / WIDTH, y * pair["size"][1] / HEIGHT])
    return np.array(output)


def prediction_plot(path, pairs, predictions, targets):
    image = np.full((760, 1400, 3), 24, np.uint8)
    ids = np.array([int(pair["frame_index"]) for pair in pairs])
    xs = 80 + (ids - ids.min()) / max(1, ids.max() - ids.min()) * 1270
    for channel, name in enumerate(("Horizontal shift (original px)", "Vertical shift (original px)")):
        top, bottom = 65 + channel * 350, 330 + channel * 350
        values = np.concatenate([predictions[:, channel], targets[:, channel]])
        low, high = float(values.min()), float(values.max())
        padding = max(1, (high - low) * .1)
        low, high = low - padding, high + padding
        yp = lambda value: round(bottom - (value - low) / (high - low) * (bottom - top))
        cv2.putText(image, name, (30, top - 25), 0, .65, (220, 220, 220), 1)
        for value in np.linspace(low, high, 5):
            y = yp(value)
            cv2.line(image, (80, y), (1350, y), (55, 55, 55), 1)
            cv2.putText(image, f"{value:.1f}", (5, y + 5), 0, .45, (160, 160, 160), 1)
        for source, color in ((targets, (90, 220, 90)), (predictions, (255, 190, 60))):
            for i, (x, value) in enumerate(zip(xs, source[:, channel])):
                point = (round(x), yp(value))
                cv2.circle(image, point, 2, color, -1)
                if i and pairs[i]["segment_id"] == pairs[i - 1]["segment_id"]:
                    cv2.line(image, (round(xs[i - 1]), yp(source[i - 1, channel])), point, color, 1)
        cv2.putText(image, f"frame {ids.min()} ... {ids.max()}   green=pseudo-label, blue=prediction", (100, bottom + 25), 0, .48, (185, 185, 185), 1)
    cv2.imencode(".png", image)[1].tofile(str(path))


def run(args):
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    torch.set_num_threads(args.cpu_threads)
    cv2.setNumThreads(1)
    if args.device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("请求 CUDA，但当前 PyTorch 无可用 CUDA 设备")
    device = torch.device("cuda" if torch.cuda.is_available() and args.device != "cpu" else "cpu")
    if device.type == "cuda":
        torch.cuda.manual_seed_all(args.seed)
        torch.backends.cudnn.benchmark = False
        torch.backends.cudnn.deterministic = True
        torch.backends.cudnn.allow_tf32 = False
    torch.use_deterministic_algorithms(True)
    session, pairs, audit = collect(args.session, args.reviewed_only, args.block_size)
    splits = split_pairs(pairs)
    output = args.output or MODELS_DIR / datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    config = vars(args).copy()
    config.update(session=str(session), output=str(output), device=str(device), torch=str(torch.__version__),
                  python=platform.python_version(), numpy=np.__version__, opencv=cv2.__version__,
                  cuda=torch.version.cuda, deterministic=True,
                  gpu=torch.cuda.get_device_name(0) if device.type == "cuda" else None)
    config = {key: str(value) if isinstance(value, Path) else value for key, value in config.items()}
    write_json(output / "config.json", config)
    write_json(output / "audit.json", audit)
    write_json(output / "status.json", {"status": "preparing", "output": str(output)})
    print(f"运行目录：{output}\n设备：{device} {config['gpu'] or ''}")
    print("帧对划分：", {name: len(subset) for name, subset in splits.items()}, flush=True)
    images, checksums = load_images(session, splits)
    write_json(output / "split.json", splits)
    write_json(output / "image_checksums.json", checksums)
    train_data = RealPairs(splits["train"], images, augment=True)
    loaders = {name: DataLoader(RealPairs(subset, images), batch_size=128, shuffle=False)
               for name, subset in splits.items()}
    real_loader = DataLoader(train_data, batch_size=args.batch_size, shuffle=True, num_workers=0,
                             generator=torch.Generator().manual_seed(args.seed))
    source_sets = {name: [images[key] for key in sorted({pair[k] for pair in subset for k in ("previous", "current")})]
                   for name, subset in splits.items()}
    synthetic = SyntheticPairs(source_sets["train"], args.synthetic_per_epoch, args.seed + 1000)
    synthetic_val = DataLoader(SyntheticPairs(source_sets["val"], 512, args.seed + 900000, augment=False), batch_size=128)
    synthetic_loader = DataLoader(synthetic, batch_size=args.batch_size, shuffle=True, num_workers=0,
                                  generator=torch.Generator().manual_seed(args.seed + 1))
    model = MotionNet().to(device)
    parameters = sum(parameter.numel() for parameter in model.parameters())
    print(f"参数数量：{parameters}；预训练合成样本 {args.synthetic_per_epoch * args.pretrain_epochs}", flush=True)
    best_epe, best_state, best_epoch = float("inf"), None, None
    history = []
    started = time.perf_counter()
    with (output / "history.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=["stage", "epoch", "train_huber", "val_epe_px", "val_horizontal_mae_px",
                                                 "val_vertical_mae_px", "synthetic_val_epe_input_px", "elapsed_seconds"])
        writer.writeheader()
        for stage, epochs, loader, learning_rate in (("pretrain", args.pretrain_epochs, synthetic_loader, 1e-3),
                                                    ("finetune", args.finetune_epochs, real_loader, 1e-4)):
            if stage == "finetune" and best_state is not None:
                model.load_state_dict(best_state)
            optimizer = torch.optim.AdamW(model.parameters(), lr=learning_rate, weight_decay=1e-4)
            stale = 0
            stage_best = float("inf")
            for epoch in range(1, epochs + 1):
                synthetic.epoch = epoch - 1
                loss = train_epoch(model, loader, optimizer, device)
                prediction, target = predict(model, loaders["val"], device)
                scores = metrics(prediction, target)
                synthetic_epe = None
                if stage == "pretrain":
                    sp, st = predict(model, synthetic_val, device)
                    synthetic_epe = metrics(sp, st)["mean_epe_px"]
                row = {"stage": stage, "epoch": epoch, "train_huber": loss,
                       "val_epe_px": scores["mean_epe_px"], "val_horizontal_mae_px": scores["horizontal_mae_px"],
                       "val_vertical_mae_px": scores["vertical_mae_px"], "synthetic_val_epe_input_px": synthetic_epe,
                       "elapsed_seconds": time.perf_counter() - started}
                history.append(row)
                writer.writerow(row)
                file.flush()
                if scores["mean_epe_px"] < best_epe:
                    best_epe = scores["mean_epe_px"]
                    best_state = {key: value.detach().cpu().clone() for key, value in model.state_dict().items()}
                    best_epoch = {"stage": stage, "epoch": epoch}
                    torch.save({"state_dict": best_state, "config": config, "best_epoch": best_epoch,
                                "val_epe_px": best_epe, "parameters": parameters}, output / "best.pt")
                if scores["mean_epe_px"] < stage_best - .01:
                    stage_best, stale = scores["mean_epe_px"], 0
                else:
                    stale += 1
                print(f"{stage} {epoch:03}/{epochs} loss={loss:.5f} val_EPE={scores['mean_epe_px']:.2f}px "
                      f"best={best_epe:.2f}px elapsed={row['elapsed_seconds']:.0f}s", flush=True)
                write_json(output / "status.json", {"status": "training", **row, "best_val_epe_px": best_epe})
                if stage == "finetune" and stale >= args.patience:
                    print(f"验证集连续 {stale} 轮未明显改善，提前停止。", flush=True)
                    break
    if best_state is None:
        raise RuntimeError("没有完成任何训练轮次")
    model.load_state_dict(best_state)
    train_targets = np.array([pair["target_px"] for pair in splits["train"]])
    train_time = np.array([[1, pair["dt_ms"] / 200] for pair in splits["train"]])
    dt_coefficients = np.linalg.lstsq(train_time, train_targets, rcond=None)[0]
    report = {"best_epoch": best_epoch, "parameters": parameters, "device": str(device), "dataset": audit,
              "split_counts": {name: len(subset) for name, subset in splits.items()},
              "elapsed_seconds": time.perf_counter() - started, "metrics": {},
              "limitations": ["One capture session only; test targets are unreviewed pseudo-labels, not independent ground truth.",
                              "No scoped-view labels, no INT8 conversion, no MCU timing validation.",
                              "Current sampling is about 6 Hz; this run does not validate 60 Hz performance.",
                              "Phase correlation is an independent simple baseline; the label-generating LK/ORB teacher is not an independent accuracy reference."]}
    for name, loader in loaders.items():
        prediction, target = predict(model, loader, device)
        baselines = {"model": prediction, "zero": np.zeros_like(target),
                     "train_median": np.broadcast_to(np.median(train_targets, axis=0), target.shape),
                     "train_mean": np.broadcast_to(train_targets.mean(axis=0), target.shape),
                     "dt_only_linear": np.array([[1, pair["dt_ms"] / 200] for pair in splits[name]]) @ dt_coefficients,
                     "phase_correlation": phase_baseline(splits[name], images)}
        report["metrics"][name] = {method: metrics(values, target) for method, values in baselines.items()}
        with (output / f"{name}_predictions.csv").open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["frame_index", "reference_frame_index", "segment_id", "dt_ms", "label_h_px", "label_v_px",
                             "pred_h_px", "pred_v_px", "epe_px"])
            for pair, pred, truth in zip(splits[name], prediction, target):
                writer.writerow([pair["frame_index"], pair["reference_frame_index"], pair["segment_id"], pair["dt_ms"],
                                 *truth.tolist(), *pred.tolist(), float(np.linalg.norm(pred - truth))])
        prediction_plot(output / f"{name}_waveforms.png", splits[name], prediction, target)
    cpu_model = model.cpu().eval()
    repeated_predictions = []
    with torch.inference_mode():
        for frames, dt, _target, sizes in loaders["test"]:
            identical = torch.stack((frames[:, 0], frames[:, 0]), dim=1)
            repeated_predictions.append(decode(cpu_model(identical, dt), sizes).numpy())
    repeated = np.concatenate(repeated_predictions)
    report["identical_frame_sanity"] = metrics(repeated, np.zeros_like(repeated))
    report["identical_frame_sanity_note"] = "The same image is supplied twice; true visual displacement is zero. Large errors indicate a learned motion prior rather than reliable pairwise correspondence."
    sample = next(iter(loaders["test"]))
    frames, dt = sample[0][:1], sample[1][:1]
    with torch.inference_mode():
        traced = torch.jit.trace(cpu_model, (frames, dt))
        traced.save(str(output / "model_float32.ts"))
        actual = cpu_model(frames, dt).numpy()
        restored = torch.jit.load(str(output / "model_float32.ts"))(frames, dt).numpy()
        np.testing.assert_allclose(restored, actual, atol=1e-6)
    np.savez_compressed(output / "golden_sample.npz", frames=frames.numpy(), dt=dt.numpy(),
                        normalized_output=actual, original_size=sample[3][:1].numpy())
    write_json(output / "preprocessing.json", {"version": 1, "width": WIDTH, "height": HEIGHT, "gray": "OpenCV IMREAD_GRAYSCALE",
               "normalization": "(gray - 128) / 128", "mask": "motion.background_mask; excluded pixels normalized to zero",
               "channel_order": ["previous", "current"], "dt": "dt_ms / 200", "output_scale_input_pixels": OUTPUT_SCALE,
               "decode": "output * 16 * [original_width/160, original_height/96]", "output": ["horizontal_shift_px", "vertical_shift_px"]})
    write_json(output / "report.json", report)
    lines = ["# Motion V1 training result", "", f"Best epoch: {best_epoch}. Parameters: {parameters}.", "",
             "Metrics are original-image pixels against pseudo-labels, not independently verified accuracy.", "",
             "| Split | Method | H MAE | V MAE | Mean EPE | P95 EPE |", "| --- | --- | ---: | ---: | ---: | ---: |"]
    for split, methods in report["metrics"].items():
        for name, values in methods.items():
            lines.append(f"| {split} | {name} | {values['horizontal_mae_px']:.2f} | {values['vertical_mae_px']:.2f} | "
                         f"{values['mean_epe_px']:.2f} | {values['p95_epe_px']:.2f} |")
    lines.extend(["", "Limitations:", ""] + [f"- {text}" for text in report["limitations"]])
    lines.extend(["", f"Identical-frame zero-motion sanity mean EPE: {report['identical_frame_sanity']['mean_epe_px']:.2f} px."])
    (output / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    write_json(output / "status.json", {"status": "complete", "best_epoch": best_epoch, "report": str(output / "report.json")})
    print(json.dumps(report["metrics"]["test"], ensure_ascii=False, indent=2), flush=True)
    print(f"训练完成：{output}", flush=True)
    return output


def main():
    parser = argparse.ArgumentParser(description="NanoSteady motion V1 training")
    parser.add_argument("session", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--seed", type=int, default=20261219)
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--pretrain-epochs", type=int, default=12)
    parser.add_argument("--synthetic-per-epoch", type=int, default=4096)
    parser.add_argument("--finetune-epochs", type=int, default=100)
    parser.add_argument("--patience", type=int, default=20)
    parser.add_argument("--block-size", type=int, default=300)
    parser.add_argument("--cpu-threads", type=int, default=4)
    parser.add_argument("--reviewed-only", action="store_true")
    args = parser.parse_args()
    for name in ("batch_size", "synthetic_per_epoch", "patience", "block_size", "cpu_threads"):
        if getattr(args, name) < 1:
            parser.error(f"{name} 必须大于零")
    if args.pretrain_epochs < 0 or args.finetune_epochs < 0 or not (args.pretrain_epochs + args.finetune_epochs):
        parser.error("至少执行一轮训练")
    run(args)


if __name__ == "__main__":
    main()
