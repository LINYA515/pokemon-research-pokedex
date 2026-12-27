"""检查断点内容，并在新进程中重新加载导出权重生成固定验证图。"""
from __future__ import annotations

import argparse
import csv
import json
import time
from pathlib import Path

from budget import execution_deadline, quote

from common import digest, file_hash, local_model_manifest, model_load_options, read_json, utc_now, write_json

VALIDATION_PROMPTS = [
    "A small purple fantasy bird with rounded wings, clean cartoon creature illustration, white background.",
    "A friendly orange turtle with a leaf shaped shell, clean cartoon creature illustration, white background.",
    "A silver blue fantasy fox with long ears, clean cartoon creature illustration, white background.",
    "A green fantasy lizard with a curled tail, clean cartoon creature illustration, white background.",
]


def checkpoint_state(path):
    path = Path(path).resolve()
    names = {item.name for item in path.iterdir() if item.is_file()}
    return {"path": str(path), "adapter": "pytorch_lora_weights.safetensors" in names, "optimizer": any(name.startswith("optimizer") for name in names), "scheduler": any(name.startswith("scheduler") for name in names), "random_state": any(name.startswith("random_states") for name in names), "files": {name: file_hash(path / name) for name in sorted(names)}}


def inspect_run(run):
    run = Path(run)
    config = read_json(run / "run_config.json")
    states = [checkpoint_state(path) for path in sorted(run.glob("checkpoint-*")) if path.is_dir()]
    results = [read_json(path) for path in sorted(run.glob("result-*.json"))]
    successful = [result for result in results if result.get("exit_code") == 0 and not result.get("timed_out") and result.get("loss_finite") and result.get("last_step", 0) >= config["steps"]]
    resumed = any(result.get("resume") and result.get("resume_message_verified") and result.get("exit_code") == 0 and result.get("last_step", 0) >= config["steps"] for result in results)
    complete_states = bool(states) and all(all(state[key] for key in ("adapter", "optimizer", "scheduler", "random_state")) for state in states)
    return {"created_at": utc_now(), "run_directory": str(run.resolve()), "config": config, "checkpoints": states, "result_files": {path.name: file_hash(path) for path in sorted(run.glob("result-*.json"))}, "training_complete": bool(successful), "resume_verified": resumed, "checkpoint_state_complete": complete_states, "reload_verified": False, "passed": False}


def validate_pilot_verification(path):
    """复核实际文件与图片，不只信任报告中的 passed 布尔值。"""
    report = read_json(path)
    run = Path(report["run_directory"])
    current = inspect_run(run)
    if current["config"]["stage"] != "pilot" or not all(current[key] for key in ("training_complete", "resume_verified", "checkpoint_state_complete")):
        raise ValueError("试训真实日志或完整检查点未通过复核")
    if current["result_files"] != report.get("result_files") or current["config"] != report.get("config"):
        raise ValueError("试训记录在验证后发生变化")
    if current["checkpoints"] != report.get("checkpoints"):
        raise ValueError("试训检查点权重或优化器状态在验证后发生变化")
    samples = report.get("samples", [])
    if not samples or not report.get("reload_verified") or report.get("validation_prompts_sha256") != digest(VALIDATION_PROMPTS):
        raise ValueError("缺少固定验证图的重新加载证据")
    expected = {(Path(state["path"]).name, prompt, 1700 + number) for state in current["checkpoints"] for number, prompt in enumerate(VALIDATION_PROMPTS)}
    if {(sample["checkpoint"], sample["prompt"], sample["seed"]) for sample in samples} != expected or len(samples) != len(expected):
        raise ValueError("试训检查点的固定验证图不完整")
    for sample in samples:
        if file_hash(sample["image"]) != sample["sha256"]:
            raise ValueError("试训验证图缺失或改变")
    return report


def reload_images(args, report):
    import torch
    from diffusers import DDIMScheduler, StableDiffusionPipeline
    from diffusers.models.attention_processor import AttnProcessor2_0
    local_model_manifest(args.model)
    run = Path(args.run)
    output = Path(args.output).resolve()
    pipe = StableDiffusionPipeline.from_pretrained(args.model, torch_dtype=torch.bfloat16, local_files_only=True, **model_load_options(args.model)).to("cuda")
    pipe.scheduler = DDIMScheduler.from_config(pipe.scheduler.config)
    pipe.unet.set_attn_processor(AttnProcessor2_0())
    samples = []
    for checkpoint in report["checkpoints"]:
        folder = Path(checkpoint["path"])
        pipe.load_lora_weights(str(folder), weight_name="pytorch_lora_weights.safetensors")
        for number, prompt in enumerate(VALIDATION_PROMPTS):
            started = time.monotonic()
            result = pipe(prompt, width=512, height=512, num_inference_steps=30, guidance_scale=7.5, generator=torch.Generator("cpu").manual_seed(1700 + number))
            target = output / folder.name / f"validation-{number + 1}.png"
            target.parent.mkdir(parents=True, exist_ok=True)
            result.images[0].save(target)
            samples.append({"checkpoint": folder.name, "prompt": prompt, "seed": 1700 + number, "image": str(target), "sha256": file_hash(target), "seconds": time.monotonic() - started, "safety_flag": bool(result.nsfw_content_detected and result.nsfw_content_detected[0]), "human_rating": None})
        pipe.unload_lora_weights()
    report["samples"] = samples
    report["validation_prompts_sha256"] = digest(VALIDATION_PROMPTS)
    report["reload_verified"] = bool(samples)
    report["passed"] = report["training_complete"] and report["checkpoint_state_complete"] and report["reload_verified"] and (report["resume_verified"] if report["config"]["stage"] == "pilot" else True)
    report["selected_checkpoint"] = None
    report["selection_note"] = "验证图已生成不等于最佳检查点已选；人工依据固定验证图评分，不使用正式24需求选模型。"
    selection = output / "checkpoint-selection.csv"
    if not selection.exists():
        with selection.open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.DictWriter(stream, fieldnames=("checkpoint", "prompt", "seed", "image", "theme_1_to_5", "shape_1_to_5", "integrity_1_to_5", "copying_concern", "comment"))
            writer.writeheader()
            for sample in samples:
                writer.writerow({key: sample[key] for key in ("checkpoint", "prompt", "seed", "image")})
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--model")
    parser.add_argument("--output", required=True)
    parser.add_argument("--reload", action="store_true", help="实际加载权重生成图片，会使用 GPU；不训练")
    parser.add_argument("--billing")
    parser.add_argument("--wall-hours", type=float)
    args = parser.parse_args()
    report = inspect_run(args.run)
    if args.reload:
        if not args.model or not args.billing or not args.wall_hours:
            raise ValueError("服务器重新加载验证需要 --model、--billing、--wall-hours")
        estimate = quote(read_json(args.billing), report["config"]["stage"], args.wall_hours * 3600)
        if not estimate["allowed"]:
            raise ValueError("；".join(estimate["errors"]))
        report["budget_quote"] = estimate
        report["billing_stopped"] = False
        try:
            with execution_deadline(args.wall_hours * 3600):
                report = reload_images(args, report)
        except TimeoutError as exc:
            report.update(passed=False, timed_out=True, error=str(exc))
    write_json(Path(args.output) / "verification.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
