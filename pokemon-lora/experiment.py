"""生成四组实验计划，按冻结配置执行和恢复 288 张对照图。"""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

from budget import execution_deadline, quote
from common import MODEL_ID, MODEL_REVISION, SEEDS, digest, file_hash, local_model_manifest, model_load_options, read_json, utc_now, write_json, write_jsonl


def build_plan(requirements):
    if len(requirements) != 24 or len({row["requirement_id"] for row in requirements}) != 24:
        raise ValueError("实验必须包含 24 个唯一需求")
    expected = {(theme, body, stage) for theme in ("fire", "water", "grass", "electric") for body in ("biped", "quadruped", "serpentine") for stage in ("juvenile", "adult")}
    if {(row["theme"], row["body"], row["stage"]) for row in requirements} != expected:
        raise ValueError("需求必须完整覆盖 4 种主题 × 3 种形态 × 2 个阶段")
    plan = []
    for row in sorted(requirements, key=lambda item: item["requirement_id"]):
        for key in ("raw_prompt", "enhanced_prompt"):
            if not isinstance(row[key], str) or not row[key].strip():
                raise ValueError(f"{key} 为空")
        for seed in SEEDS:
            for group, use_lora, enhanced in (("G0", False, False), ("G1", False, True), ("G2", True, False), ("G3", True, True)):
                job_id = "img-" + digest([row["requirement_id"], seed, group])[:20]
                plan.append({"job_id": job_id, "requirement_id": row["requirement_id"], "group": group, "seed": seed, "use_lora": use_lora, "prompt": row["enhanced_prompt"] if enhanced else row["raw_prompt"], "raw_prompt": row["raw_prompt"], "enhanced_prompt": row["enhanced_prompt"], "evidence": row.get("evidence", []), "theme": row["theme"], "body": row["body"], "stage": row["stage"]})
    return plan


def can_resume(metadata, job, config_hash, image):
    return metadata.get("status") == "succeeded" and metadata.get("config_sha256") == config_hash and metadata.get("job_sha256") == digest(job) and Path(image).is_file() and metadata.get("image_sha256") == file_hash(image)


def execute(args, jobs):
    if not args.wall_hours:
        raise ValueError("执行需要 --wall-hours")
    started = time.monotonic()
    try:
        with execution_deadline(args.wall_hours * 3600):
            return execute_inner(args, jobs, started)
    except TimeoutError as exc:
        write_json(Path(args.output) / "generation_summary.json", {"expected": 288, "complete": False, "timed_out": True, "wall_seconds": time.monotonic() - started, "billing_stopped": False, "error": str(exc)})
        print(str(exc))
        return 2


def execute_inner(args, jobs, started):
    if not all((args.model, args.lora, args.billing, args.wall_hours, args.preflight)):
        raise ValueError("执行缺少 --model、--lora、--billing、--wall-hours 或 --preflight")
    environment = read_json(args.preflight)
    if not environment.get("ready"):
        raise ValueError("服务器环境预检未通过")
    cost = quote(read_json(args.billing), "evaluation", args.wall_hours * 3600)
    if not cost["allowed"]:
        raise ValueError("；".join(cost["errors"]))
    base = local_model_manifest(args.model)
    lora = Path(args.lora)
    if lora.suffix != ".safetensors" or not lora.is_file():
        raise ValueError("须指定实际导出的 LoRA safetensors 文件")
    training_config_path = lora.parent.parent / "run_config.json"
    if not training_config_path.is_file():
        raise ValueError("正式实验需使用含 run_config.json 的训练目录检查点")
    training_config = read_json(training_config_path)
    if training_config.get("model_revision") != MODEL_REVISION or training_config.get("stage") != "train":
        raise ValueError("正式实验 LoRA 须来自同版本基础模型的正式训练")
    config = {"model_id": MODEL_ID, "model_revision": MODEL_REVISION, "base_manifest_sha256": digest(base), "lora_sha256": file_hash(lora), "requirements_sha256": digest(jobs), "width": 512, "height": 512, "inference_steps": 30, "guidance_scale": 7.5, "scheduler": "DDIMScheduler", "precision": "bf16", "negative_prompt": "", "server_environment": {key: environment.get(key) for key in ("packages", "gpu_name", "compute_capability", "cuda_build")}}
    config_hash = digest(config)
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    if (output / "experiment.json").exists():
        if read_json(output / "experiment.json")["config_sha256"] != config_hash:
            raise ValueError("输出目录已有其他配置，不能混用模型、硬件、提示词或采样参数")
    write_json(output / "experiment.json", {**config, "config_sha256": config_hash, "created_at": utc_now(), "expected_images": 288})
    import torch
    from diffusers import DDIMScheduler, StableDiffusionPipeline
    from diffusers.models.attention_processor import AttnProcessor2_0
    pipe = StableDiffusionPipeline.from_pretrained(args.model, torch_dtype=torch.bfloat16, local_files_only=True, **model_load_options(args.model)).to("cuda")
    token_counts = [{"job_id": job["job_id"], "tokens": len(pipe.tokenizer(job["prompt"], truncation=False)["input_ids"])} for job in jobs]
    write_json(output / "prompt-token-audit.json", {"max_length": pipe.tokenizer.model_max_length, "counts": token_counts, "passed": all(row["tokens"] <= pipe.tokenizer.model_max_length for row in token_counts)})
    if any(row["tokens"] > pipe.tokenizer.model_max_length for row in token_counts):
        raise ValueError("提示词超过基础模型 CLIP 长度；禁止静默截断正式实验提示词")
    pipe.scheduler = DDIMScheduler.from_config(pipe.scheduler.config)
    pipe.unet.set_attn_processor(AttnProcessor2_0())
    pipe.load_lora_weights(str(lora.parent), weight_name=lora.name)
    completed = 0
    def check_deadline(pipeline, step, timestep, callback_kwargs):
        if time.monotonic() - started >= args.wall_hours * 3600:
            raise TimeoutError("生成过程达到作业时限")
        return callback_kwargs
    for job in jobs:
        image_path = output / "images" / f"{job['job_id']}.png"
        record_path = output / "records" / f"{job['job_id']}.json"
        if record_path.exists():
            previous = read_json(record_path)
            if can_resume(previous, job, config_hash, image_path):
                completed += 1
                continue
            if previous.get("status") == "succeeded":
                raise ValueError(f"成功记录校验失败，禁止悄悄覆盖：{job['job_id']}")
        if time.monotonic() - started >= args.wall_hours * 3600:
            break
        record = {**job, "job_sha256": digest(job), "config_sha256": config_hash, "created_at": utc_now(), "status": "running"}
        write_json(record_path, record)
        one_started = time.monotonic()
        try:
            if job["use_lora"]:
                pipe.enable_lora()
            else:
                pipe.disable_lora()
            generator = torch.Generator(device="cpu").manual_seed(job["seed"])
            result = pipe(prompt=job["prompt"], negative_prompt="", width=512, height=512, num_inference_steps=30, guidance_scale=7.5, generator=generator, callback_on_step_end=check_deadline)
            image_path.parent.mkdir(parents=True, exist_ok=True)
            result.images[0].save(image_path)
            record.update(status="succeeded", image_sha256=file_hash(image_path), image=str(image_path.relative_to(output)).replace("\\", "/"), safety_flag=bool(result.nsfw_content_detected and result.nsfw_content_detected[0]))
            completed += 1
        except Exception as exc:
            record.update(status="failed", error=f"{type(exc).__name__}: {exc}")
        record["seconds"] = time.monotonic() - one_started
        write_json(record_path, record)
        with (output / "attempts.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    summary = {"expected": 288, "completed": completed, "complete": completed == 288, "wall_seconds": time.monotonic() - started, "billing_stopped": False, "note": "须在平台停止/释放实例并核验账单；不把部分图片视为全量实验"}
    write_json(output / "generation_summary.json", summary)
    print(summary)
    return 0 if completed == 288 else 2


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requirements", required=True, help="24 个需求组成的 JSON 列表")
    parser.add_argument("--output", required=True)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--model")
    parser.add_argument("--lora")
    parser.add_argument("--billing")
    parser.add_argument("--wall-hours", type=float)
    parser.add_argument("--preflight")
    args = parser.parse_args()
    plan = build_plan(read_json(args.requirements))
    output = Path(args.output)
    if (output / "plan.jsonl").exists():
        existing = [json.loads(line) for line in (output / "plan.jsonl").read_text(encoding="utf-8").splitlines() if line]
        if digest(existing) != digest(plan) and ((output / "experiment.json").exists() or (output / "records").exists()):
            raise ValueError("已有实际实验与需求不同，请使用新的输出目录")
    write_jsonl(output / "plan.jsonl", plan)
    print(f"计划 {len(plan)} 张；执行标志：{args.execute}")
    if args.execute:
        raise SystemExit(execute(args, plan))
