import ast
import copy
import json
from pathlib import Path

import pytest

from research.rag.benchmark import COMMIT, Reference, apply_human_review, build_questions, load_questions, score_answer, set_metrics, validate


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def reference():
    return Reference(ROOT / "data/raw" / COMMIT)


@pytest.fixture(scope="module")
def questions(reference):
    return build_questions(reference)


def test_distribution_and_reproducibility(reference, questions):
    result = validate(questions)
    assert result["categories"] == {"fact": 80, "relation": 80, "rule": 80}
    assert result["splits"] == {"dev": 60, "test": 180}
    assert result["enumeration"] == {"dev": 10, "test": 30}
    assert build_questions(reference) == questions
    assert all(q["review_status"] == "pending_human_review" for q in questions)


def test_semantic_group_leak_rejected(questions):
    rows = copy.deepcopy(questions)
    source = next(r for r in rows if r["split"] == "dev")
    target = next(r for r in rows if r["split"] == "test")
    target["group_id"] = source["group_id"]
    with pytest.raises(ValueError, match="泄漏"):
        validate(rows)


def test_source_gold_independent_from_application(reference):
    tree = ast.parse((ROOT / "research/rag/benchmark.py").read_text(encoding="utf-8"))
    imports = [node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    assert not any(name and (name.startswith("backend") or name.startswith("scripts.build_data")) for name in imports)
    assert reference.species[25]["total"] == 320
    assert reference.defense([11, 5])["12"] == 4
    assert reference.defense([11, 5])["13"] == 0
    ids, count = reference.select({"generation": 1, "all": [10]})
    assert ids == [4, 5, 6, 37, 38, 58, 59, 77, 78, 126, 136, 146]
    assert count == 12


def test_gold_source_hash_mismatch_rejected(tmp_path):
    (tmp_path / "pokemon.csv").write_text("tampered", encoding="utf-8")
    (tmp_path / "download_manifest.json").write_text(json.dumps({"pokemon.csv": {"sha256": "wrong"}}))
    with pytest.raises(ValueError, match="校验失败"):
        Reference(tmp_path)


def test_set_scoring_does_not_accept_count_only():
    result = set_metrics([1, 2], [1, 3])
    assert result["precision"] == .5 and result["recall"] == .5
    assert not result["exact_match"]
    assert result["missing"] == [2] and result["extra"] == [3]
    assert set_metrics([], [1])["f1"] == 0
    assert set_metrics([], [])["exact_match"]


def test_r0_retrieved_entities_not_scored_as_answer(reference):
    row = {"gold": {"kind": "entities", "ids": [25], "matched_count": 1}}
    response = {"intent": "text", "engine": "evidence", "answer": "检索到皮卡丘", "pokemon": [{"id": 25}]}
    result = score_answer(row, response, reference)
    assert result["correct"] is None
    assert result["failure_class"] == "generation_not_enabled"
    response["engine"] = "llm"
    result = score_answer(row, response, reference)
    assert result["needs_manual_review"]
    assert result["correct"] is None


def test_duplicate_and_wrong_order_rejected(reference):
    row = {"gold": {"kind": "entities", "ids": [25, 6], "matched_count": 2, "ordered": True}}
    response = {"intent": "enumeration", "answer": "结果", "pokemon": [{"id": 6}, {"id": 25}], "total": 2}
    assert not score_answer(row, response, reference)["correct"]
    response["pokemon"] = [{"id": 25}, {"id": 6}, {"id": 25}]
    assert score_answer(row, response, reference)["duplicate_count"] == 1


def test_number_parser_rejects_conflicts_and_substrings(reference):
    row = {"gold": {"kind": "numbers", "values": {"attack": 55}}}
    assert score_answer(row, {"intent": "fact", "answer": "攻击 55；特攻 50"}, reference)["correct"]
    assert score_answer(row, {"intent": "fact", "answer": "攻击 550"}, reference)["correct"] is False
    assert score_answer(row, {"intent": "fact", "answer": "攻击 55；攻击 60"}, reference)["needs_manual_review"]
    assert score_answer(row, {"intent": "fact", "answer": "特攻 55"}, reference)["correct"] is None


def test_hidden_ability_label_is_scored(reference):
    row = {"gold": {"kind": "abilities", "values": {"9": False, "31": True}}}
    assert score_answer(row, {"intent": "fact", "answer": "特性：静电、避雷针（隐藏）"}, reference)["correct"]
    assert not score_answer(row, {"intent": "fact", "answer": "特性：静电、避雷针"}, reference)["correct"]


def test_frozen_benchmark_hashes(rag_banks):
    rows, manifest = load_questions(rag_banks / "benchmark-v1")
    assert len(rows) == 240
    assert manifest["dataset_status"] == "draft_pending_human_review"


def test_clarification_counts_as_enumeration_failure(reference):
    row = {"gold": {"kind": "entities", "ids": [25], "matched_count": 1}}
    result = score_answer(row, {"intent": "clarification", "answer": "无法处理"}, reference)
    assert result["f1"] == 0
    assert result["exact_match"] is False


def test_human_citation_counts_and_entity_annotations():
    gold = {"kind": "entities", "ids": [25], "matched_count": 1}
    records = [{"id": "L001", "mode": "R0", "question": "问题", "gold": gold, "response": {"answer": "答案"}, "score": {"correct": None, "failure_class": "unstructured_answer_requires_review"}}]
    review = {"id": "L001", "mode": "R0", "question": "问题", "answer": "答案", "gold": json.dumps(gold), "manual_correct": "true", "reviewer": "test fixture only",
              "predicted_entity_ids": "[25]", "predicted_matched_count": "1", "supported_claims": "1", "total_checkable_claims": "2"}
    result, counts = apply_human_review(records, [review])
    assert result[0]["score"]["correct"]
    assert result[0]["score"]["f1"] == 1
    assert records[0]["score"]["correct"] is None
    assert counts["R0"]["citation_support_rate"] == .5
    with pytest.raises(ValueError, match="不一致"):
        apply_human_review(records, [review | {"predicted_entity_ids": "[26]"}])
    with pytest.raises(ValueError, match="引用数量"):
        apply_human_review(records, [review | {"supported_claims": "3"}])


def test_local_model_config_precedence_is_silent_and_opt_in(tmp_path, monkeypatch, capsys):
    from scripts.run_rag_benchmark import load_llm_config
    from backend.llm import model_status
    config = tmp_path / "config.local.json"
    secret = "test-only-secret-never-use"
    config.write_text(json.dumps({"POKE_LLM_API_KEY": "  " + secret + "  ", "POKE_LLM_MODEL": " ", "POKE_LLM_BASE_URL": " https://example.invalid/v1 ", "UNRELATED": "ignore"}), encoding="utf-8-sig")
    monkeypatch.setenv("POKE_LLM_API_KEY", "old-test-value")
    monkeypatch.setenv("POKE_LLM_MODEL", "existing-test-model")
    monkeypatch.delenv("POKE_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("UNRELATED", raising=False)
    import os
    load_llm_config(config, enabled=False)
    assert os.environ["POKE_LLM_API_KEY"] == "old-test-value"
    load_llm_config(config, enabled=True)
    assert os.environ["POKE_LLM_API_KEY"] == secret
    assert os.environ["POKE_LLM_MODEL"] == "existing-test-model"
    assert os.environ["POKE_LLM_BASE_URL"] == "https://example.invalid/v1"
    assert "UNRELATED" not in os.environ
    assert secret not in json.dumps(model_status())
    captured = capsys.readouterr()
    assert captured.out == captured.err == ""
