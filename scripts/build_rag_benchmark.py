"""构建、校验或人工审核后封存 240 题课程评测集。"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.rag.benchmark import COMMIT, SEED, Reference, build_questions, digest, json_text, load_questions, now, validate, validated_question_reviews


def create(output: Path, raw: Path):
    if output.exists() and any(output.iterdir()):
        raise ValueError("输出目录非空；为保留手工审核和旧版本，请指定新的 --output。")
    ref = Reference(raw)
    rows = build_questions(ref)
    output.mkdir(parents=True, exist_ok=True)
    files = {}
    for split in ("dev", "test"):
        path = output / f"{split}.jsonl"
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows if r["split"] == split), encoding="utf-8")
        files[path.name] = {"sha256": digest(path), "count": sum(r["split"] == split for r in rows)}
    with (output / "human_review.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["id", "split", "category", "question", "gold", "approved", "reviewer", "reviewed_at_utc", "notes"])
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row[k] for k in ("id", "split", "category", "question")} | {"gold": json.dumps(row["gold"], ensure_ascii=False)})
    manifest = {"schema_version": 1, "created_at_utc": now(), "dataset_status": "draft_pending_human_review",
                "seed": SEED, "data_commit": COMMIT, "source_files": ref.sources, "files": files,
                "distribution": validate(rows), "gold_method": "Independent CSV reference implementation; no application engine/database answers used.",
                "limitations": ["AI-authored questions require independent human wording and gold review before formal testing.",
                                "Default forms, current frozen type table, generations 1-9; not version-specific combat.",
                                "Programmatic canonical-condition grouping prevents direct/paraphrase cross-split leakage; human review is still required for semantic leakage.",
                                "Test file hash freezes bytes, not evidence of human annotation or secret access control."]}
    (output / "manifest.json").write_text(json_text(manifest), encoding="utf-8")
    print(json_text(manifest["distribution"]))


def seal(output: Path):
    rows, manifest = load_questions(output)
    review_path = output / "human_review.csv"
    # 全表验证通过之前不修改题库文件，避免末行未审核时留下半份封存。
    reviews = validated_question_reviews(output, rows, manifest)
    lookup = {r["id"]: r for r in rows}
    for row in reviews:
        original = lookup[row["id"]]
        original.update(review_status="human_approved", reviewer=row["reviewer"], reviewed_at_utc=row["reviewed_at_utc"])
        if manifest.get("schema_version", 1) == 2:
            original["reviewed_protocol_sha256"] = manifest["protocol_sha256"]
    for split in ("dev", "test"):
        path = output / f"{split}.jsonl"
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows if r["split"] == split), encoding="utf-8")
        manifest["files"][path.name]["sha256"] = digest(path)
    manifest.update(dataset_status="human_reviewed_sealed", sealed_at_utc=now(), review_sha256=digest(review_path))
    (output / "manifest.json").write_text(json_text(manifest), encoding="utf-8")
    print("240 题已按提供的人工审核记录封存；审核人身份与审核质量仍需课程负责人确认。")


def prepare(output: Path, raw: Path):
    """Build the original and revised banks from the fixed PokéAPI snapshot."""
    from scripts.revise_rag_benchmark import create as revise
    if output.exists() and any(output.iterdir()):
        raise ValueError("输出目录非空，请使用其他目录，以免覆盖已有审核。")
    source = output / "benchmark-v1"
    create(source, raw)
    manifest = revise(source, output / "benchmark-v2", ROOT / "research/rag/questions.jsonl", raw)
    print(json_text({"revision": 2, "distribution": manifest["distribution"],
                     "verified_against": "research/rag/questions.jsonl"}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "build", "validate", "seal"))
    parser.add_argument("--output", type=Path)
    parser.add_argument("--raw", type=Path, default=ROOT / "data/raw" / COMMIT)
    args = parser.parse_args()
    if args.command == "prepare":
        prepare(args.output or ROOT / "data/benchmarks", args.raw)
        return
    if args.output is None:
        name = "benchmark-v1" if args.command == "build" else "benchmark-v2"
        args.output = ROOT / "data/benchmarks" / name
    if args.command == "build":
        create(args.output, args.raw)
    elif args.command == "seal":
        seal(args.output)
    else:
        rows, manifest = load_questions(args.output)
        print(json_text({**validate(rows), "status": manifest["dataset_status"]}))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()
