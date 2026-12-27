"""将已记录的审核转成冻结数据；AI审查与人工审核分别标注。"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from common import digest, file_hash, read_json, utc_now, verify_dataset, write_json, write_jsonl

CAPTION_FIELDS = ("id", "image", "split", "caption", "image_sha256", "review_status", "corrected_caption", "reviewer", "reviewed_at", "notes")
PAIR_FIELDS = ("left", "right", "distance", "decision", "reviewer", "reviewed_at", "notes")


def jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line]


def write_csv(path, fields, rows):
    with Path(path).open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path, fields):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not set(fields).issubset(reader.fieldnames or []):
            raise ValueError(f"审核表缺少必要列：{Path(path).name}")
        rows = list(reader)
    if any(None in row or any(row[field] is None for field in fields) for row in rows):
        raise ValueError("审核 CSV 行列数不匹配")
    return rows


def source_context(source):
    source = Path(source)
    return {"source_manifest_sha256": file_hash(source / "manifest.json"), "source_records_sha256": file_hash(source / "records.jsonl"), "source_near_duplicates_sha256": file_hash(source / "near_duplicate_review.jsonl")}


def initialize(source, reviews):
    source, reviews = Path(source).resolve(), Path(reviews).resolve()
    verify_dataset(source)
    if reviews.exists() or reviews.is_relative_to(source):
        raise ValueError("审核目录须为不存在的新目录，且不能写入原冻结数据目录")
    records = jsonl(source / "records.jsonl")
    pairs = jsonl(source / "near_duplicate_review.jsonl")
    reviews.mkdir(parents=True)
    captions = [{"id": row["id"], "image": row["image"], "split": row["split"], "caption": row["caption"], "image_sha256": row["sha256"], "review_status": "pending", "corrected_caption": "", "reviewer": "", "reviewed_at": "", "notes": ""} for row in records]
    pair_rows = [{"left": row["left"], "right": row["right"], "distance": row["distance"], "decision": "pending", "reviewer": "", "reviewed_at": "", "notes": ""} for row in pairs]
    write_csv(reviews / "captions.csv", CAPTION_FIELDS, captions)
    write_csv(reviews / "near_duplicates.csv", PAIR_FIELDS, pair_rows)
    write_json(reviews / "source_context.json", source_context(source))
    return {"caption_rows": len(captions), "pair_rows": len(pair_rows), "review_status": "pending", "reviews": str(reviews)}


def reviewer_fields(row):
    reviewer = row["reviewer"].strip()
    if not reviewer or reviewer.casefold() in {"pending", "todo", "待填写", "待审核"}:
        raise ValueError("每条审核须填写实际审核人")
    timestamp = row["reviewed_at"].strip()
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("审核时间须为带时区的 ISO 8601 时间") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("审核时间必须包含时区，例如 +08:00")
    if parsed.astimezone(timezone.utc) > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise ValueError("审核时间不能填写为未来时间")
    return {"reviewer": reviewer, "reviewed_at": timestamp}


def validate_reviews(source, reviews, review_kind="human"):
    source, reviews = Path(source), Path(reviews)
    if review_kind not in {"human", "ai"}:
        raise ValueError("review_kind须为human或ai")
    if review_kind == "ai":
        authorization = read_json(reviews / "authorization.json")
        if authorization.get("accepted_ai_review") is not True or not authorization.get("user_statement"):
            raise ValueError("AI审查须保留用户接受该实验口径的记录")
    manifest = verify_dataset(source)
    context = read_json(reviews / "source_context.json")
    if context != source_context(source):
        raise ValueError("审核表绑定的来源清单已变化，请从正确来源重新初始化审核")
    original = jsonl(source / "records.jsonl")
    by_id = {row["id"]: row for row in original}
    if len(by_id) != len(original):
        raise ValueError("来源记录 ID 重复")
    captions = read_csv(reviews / "captions.csv", CAPTION_FIELDS)
    if len(captions) != len(original) or len({row["id"] for row in captions}) != len(captions) or {row["id"] for row in captions} != set(by_id):
        raise ValueError("逐图审核须完整覆盖来源 ID，不能遗漏、重复或加入其他图片")
    kept, excluded, audit_captions = [], [], []
    decisions = {}
    for row in captions:
        old = by_id[row["id"]]
        if any(row[key] != old[key] for key in ("id", "image", "split", "caption")) or row["image_sha256"] != old["sha256"]:
            raise ValueError(f"审核表原始字段与来源不符：{row['id']}；修订请填写 corrected_caption")
        status = row["review_status"].strip()
        if status not in {"approved", "corrected", "exclude"}:
            raise ValueError(f"尚未完成实际逐图审核：{row['id']}")
        identity = reviewer_fields(row)
        corrected = " ".join(row["corrected_caption"].split())
        notes = row["notes"].strip()
        if status == "corrected" and (not corrected or corrected == old["caption"]):
            raise ValueError("corrected 状态须有非空且实际改变的修订描述")
        if status != "corrected" and corrected:
            raise ValueError("仅 corrected 状态允许填写 corrected_caption")
        if status == "exclude" and not notes:
            raise ValueError("排除图片必须填写实际原因")
        audit = {"id": row["id"], "decision": status, **identity, "original_caption": old["caption"], "corrected_caption": corrected, "notes": notes}
        audit_captions.append(audit)
        decisions[row["id"]] = status
        if status == "exclude":
            excluded.append({"id": row["id"], "reason": f"{review_kind}_review_exclusion", "detail": notes, **identity})
        else:
            kept.append({**old, "caption": corrected if status == "corrected" else old["caption"], "caption_review": status, f"{review_kind}_review": identity})
    expected_pairs = jsonl(source / "near_duplicate_review.jsonl")
    pair_by_key = {(row["left"], row["right"]): row for row in expected_pairs}
    pairs = read_csv(reviews / "near_duplicates.csv", PAIR_FIELDS)
    keys = [(row["left"], row["right"]) for row in pairs]
    if len(keys) != len(expected_pairs) or len(set(keys)) != len(keys) or set(keys) != set(pair_by_key):
        raise ValueError("近重复审核须完整覆盖来源候选对，不能遗漏或重复")
    audit_pairs = []
    for row in pairs:
        source_pair = pair_by_key[(row["left"], row["right"])]
        if row["distance"] != str(source_pair["distance"]):
            raise ValueError("近重复距离与来源不符")
        if row["decision"].strip() not in {"near_duplicate", "distinct"}:
            raise ValueError("每对近重复候选须实际判断为 near_duplicate 或 distinct，未确定时不能封存")
        audit_pairs.append({"left": row["left"], "right": row["right"], "distance": source_pair["distance"], "review": row["decision"].strip(), **reviewer_fields(row), "notes": row["notes"].strip()})
    kept.sort(key=lambda row: row["id"])
    counts = Counter(row["split"] for row in kept)
    if any(not counts[split] for split in ("train", "validation", "test")):
        raise ValueError("审核排除后训练、验证、测试划分都必须保留至少一条记录")
    return manifest, kept, excluded, audit_captions, audit_pairs


def finalize(source, reviews, output, review_kind="human"):
    source, reviews, output = Path(source).resolve(), Path(reviews).resolve(), Path(output).resolve()
    if output.exists() or output.is_relative_to(source) or output.is_relative_to(reviews):
        raise ValueError("新冻结目录必须不存在，且不能覆盖或嵌入来源/审核目录")
    manifest, rows, excluded, captions_audit, pairs_audit = validate_reviews(source, reviews, review_kind)
    # 先完成全部输入校验，再创建新目录；manifest 最后写入。
    output.mkdir(parents=True)
    for split in ("train", "validation", "test"):
        (output / split).mkdir()
    for row in rows:
        target = output / row["image"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / row["image"], target)
        shutil.copyfile(target, output / row["split"] / f"{row['id']}.png")
    for split in ("train", "validation", "test"):
        write_jsonl(output / split / "metadata.jsonl", [{"file_name": f"{row['id']}.png", "text": row["caption"]} for row in rows if row["split"] == split])
    write_jsonl(output / "records.jsonl", rows)
    prior_excluded = jsonl(source / "excluded.jsonl") if (source / "excluded.jsonl").exists() else []
    write_jsonl(output / "excluded.jsonl", prior_excluded + excluded)
    # 即使人工认为某候选不同，也保留原保守分组和 split，避免审核引入跨划分泄漏。
    included_ids = {row["id"] for row in rows}
    write_jsonl(output / "near_duplicate_review.jsonl", [pair for pair in pairs_audit if pair["left"] in included_ids and pair["right"] in included_ids])
    evidence = output / "review_evidence"
    evidence.mkdir()
    for name in ("captions.csv", "near_duplicates.csv", "source_context.json"):
        shutil.copyfile(reviews / name, evidence / name)
    if review_kind == "ai":
        shutil.copyfile(reviews / "authorization.json", evidence / "authorization.json")
        for name in ("ai-review-summary.json", "visual-near-duplicate-evidence.json"):
            if (reviews / name).is_file():
                shutil.copyfile(reviews / name, evidence / name)
    shutil.copyfile(source / "manifest.json", evidence / "source_manifest.json")
    shutil.copyfile(source / "records.jsonl", evidence / "source_records.jsonl")
    shutil.copyfile(source / "near_duplicate_review.jsonl", evidence / "source_near_duplicates.jsonl")
    audit = {"created_at": utc_now(), "source_context": source_context(source), "caption_reviews": captions_audit, "near_duplicate_reviews": pairs_audit, "retained": len(rows), "excluded_by_review": len(excluded), "corrected_captions": sum(row["decision"] == "corrected" for row in captions_audit), "grouping_policy": "preserve_source_group_and_split", "statement": "审核人及审核时间来自人工填写的输入表；程序仅验证字段和来源一致性，不替代人工判断"}
    audit["review_kind"] = review_kind
    if review_kind == "ai":
        audit["statement"] = "AI逐项审查，用户已接受该口径；不是人工审核，人工质量评分仍待补充。"
    write_json(output / "review_audit.json", audit)
    evidence_hashes = {str(path.relative_to(output)).replace("\\", "/"): file_hash(path) for path in sorted(evidence.iterdir())}
    evidence_hashes["review_audit.json"] = file_hash(output / "review_audit.json")
    updated = {**manifest, "included": len(rows), "excluded": len(prior_excluded) + len(excluded), "counts": dict(Counter(row["split"] for row in rows)), "records_sha256": file_hash(output / "records.jsonl"), "split_group_sha256": digest([(row["id"], row["split"], row["group_id"]) for row in rows]), "review_status": "reviewed", "parent_manifest_sha256": file_hash(source / "manifest.json"), "review_evidence_sha256": evidence_hashes, "reviewed_version_created_at": utc_now()}
    if review_kind == "ai":
        updated.update(review_status="ai_reviewed", review_kind="ai", human_review_status="pending")
    write_json(output / "manifest.json", updated)
    verify_dataset(output)
    return {"output": str(output), "counts": updated["counts"], "review_status": updated["review_status"], "corrected_captions": audit["corrected_captions"], "excluded_by_review": len(excluded), "source_preserved": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True)
    parser.add_argument("--reviews", required=True)
    parser.add_argument("--init", action="store_true", help="创建空白审核副本，不填写审核人和时间")
    parser.add_argument("--output", help="所有真实审核完成后输出的新冻结目录")
    parser.add_argument("--review-kind", choices=("human", "ai"), default="human", help="AI审查单独封存，不冒充人工审核")
    args = parser.parse_args()
    if args.init:
        if args.output:
            parser.error("--init 与 --output 不能同时使用")
        print(initialize(args.source, args.reviews))
    elif args.output:
        print(finalize(args.source, args.reviews, args.output, args.review_kind))
    else:
        parser.error("请选择 --init 或 --output")
