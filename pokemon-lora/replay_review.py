"""复用已发布的 AI 审查决定，核对训练内容及划分。不会发起新审查。"""
import argparse
from pathlib import Path

from common import DATA_ID, DATA_REVISION, DATA_SHA256, ROOT, digest, read_json, utc_now, write_json
from review_data import CAPTION_FIELDS, PAIR_FIELDS, finalize, initialize, jsonl, read_csv, write_csv


def fingerprint(folder):
    # 忽略平台换行、PNG 编码和本次回放的审计时间。
    return digest([(r["id"], r["split"], r["group_id"], r["pixel_sha256"], r["caption"])
                   for r in jsonl(folder / "records.jsonl")])


def replay(source, reviews, output):
    recipe = read_json(ROOT / "configs/ai-review-delta.json")
    manifest = read_json(source / "manifest.json")
    if (manifest["source"], manifest["revision"], manifest["raw_sha256"]) != (DATA_ID, DATA_REVISION, DATA_SHA256):
        raise ValueError("数据源与已发布的审核版本不一致")
    if fingerprint(source) != recipe["source_content_sha256"]:
        raise ValueError("原始图像、描述或划分与审核记录不一致")
    if output.exists():
        raise ValueError("输出目录已存在，请另选目录")
    initialize(source, reviews)
    captions = read_csv(reviews / "captions.csv", CAPTION_FIELDS)
    pairs = read_csv(reviews / "near_duplicates.csv", PAIR_FIELDS)
    if [[r["left"], r["right"]] for r in pairs] != recipe["near_duplicate_pairs"]:
        raise ValueError("近重复候选与已有审核不一致")
    identity = {"reviewer": "AI review (published decisions replay)", "reviewed_at": utc_now()}
    for row in captions:
        correction = recipe["corrections"].get(row["id"])
        excluded = row["id"] in recipe["exclude"]
        row.update(**identity, review_status="exclude" if excluded else "corrected" if correction else "approved",
                   corrected_caption=correction or "",
                   notes="回放已有 AI 审查决定。时间为回放时间。" + ("测试集蝶类模板与其他划分重复。" if excluded else ""))
    for row in pairs:
        row.update(**identity, decision="near_duplicate", notes="回放已有 AI 审查决定。时间为回放时间。")
    write_csv(reviews / "captions.csv", CAPTION_FIELDS, captions)
    write_csv(reviews / "near_duplicates.csv", PAIR_FIELDS, pairs)
    write_json(reviews / "authorization.json", {"accepted_ai_review": True,
               "user_statement": "replay_review.py --accept-ai-review", "replayed_at": identity["reviewed_at"]})
    result = finalize(source, reviews, output, review_kind="ai")
    if fingerprint(output) != recipe["reviewed_content_sha256"]:
        raise ValueError("回放结果与正式数据内容摘要不同，请勿开始训练")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("data/pokemon-v1"))
    parser.add_argument("--reviews", type=Path, default=Path("reviews/replay"))
    parser.add_argument("--output", type=Path, default=Path("data/reviewed"))
    parser.add_argument("--accept-ai-review", action="store_true", required=True,
                        help="接受复用既有 AI 审查；未进行人工审核。")
    args = parser.parse_args()
    print(replay(args.source, args.reviews, args.output))
