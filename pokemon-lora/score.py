"""CLIP 原始需求相似度、训练近邻与匿名评分材料；不编造人工评分。"""
from __future__ import annotations

import argparse
import csv
import json
import random
import shutil
from collections import defaultdict
from pathlib import Path

from common import CLIP_ID, CLIP_REVISION, SEEDS, digest, file_hash, local_model_manifest, read_json, verify_dataset, write_json, write_jsonl


def verified_records(experiment):
    experiment = Path(experiment)
    config = read_json(experiment / "experiment.json")
    plan = [json.loads(line) for line in (experiment / "plan.jsonl").read_text(encoding="utf-8").splitlines() if line]
    plan_by_id = {job["job_id"]: job for job in plan}
    requirement_ids = {job["requirement_id"] for job in plan}
    expected = {(requirement, group, seed) for requirement in requirement_ids for group in ("G0", "G1", "G2", "G3") for seed in SEEDS}
    if len(requirement_ids) != 24 or len(plan) != 288 or len(plan_by_id) != 288 or {(job["requirement_id"], job["group"], job["seed"]) for job in plan} != expected or config["requirements_sha256"] != digest(plan):
        raise ValueError("实验计划未覆盖冻结的 24 × 4 × 3 组合或哈希变化")
    records = []
    seen = set()
    for file in sorted((experiment / "records").glob("*.json")):
        row = read_json(file)
        identifier = row.get("job_id")
        if identifier not in plan_by_id or identifier in seen or file.stem != identifier:
            raise ValueError("记录编号未在计划中、重复或文件名不一致")
        seen.add(identifier)
        job = plan_by_id[identifier]
        if row.get("job_sha256") != digest(job) or any(row.get(key) != value for key, value in job.items()):
            raise ValueError("实验记录与冻结计划的组别、种子或提示词不同")
        if row.get("status") != "succeeded":
            continue
        image = (experiment / row["image"]).resolve()
        if not image.is_relative_to(experiment.resolve()) or row["config_sha256"] != config["config_sha256"] or file_hash(image) != row["image_sha256"]:
            raise ValueError("图像或配置校验失败")
        records.append(row)
    return records


def make_blind(experiment, records):
    experiment = Path(experiment)
    folder = experiment / "blind_review"
    if (folder / "ratings.csv").exists():
        raise ValueError("已存在人工评分表，不覆盖；请另存当前表再重新建立")
    folder.mkdir(parents=True, exist_ok=True)
    shuffled = list(records)
    random.Random(20261030).shuffle(shuffled)
    mapping, ratings = [], []
    for number, record in enumerate(shuffled, 1):
        anonymous = f"review-{number:04d}"
        shutil.copyfile(experiment / record["image"], folder / f"{anonymous}.png")
        mapping.append({"review_id": anonymous, "job_id": record["job_id"], "requirement_id": record["requirement_id"], "group": record["group"], "seed": record["seed"]})
        ratings.append({"review_id": anonymous, "original_requirement": record["raw_prompt"], "output_status": "filtered" if record.get("safety_flag") else "available", "theme_1_to_5": "", "shape_1_to_5": "", "integrity_1_to_5": "", "comment": "安全过滤输出不填写图像质量分数" if record.get("safety_flag") else ""})
    with (folder / "ratings.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(ratings[0]) if ratings else ["review_id"])
        writer.writeheader()
        writer.writerows(ratings)
    write_json(experiment / "blind_mapping.private.json", mapping)
    write_json(folder / "instructions.json", {"rubric": {"1": "明显不满足", "2": "大部分不满足", "3": "部分满足", "4": "基本满足", "5": "清晰满足"}, "reviewer_count": 1, "status": "pending", "warning": "评分时不查看实验分组映射；单人盲评不等同于多评审一致性。"})


def score_clip(experiment, records, dataset, device, clip_model):
    verify_dataset(dataset)
    import torch
    from PIL import Image
    from transformers import CLIPModel, CLIPProcessor
    local_model_manifest(clip_model, CLIP_ID, CLIP_REVISION)
    model = CLIPModel.from_pretrained(clip_model, local_files_only=True).to(device).eval()
    processor = CLIPProcessor.from_pretrained(clip_model, local_files_only=True)
    training = [json.loads(line) for line in (Path(dataset) / "records.jsonl").read_text(encoding="utf-8").splitlines() if line]
    training = [row for row in training if row["split"] == "train"]
    if not training:
        raise ValueError("训练划分为空，无法检查近邻")
    def images_features(paths):
        outputs = []
        for offset in range(0, len(paths), 16):
            images = []
            for path in paths[offset:offset + 16]:
                with Image.open(path) as image:
                    images.append(image.convert("RGB"))
            inputs = processor(images=images, return_tensors="pt").to(device)
            with torch.no_grad():
                features = model.get_image_features(**inputs)
                outputs.append(torch.nn.functional.normalize(features, dim=-1).cpu())
        return torch.cat(outputs)
    train_features = images_features([Path(dataset) / row["image"] for row in training])
    generated_features = images_features([Path(experiment) / row["image"] for row in records])
    metrics = []
    for record, image_feature in zip(records, generated_features):
        if record.get("safety_flag"):
            metrics.append({"job_id": record["job_id"], "requirement_id": record["requirement_id"], "group": record["group"], "seed": record["seed"], "safety_flag": True, "clip_raw_cosine": None, "nearest_training_id": None, "nearest_training_cosine": None, "nearest_training_image": None, "nearest_review": "not_applicable_filtered"})
            continue
        tokens = processor(text=[record["raw_prompt"]], return_tensors="pt", padding=True, truncation=False)
        if tokens["input_ids"].shape[-1] > model.config.text_config.max_position_embeddings:
            raise ValueError("原始需求超过 CLIP 文本长度，须在冻结实验前缩短，不静默截断")
        with torch.no_grad():
            text_feature = model.get_text_features(**tokens.to(device))
            text_feature = torch.nn.functional.normalize(text_feature, dim=-1).cpu()[0]
        similarities = train_features @ image_feature
        best = int(similarities.argmax())
        metrics.append({"job_id": record["job_id"], "requirement_id": record["requirement_id"], "group": record["group"], "seed": record["seed"], "safety_flag": False, "clip_raw_cosine": float(text_feature @ image_feature), "nearest_training_id": training[best]["id"], "nearest_training_cosine": float(similarities[best]), "nearest_training_image": training[best]["image"], "nearest_review": "pending"})
    write_jsonl(Path(experiment) / "clip_metrics.jsonl", metrics)
    write_json(Path(experiment) / "clip_provenance.json", {"model": CLIP_ID, "revision": CLIP_REVISION, "training_records_sha256": file_hash(Path(dataset) / "records.jsonl"), "text_source": "original raw_prompt for all four groups", "metric": "normalized embedding cosine, not CLIPScore rescaling or official type accuracy", "nearest_neighbor_limit": "视觉相似性筛查不能证明原创或不存在复制"})
    return metrics


def aggregate(metrics, requirement_ids=None):
    expected_requirements = set(requirement_ids) if requirement_ids is not None else {row["requirement_id"] for row in metrics}
    cells = defaultdict(list)
    filtered = defaultdict(int)
    seen = set()
    for row in metrics:
        key = (row["requirement_id"], row["group"], row["seed"])
        if row["requirement_id"] not in expected_requirements or row["group"] not in ("G0", "G1", "G2", "G3") or row["seed"] not in SEEDS or key in seen:
            raise ValueError("指标包含计划外需求、组别、种子或重复记录")
        seen.add(key)
        if row.get("safety_flag") or row.get("clip_raw_cosine") is None:
            filtered[row["group"]] += 1
            continue
        cells[(row["requirement_id"], row["group"])].append(row)
    means = []
    for (requirement, group), rows in sorted(cells.items()):
        if len(rows) != 3 or {row["seed"] for row in rows} != set(SEEDS):
            continue
        means.append({"requirement_id": requirement, "group": group, "seed_count": 3, "clip_mean": sum(row["clip_raw_cosine"] for row in rows) / 3})
    groups = defaultdict(list)
    for row in means:
        groups[row["group"]].append(row["clip_mean"])
    expected_cells = {(requirement, group) for requirement in expected_requirements for group in ("G0", "G1", "G2", "G3")}
    complete = len(expected_requirements) == 24 and {(row["requirement_id"], row["group"]) for row in means} == expected_cells
    complete_ids = {requirement for requirement in expected_requirements if all((requirement, group) in {(row["requirement_id"], row["group"]) for row in means} for group in ("G0", "G1", "G2", "G3"))}
    common_groups = {group: [row["clip_mean"] for row in means if row["group"] == group and row["requirement_id"] in complete_ids] for group in ("G0", "G1", "G2", "G3")}
    return {"analysis_unit": "requirement", "expected_requirements": 24, "per_requirement": means, "groups": {group: {"complete_requirements": len(values), "mean": sum(values) / len(values)} for group, values in sorted(groups.items())}, "complete": complete, "human_scores": "not_computed", "filtered_or_unscorable_by_group": dict(filtered), "common_complete_requirement_ids": sorted(complete_ids), "common_groups": {group: {"requirements": len(values), "mean": sum(values) / len(values) if values else None} for group, values in common_groups.items()}, "coverage_note": "安全过滤黑图不计算CLIP或训练近邻；组间比较使用四组全部种子均有效的需求交集，不能忽略过滤率或将条件均值泛化为全部需求。"}


def aggregate_ratings(experiment):
    """仅汇总已填的真实分数；缺失和未完成需求显式报告。"""
    experiment = Path(experiment)
    mapping = {row["review_id"]: row for row in read_json(experiment / "blind_mapping.private.json")}
    dimensions = ("theme_1_to_5", "shape_1_to_5", "integrity_1_to_5")
    seen, missing, cells = set(), [], defaultdict(list)
    with (experiment / "blind_review" / "ratings.csv").open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            identifier = row["review_id"]
            if identifier not in mapping or identifier in seen:
                raise ValueError("评分编号不存在或重复")
            seen.add(identifier)
            if any(not row.get(key, "").strip() for key in dimensions):
                missing.append(identifier)
                continue
            scores = {key: int(row[key]) for key in dimensions}
            if any(not 1 <= value <= 5 for value in scores.values()):
                raise ValueError("人工评分必须在 1–5 之间")
            target = mapping[identifier]
            cells[(target["requirement_id"], target["group"])].append(scores)
    missing.extend(sorted(set(mapping) - seen))
    means = [{"requirement_id": requirement, "group": group, **{key: sum(row[key] for row in rows) / 3 for key in dimensions}} for (requirement, group), rows in sorted(cells.items()) if len(rows) == 3]
    requirements = {row["requirement_id"] for row in mapping.values()}
    expected_cells = {(requirement, group) for requirement in requirements for group in ("G0", "G1", "G2", "G3")}
    complete = len(requirements) == 24 and {(row["requirement_id"], row["group"]) for row in means} == expected_cells and not missing
    return {"analysis_unit": "requirement", "reviewer_count": 1, "missing_rating_ids": missing, "complete_requirement_groups": len(means), "complete": complete, "per_requirement": means, "limitation": "单人盲评，不估计多评审一致性；不把未填写评分记为零"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiment", required=True)
    parser.add_argument("--data")
    parser.add_argument("--device", default="cpu", choices=("cpu", "cuda"))
    parser.add_argument("--blind", action="store_true")
    parser.add_argument("--clip", action="store_true")
    parser.add_argument("--clip-model", default="models/clip")
    parser.add_argument("--aggregate-ratings", action="store_true")
    args = parser.parse_args()
    records = verified_records(args.experiment)
    if not records:
        raise ValueError("尚无真实完成图片，不能评分")
    if args.blind:
        make_blind(args.experiment, records)
    if args.clip:
        if not args.data:
            raise ValueError("CLIP/近邻评分需要 --data")
        metrics = score_clip(args.experiment, records, args.data, args.device, args.clip_model)
        plan = [json.loads(line) for line in (Path(args.experiment) / "plan.jsonl").read_text(encoding="utf-8").splitlines() if line]
        write_json(Path(args.experiment) / "clip_summary.json", aggregate(metrics, {job["requirement_id"] for job in plan}))
    if args.aggregate_ratings:
        write_json(Path(args.experiment) / "human_summary.json", aggregate_ratings(args.experiment))
