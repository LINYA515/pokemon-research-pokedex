"""仅使用临时副本验证审核封存，绝不签署真实题库。"""
import copy
import csv
import hashlib
import json
from pathlib import Path

import pytest

from research.rag.benchmark import digest, load_questions
from scripts.build_rag_benchmark import seal


ROOT = Path(__file__).resolve().parents[1]


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def write_rows(directory, rows, manifest):
    for split in ("dev", "test"):
        path = directory / f"{split}.jsonl"
        part = [row for row in rows if row["split"] == split]
        path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in part), encoding="utf-8")
        manifest["files"][path.name] = {"sha256": digest(path), "count": len(part)}
    write_json(directory / "manifest.json", manifest)


def write_review(directory, reviews):
    with (directory / "human_review.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(reviews[0]))
        writer.writeheader()
        writer.writerows(reviews)


@pytest.fixture
def candidate(tmp_path, rag_banks):
    rows, old_manifest = load_questions(rag_banks / "benchmark-v1")
    manifest = copy.deepcopy(old_manifest)
    protocol = {"task_context": "测试夹具：仅默认形态及基础属性；所有模式同一说明。"}
    write_json(tmp_path / "protocol.json", protocol)
    manifest.update(schema_version=2, review_schema_version=2, protocol_file="protocol.json", protocol_sha256=digest(tmp_path / "protocol.json"))
    reviews = []
    for row in rows:
        row.update(question_uid="benchmark-v2:" + row["id"], answer_gold=copy.deepcopy(row["gold"]), answer_rubric={"required": "测试夹具要求"})
        reviews.append({**{key: row[key] for key in ("id", "split", "category", "question")},
                        **{key: json.dumps(row[key], ensure_ascii=False) for key in ("gold", "answer_gold", "answer_rubric")},
                        "task_context": protocol["task_context"], "approved": "", "reviewer": "", "reviewed_at_utc": "", "notes": ""})
    write_rows(tmp_path, rows, manifest)
    write_review(tmp_path, reviews)
    return tmp_path, rows, manifest, reviews


def sign_fixture(reviews):
    for review in reviews:
        review.update(approved="yes", reviewer="unit test fixture only", reviewed_at_utc="2026-11-19T00:00:00Z")


def hashes(directory):
    return {path.name: digest(path) for path in directory.iterdir() if path.is_file()}


def test_v2_draft_loads_without_claiming_human_review(candidate):
    directory, _, _, _ = candidate
    rows, manifest = load_questions(directory)
    assert len(rows) == 240
    assert manifest["dataset_status"] == "draft_pending_human_review"
    assert all(row["review_status"] == "pending_human_review" for row in rows)


def test_last_pending_review_does_not_partially_seal(candidate):
    directory, _, _, reviews = candidate
    sign_fixture(reviews)
    reviews[-1]["approved"] = ""
    write_review(directory, reviews)
    before = hashes(directory)
    with pytest.raises(ValueError, match="尚未完成"):
        seal(directory)
    assert hashes(directory) == before


def test_complete_fixture_seals_and_loads(candidate):
    directory, _, _, reviews = candidate
    sign_fixture(reviews)
    write_review(directory, reviews)
    seal(directory)
    rows, manifest = load_questions(directory)
    assert manifest["dataset_status"] == "human_reviewed_sealed"
    assert manifest["review_sha256"] == digest(directory / "human_review.csv")
    assert all(row["review_status"] == "human_approved" and row["reviewer"] == "unit test fixture only" for row in rows)


@pytest.mark.parametrize("field,value", [
    ("split", "test"), ("category", "rule"), ("question", "篡改题面"),
    ("gold", "{}"), ("answer_gold", "{}"), ("answer_rubric", "{}"),
    ("task_context", "改变适用规则"), ("answer_gold", "not json"),
])
def test_review_binds_all_v2_fields_without_writing(candidate, field, value):
    directory, _, _, reviews = candidate
    sign_fixture(reviews)
    reviews[0][field] = value
    write_review(directory, reviews)
    before = hashes(directory)
    with pytest.raises(ValueError, match="不一致|JSON"):
        seal(directory)
    assert hashes(directory) == before


@pytest.mark.parametrize("field,value", [
    ("reviewer", " "), ("reviewed_at_utc", ""),
    ("reviewed_at_utc", "2026-11-19"), ("reviewed_at_utc", "2026-11-19T08:00:00+08:00"),
    ("reviewed_at_utc", "yesterday"), ("approved", "no"),
])
def test_signature_and_utc_date_required(candidate, field, value):
    directory, _, _, reviews = candidate
    sign_fixture(reviews)
    reviews[0][field] = value
    write_review(directory, reviews)
    with pytest.raises(ValueError, match="尚未完成|UTC"):
        seal(directory)


def test_duplicate_review_id_rejected(candidate):
    directory, _, _, reviews = candidate
    sign_fixture(reviews)
    reviews[-1] = copy.deepcopy(reviews[0])
    write_review(directory, reviews)
    with pytest.raises(ValueError, match="缺失、重复或多余"):
        seal(directory)


def test_manual_status_and_review_hash_do_not_bypass_pending_reviews(candidate):
    directory, _, manifest, _ = candidate
    manifest.update(dataset_status="human_reviewed_sealed", review_sha256=digest(directory / "human_review.csv"))
    write_json(directory / "manifest.json", manifest)
    with pytest.raises(ValueError, match="尚未完成"):
        load_questions(directory)


def test_changed_signer_with_updated_review_hash_rejected(candidate):
    directory, _, _, reviews = candidate
    sign_fixture(reviews)
    write_review(directory, reviews)
    seal(directory)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    reviews[0]["reviewer"] = "different fixture identity"
    write_review(directory, reviews)
    manifest["review_sha256"] = digest(directory / "human_review.csv")
    write_json(directory / "manifest.json", manifest)
    with pytest.raises(ValueError, match="封存签署信息"):
        load_questions(directory)


def test_protocol_changed_with_new_hash_still_requires_matching_reviews(candidate):
    directory, _, _, reviews = candidate
    sign_fixture(reviews)
    write_review(directory, reviews)
    seal(directory)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    write_json(directory / "protocol.json", {"task_context": "另一个规则边界"})
    manifest["protocol_sha256"] = digest(directory / "protocol.json")
    write_json(directory / "manifest.json", manifest)
    with pytest.raises(ValueError, match="task_context"):
        load_questions(directory)


def test_protocol_hash_and_filename_required(candidate):
    directory, _, manifest, _ = candidate
    write_json(directory / "protocol.json", {"task_context": "changed"})
    with pytest.raises(ValueError, match="协议哈希"):
        load_questions(directory)
    manifest["protocol_file"] = "../other.json"
    write_json(directory / "manifest.json", manifest)
    with pytest.raises(ValueError, match="协议文件声明"):
        load_questions(directory)


def test_protocol_budget_change_invalidates_existing_seal(candidate):
    directory, _, _, reviews = candidate
    sign_fixture(reviews)
    write_review(directory, reviews)
    seal(directory)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    protocol = json.loads((directory / "protocol.json").read_text(encoding="utf-8"))
    protocol["max_tokens"] = 999
    write_json(directory / "protocol.json", protocol)
    manifest["protocol_sha256"] = digest(directory / "protocol.json")
    write_json(directory / "manifest.json", manifest)
    with pytest.raises(ValueError, match="已审核协议版本"):
        load_questions(directory)


@pytest.mark.parametrize("field,value", [("question_uid", ""), ("answer_gold", {}), ("answer_rubric", [])])
def test_v2_answer_contract_required(candidate, field, value):
    directory, rows, manifest, _ = candidate
    rows[0][field] = value
    write_rows(directory, rows, manifest)
    with pytest.raises(ValueError, match="question_uid|评分口径"):
        load_questions(directory)


def test_v1_remains_loadable(rag_banks):
    rows, manifest = load_questions(rag_banks / "benchmark-v1")
    assert len(rows) == 240 and manifest["schema_version"] == 1


@pytest.mark.parametrize("field", ["execution_gold_readable", "answer_gold_readable", "sources"])
def test_changed_readable_column_rejected_even_when_gold_json_is_unchanged(candidate, field):
    directory, _, manifest, reviews = candidate
    sign_fixture(reviews)
    for review in reviews:
        review.update(execution_gold_readable="原执行答案", answer_gold_readable="原最终答案", sources='[{"file":"source.csv"}]')
    manifest["review_display_sha256"] = {
        review["id"]: hashlib.sha256(json.dumps({key: review[key] for key in ("execution_gold_readable", "answer_gold_readable", "sources")}, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
        for review in reviews
    }
    write_json(directory / "manifest.json", manifest)
    reviews[0][field] = "误改的可读内容"
    write_review(directory, reviews)
    before = hashes(directory)
    with pytest.raises(ValueError, match="审核可读答案或来源列"):
        seal(directory)
    assert hashes(directory) == before


def test_readable_hash_ids_must_cover_every_question(candidate):
    directory, _, manifest, reviews = candidate
    sign_fixture(reviews)
    write_review(directory, reviews)
    manifest["review_display_sha256"] = {reviews[0]["id"]: "unused"}
    write_json(directory / "manifest.json", manifest)
    with pytest.raises(ValueError, match="审核可读列哈希的题号"):
        seal(directory)
