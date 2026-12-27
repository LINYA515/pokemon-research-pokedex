"""用合成图和明确的测试审核身份验证冻结流程，不批准任何真实图文。"""
import csv
import json
import shutil
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import digest, file_hash, read_json, verify_dataset, write_json, write_jsonl
from review_data import CAPTION_FIELDS, PAIR_FIELDS, finalize, initialize, read_csv, write_csv


@pytest.fixture
def source(tmp_path):
    source = tmp_path / "source"
    (source / "normalized").mkdir(parents=True)
    records = []
    for index, (identifier, split, group) in enumerate((("a", "train", "ab"), ("b", "train", "ab"), ("c", "validation", "c"), ("d", "test", "d"))):
        image = source / "normalized" / f"{identifier}.png"
        Image.new("RGB", (64, 64), (index * 50, 100, 200)).save(image)
        (source / split).mkdir(exist_ok=True)
        shutil.copyfile(image, source / split / image.name)
        records.append({"id": identifier, "image": f"normalized/{identifier}.png", "split": split, "group_id": group, "caption": f"synthetic test image {identifier}", "sha256": file_hash(image), "caption_review": "pending"})
    for split in ("train", "validation", "test"):
        write_jsonl(source / split / "metadata.jsonl", [{"file_name": row["id"] + ".png", "text": row["caption"]} for row in records if row["split"] == split])
    write_jsonl(source / "records.jsonl", records)
    write_jsonl(source / "near_duplicate_review.jsonl", [{"left": "b", "right": "a", "distance": 1, "review": "pending"}])
    write_jsonl(source / "excluded.jsonl", [])
    write_json(source / "manifest.json", {"source": "synthetic-unit-test", "source_count": 4, "included": 4, "excluded": 0, "counts": {"train": 2, "validation": 1, "test": 1}, "records_sha256": file_hash(source / "records.jsonl"), "split_group_sha256": digest([(row["id"], row["split"], row["group_id"]) for row in records]), "review_status": "pending"})
    return source


def filled_reviews(source, tmp_path):
    reviews = tmp_path / "reviews"
    initialize(source, reviews)
    captions = read_csv(reviews / "captions.csv", CAPTION_FIELDS)
    for row in captions:
        row.update(review_status="approved", reviewer="SYNTHETIC TEST REVIEWER", reviewed_at="2020-01-01T10:00:00+08:00")
    write_csv(reviews / "captions.csv", CAPTION_FIELDS, captions)
    pairs = read_csv(reviews / "near_duplicates.csv", PAIR_FIELDS)
    for row in pairs:
        row.update(decision="distinct", reviewer="SYNTHETIC TEST REVIEWER", reviewed_at="2020-01-01T10:00:00+08:00")
    write_csv(reviews / "near_duplicates.csv", PAIR_FIELDS, pairs)
    return reviews


def test_init_leaves_identity_blank_and_pending(source, tmp_path):
    reviews = tmp_path / "reviews"
    initialize(source, reviews)
    rows = read_csv(reviews / "captions.csv", CAPTION_FIELDS)
    assert all(row["review_status"] == "pending" and not row["reviewer"] and not row["reviewed_at"] for row in rows)
    with pytest.raises(ValueError, match="尚未完成"):
        finalize(source, reviews, tmp_path / "new")
    assert not (tmp_path / "new").exists()


@pytest.mark.parametrize("field,value", [("reviewer", ""), ("reviewed_at", ""), ("reviewed_at", "2020-01-01"), ("reviewed_at", "2999-01-01T10:00:00+08:00")])
def test_missing_or_invalid_human_identity_rejected(source, tmp_path, field, value):
    reviews = filled_reviews(source, tmp_path)
    rows = read_csv(reviews / "captions.csv", CAPTION_FIELDS)
    rows[0][field] = value
    write_csv(reviews / "captions.csv", CAPTION_FIELDS, rows)
    with pytest.raises(ValueError):
        finalize(source, reviews, tmp_path / "new")


def test_every_near_duplicate_candidate_requires_decision(source, tmp_path):
    reviews = filled_reviews(source, tmp_path)
    pairs = read_csv(reviews / "near_duplicates.csv", PAIR_FIELDS)
    pairs[0]["decision"] = "pending"
    write_csv(reviews / "near_duplicates.csv", PAIR_FIELDS, pairs)
    with pytest.raises(ValueError, match="近重复候选"):
        finalize(source, reviews, tmp_path / "new")


def test_review_cannot_change_source_fields_or_omit_ids(source, tmp_path):
    reviews = filled_reviews(source, tmp_path)
    rows = read_csv(reviews / "captions.csv", CAPTION_FIELDS)
    rows[0]["caption"] = "changed without correction field"
    write_csv(reviews / "captions.csv", CAPTION_FIELDS, rows)
    with pytest.raises(ValueError, match="原始字段"):
        finalize(source, reviews, tmp_path / "new")
    write_csv(reviews / "captions.csv", CAPTION_FIELDS, rows[1:])
    with pytest.raises(ValueError, match="完整覆盖"):
        finalize(source, reviews, tmp_path / "new")


def test_corrected_caption_requires_corrected_status(source, tmp_path):
    reviews = filled_reviews(source, tmp_path)
    rows = read_csv(reviews / "captions.csv", CAPTION_FIELDS)
    rows[0]["corrected_caption"] = "test correction"
    write_csv(reviews / "captions.csv", CAPTION_FIELDS, rows)
    with pytest.raises(ValueError, match="仅 corrected"):
        finalize(source, reviews, tmp_path / "new")


def test_finalize_preserves_original_and_freezes_corrections_and_exclusions(source, tmp_path):
    before = {name: file_hash(source / name) for name in ("manifest.json", "records.jsonl", "train/metadata.jsonl")}
    reviews = filled_reviews(source, tmp_path)
    captions = read_csv(reviews / "captions.csv", CAPTION_FIELDS)
    captions[0].update(review_status="corrected", corrected_caption="corrected synthetic description")
    captions[1].update(review_status="exclude", notes="synthetic exclusion for unit test")
    write_csv(reviews / "captions.csv", CAPTION_FIELDS, captions)
    output = tmp_path / "new"
    result = finalize(source, reviews, output)
    assert result["corrected_captions"] == 1 and result["excluded_by_review"] == 1
    assert result["counts"] == {"train": 1, "validation": 1, "test": 1}
    assert all(file_hash(source / name) == value for name, value in before.items())
    manifest = verify_dataset(output)
    assert manifest["review_status"] == "reviewed"
    records = [json.loads(line) for line in (output / "records.jsonl").read_text(encoding="utf-8").splitlines()]
    assert records[0]["caption"] == "corrected synthetic description" and records[0]["group_id"] == "ab"
    assert records[0]["split"] == "train" and records[0]["human_review"]["reviewer"] == "SYNTHETIC TEST REVIEWER"
    assert not (output / "train/b.png").exists()
    assert read_json(output / "review_audit.json")["near_duplicate_reviews"][0]["review"] == "distinct"
    with pytest.raises(ValueError, match="新冻结目录"):
        finalize(source, reviews, output)
    (output / "review_audit.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="审核证据"):
        verify_dataset(output)


def test_reviewed_flag_alone_is_not_accepted(source):
    manifest = read_json(source / "manifest.json")
    manifest["review_status"] = "reviewed"
    write_json(source / "manifest.json", manifest)
    with pytest.raises(ValueError, match="审核来源"):
        verify_dataset(source)


def test_source_context_changes_are_rejected(source, tmp_path):
    reviews = filled_reviews(source, tmp_path)
    manifest = read_json(source / "manifest.json")
    manifest["note"] = "changed after review initialization"
    write_json(source / "manifest.json", manifest)
    with pytest.raises(ValueError, match="绑定的来源"):
        finalize(source, reviews, tmp_path / "new")


def test_ai_review_is_separate_and_requires_explicit_training_acceptance(source, tmp_path):
    from train import validate_training_review
    reviews = filled_reviews(source, tmp_path)
    write_json(reviews / "authorization.json", {"accepted_ai_review": True, "user_statement": "synthetic explicit AI acceptance"})
    output = tmp_path / "ai-version"
    result = finalize(source, reviews, output, review_kind="ai")
    assert result["review_status"] == "ai_reviewed"
    manifest = verify_dataset(output)
    assert manifest["human_review_status"] == "pending"
    records = [json.loads(line) for line in (output / "records.jsonl").read_text().splitlines()]
    assert all("ai_review" in row and "human_review" not in row for row in records)
    assert read_json(output / "review_audit.json")["review_kind"] == "ai"
    with pytest.raises(ValueError, match="accept-ai-reviewed-data"):
        validate_training_review(manifest)
    validate_training_review(manifest, True)
    write_json(output / "manifest.json", {**manifest, "review_status": "reviewed"})
    with pytest.raises(ValueError, match="审核类型"):
        verify_dataset(output)
    write_json(output / "manifest.json", manifest)
    write_json(output / "review_evidence/authorization.json", {"accepted_ai_review": False})
    with pytest.raises(ValueError, match="审核证据"):
        verify_dataset(output)


def test_ai_review_rejects_missing_acceptance_and_pending_records(source, tmp_path):
    reviews = filled_reviews(source, tmp_path)
    write_json(reviews / "authorization.json", {"accepted_ai_review": False})
    with pytest.raises(ValueError, match="接受"):
        finalize(source, reviews, tmp_path / "ai-version", review_kind="ai")
    write_json(reviews / "authorization.json", {"accepted_ai_review": True, "user_statement": "test acceptance"})
    rows = read_csv(reviews / "captions.csv", CAPTION_FIELDS)
    rows[0]["review_status"] = "pending"
    write_csv(reviews / "captions.csv", CAPTION_FIELDS, rows)
    with pytest.raises(ValueError, match="尚未完成"):
        finalize(source, reviews, tmp_path / "ai-version", review_kind="ai")


def test_ai_review_flag_alone_does_not_approve_data(source):
    from train import validate_training_review
    with pytest.raises(ValueError):
        validate_training_review({"review_status": "pending"}, True)
    manifest = read_json(source / "manifest.json")
    manifest["review_status"] = "ai_reviewed"
    write_json(source / "manifest.json", manifest)
    with pytest.raises(ValueError, match="审核来源"):
        verify_dataset(source)
