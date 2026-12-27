"""校验后调用冻结的官方训练脚本；默认仅打印命令。"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

from budget import quote
from common import MODEL_ID, MODEL_REVISION, ROOT, digest, file_hash, local_model_manifest, model_load_options, read_json, utc_now, verify_dataset, write_json

OFFICIAL_SHA256 = "3dcc88d582bb9f20d4e72278f0a76749a1190ed43a6521b2cdb297efa512136a"


def validate_resume(checkpoint, target_steps):
    if Path(checkpoint).name != checkpoint or not checkpoint.startswith("checkpoint-"):
        raise ValueError("恢复参数须为当前输出目录中的 checkpoint-N 目录名")
    try:
        step = int(checkpoint.removeprefix("checkpoint-"))
    except ValueError as exc:
        raise ValueError("恢复检查点步数无效") from exc
    if not 0 < step < target_steps:
        raise ValueError("恢复起点必须小于目标步数；已完成检查点不应再次执行训练")
    return step


def check_resume_destination(output, resume_step):
    """恢复不得覆盖更晚的历史检查点；需先将起点导出至新目录。"""
    later = []
    for checkpoint in Path(output).glob("checkpoint-*"):
        suffix = checkpoint.name.removeprefix("checkpoint-")
        if checkpoint.is_dir() and suffix.isdigit() and int(suffix) > resume_step:
            later.append(checkpoint.name)
    if later:
        raise ValueError("恢复目录已有更晚检查点，可能覆盖原过程数据：" + ", ".join(sorted(later)) + "；请导出起点至新的恢复目录")


def build_command(model, data, output, stage, resume=None):
    steps = 100 if stage == "pilot" else 1500
    command = [sys.executable, str(ROOT / "vendor" / "train_text_to_image_lora.py"), "--pretrained_model_name_or_path", str(Path(model).resolve()), "--train_data_dir", str(Path(data).resolve() / "train"), "--output_dir", str(Path(output).resolve()), "--resolution", "512", "--center_crop", "--train_batch_size", "4", "--gradient_accumulation_steps", "1", "--rank", "8", "--learning_rate", "1e-4", "--lr_scheduler", "cosine", "--lr_warmup_steps", "0", "--max_train_steps", str(steps), "--checkpointing_steps", "50" if stage == "pilot" else "500", "--mixed_precision", "bf16", "--report_to", "tensorboard", "--dataloader_num_workers", "0", "--seed", "42"]
    if resume:
        validate_resume(resume, steps)
        command.extend(["--resume_from_checkpoint", str(resume)])
    if model_load_options(model):
        command.extend(["--variant", "fp16"])
    return command


def summarize_events(output):
    from tensorboard.backend.event_processing.event_accumulator import EventAccumulator
    points = []
    for event in Path(output).rglob("events.out.tfevents.*"):
        accumulator = EventAccumulator(str(event)).Reload()
        if "train_loss" in accumulator.Tags().get("scalars", []):
            points.extend(accumulator.Scalars("train_loss"))
    points.sort(key=lambda point: point.wall_time)
    intervals = [(b.wall_time - a.wall_time) / (b.step - a.step) for a, b in zip(points, points[1:]) if b.step > a.step and a.step >= 10]
    return {"logged_updates": len(points), "last_step": max((point.step for point in points), default=0), "loss_finite": all(__import__("math").isfinite(point.value) for point in points), "median_seconds_per_update_after_step_10": statistics.median(intervals) if intervals else None, "timing_note": "TensorBoard 更新事件间隔包含当时的数据读取与检查点开销；不是 GPU 内核净时间"}


def run(args):
    command = build_command(args.model, args.data, args.output, args.stage, args.resume)
    if not args.execute:
        print(json.dumps({"dry_run": True, "command": command, "note": "未开始训练；执行需 --execute、环境通过记录、计费资料和预算时长"}, ensure_ascii=False, indent=2))
        return 0
    if not args.billing or not args.wall_hours or not args.preflight:
        raise ValueError("执行必须提供 --billing、--wall-hours、--preflight")
    if not read_json(args.preflight).get("ready"):
        raise ValueError("CUDA 环境预检未通过")
    if args.stage == "train":
        if not args.pilot_verification:
            raise ValueError("正式训练前必须提供 --pilot-verification")
        from verify_run import validate_pilot_verification
        validate_pilot_verification(args.pilot_verification)
    estimate = quote(read_json(args.billing), args.stage, args.wall_hours * 3600)
    if not estimate["allowed"]:
        raise ValueError("；".join(estimate["errors"]))
    trainer = ROOT / "vendor" / "train_text_to_image_lora.py"
    if not trainer.is_file():
        raise FileNotFoundError("请先运行 python download_trainer.py 获取指定版本的 Diffusers 训练脚本")
    if file_hash(trainer) != OFFICIAL_SHA256:
        raise ValueError("官方训练脚本哈希变化")
    source = local_model_manifest(args.model)
    text_encoder = Path(args.model) / "text_encoder"
    if not any((text_encoder / name).is_file() for name in ("model.safetensors", "pytorch_model.bin")):
        raise ValueError("冻结官方训练脚本要求 text_encoder 标准权重名 model.safetensors；仅 fp16 命名目录可供推理，但须另准备训练模型目录并更新来源清单")
    data = verify_dataset(args.data)
    if args.stage == "train":
        validate_training_review(data, getattr(args, "accept_ai_reviewed_data", False))
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    config = {"stage": args.stage, "model_id": MODEL_ID, "model_revision": MODEL_REVISION, "data_sha256": data["records_sha256"], "official_script_sha256": OFFICIAL_SHA256, "resolution": 512, "rank": 8, "batch_size": 4, "accumulation": 1, "learning_rate": 1e-4, "steps": 100 if args.stage == "pilot" else 1500, "precision": "bf16", "seed": 42, "base_manifest_sha256": digest(source)}
    if args.stage == "train":
        config["data_review_status"] = data["review_status"]
    config_hash = digest(config)
    if args.resume:
        resume_step = validate_resume(args.resume, config["steps"])
        check_resume_destination(output, resume_step)
        if not (output / args.resume).is_dir() or not (output / "run_config.json").is_file():
            raise ValueError("恢复检查点不在当前运行目录中")
        if read_json(output / "run_config.json")["config_sha256"] != config_hash:
            raise ValueError("恢复时配置、模型或数据与原运行不一致")
    elif (output / "run_config.json").exists() or list(output.glob("checkpoint-*")):
        raise ValueError("新训练须使用空输出目录，避免混入试训或历史结果")
    write_json(output / "run_config.json", {**config, "config_sha256": config_hash})
    run_id = str(time.time_ns())
    write_json(output / f"launch-{run_id}.json", {"created_at": utc_now(), "command": command, "resume": args.resume, "budget": estimate})
    environment = dict(os.environ, HF_HUB_OFFLINE="1", HF_DATASETS_OFFLINE="1", TOKENIZERS_PARALLELISM="false")
    started = time.monotonic()
    samples = []
    log_path = output / f"console-{run_id}.log"
    timed_out = False
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=environment)
        try:
            while process.poll() is None:
                if time.monotonic() - started >= args.wall_hours * 3600:
                    timed_out = True
                    process.terminate()
                    break
                try:
                    raw = subprocess.check_output(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"], text=True, timeout=3)
                    for line in raw.splitlines():
                        pid, used = [part.strip() for part in line.split(",")]
                        if pid == str(process.pid) and used.isdigit():
                            samples.append(int(used))
                except (subprocess.SubprocessError, OSError, ValueError):
                    pass
                time.sleep(2)
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        except BaseException:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            raise
    summary = {"created_at": utc_now(), "exit_code": process.returncode, "timed_out": timed_out, "wall_seconds": time.monotonic() - started, "resume": args.resume, "process_sampled_peak_gpu_mib": max(samples, default=None), "memory_note": "nvidia-smi 每两秒采样进程占用，可能漏掉瞬时峰值", "budget_quote": estimate, "billing_stopped": False}
    summary["resume_message_verified"] = bool(args.resume and f"Resuming from checkpoint {args.resume}" in log_path.read_text(encoding="utf-8", errors="replace"))
    try:
        summary.update(summarize_events(output))
    except Exception as exc:
        summary["timing_read_error"] = str(exc)
    write_json(output / f"result-{run_id}.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("训练进程结束；仍须执行平台停止/释放操作并核验账单状态：" + estimate["stop_billing_instructions"])
    return 0 if process.returncode == 0 and not timed_out else 2


def validate_training_review(data, accept_ai_reviewed_data=False):
    """默认仍要求人工审核；用户接受AI口径时须显式启用。"""
    if data.get("review_status") == "reviewed":
        return
    if data.get("review_status") == "ai_reviewed" and accept_ai_reviewed_data:
        return
    raise ValueError("正式训练须冻结审核数据；AI审查数据须显式--accept-ai-reviewed-data且不能称为人工审核")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--data", default=str(ROOT / "data" / "pokemon-v1"))
    parser.add_argument("--output", required=True)
    parser.add_argument("--stage", choices=("pilot", "train"), required=True)
    parser.add_argument("--resume", help="当前输出目录中的 checkpoint-50 等目录名")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--billing")
    parser.add_argument("--wall-hours", type=float)
    parser.add_argument("--preflight")
    parser.add_argument("--pilot-verification")
    parser.add_argument("--accept-ai-reviewed-data", action="store_true")
    raise SystemExit(run(parser.parse_args()))
