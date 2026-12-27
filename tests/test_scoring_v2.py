import copy
import json
from types import SimpleNamespace

import pytest

from research.rag.scoring_v2 import apply_reviews, score_response, summarize


def record(identifier="F001", mode="R2"):
    row = {
        "gold": {"kind": "numbers", "values": {"total": 320}},
        "answer_gold": {"kind": "numbers", "values": {"total": 320}},
        "answer_rubric": {"required": ["种族值总和"], "optional": [], "scope": "默认形态"},
    }
    response = {"intent": "fact", "engine": "llm", "answer": "总和320。\n\n模型解读：\n总和999。"}
    return {"id": identifier, "mode": mode, "question": "种族值总和？", **row,
            "task_context": "固定快照，默认形态", "response": response,
            "score": score_response(row, response, SimpleNamespace())}


def review(item, **overrides):
    result = {"id": item["id"], "mode": item["mode"], "question": item["question"],
              "answer": item["response"]["answer"], "answer_gold": json.dumps(item["answer_gold"]),
              "gold": json.dumps(item["gold"]), "evidence": json.dumps(item["response"].get("evidence", [])),
              "execution_correct": "" if item["score"]["execution"]["correct"] is None else str(item["score"]["execution"]["correct"]),
              "answer_rubric": json.dumps(item["answer_rubric"]), "task_context": item["task_context"],
              "answer_correct": "", "supported_claims": "", "total_checkable_claims": "",
              "reviewer": "", "reviewed_at_utc": "", "notes": ""}
    result.update(overrides)
    return result


SIGNED = {"reviewer": "test fixture only", "reviewed_at_utc": "2026-11-19T05:00:00Z"}


def test_correct_execution_never_approves_conflicting_model_explanation():
    item = record()
    assert item["score"]["execution"]["correct"] is True
    assert item["score"]["answer"]["correct"] is None
    assert item["score"]["answer"]["needs_manual_review"]
    assert item["score"]["citation"]["support_rate"] is None
    assert summarize([item])["R2"]["answer_accuracy"] is None


@pytest.mark.parametrize("response", [
    {"intent": "fact", "answer": ""},
    {"intent": "clarification", "answer": "请明确条件。"},
    {"intent": "text", "engine": "evidence", "answer": "只检索到资料", "pokemon": [{"id": 25}]},
])
def test_empty_clarification_and_r0_cards_still_require_visible_answer_review(response):
    item = record()
    score = score_response(item, response, SimpleNamespace())
    assert score["answer"]["correct"] is None
    if response["intent"] == "text":
        assert score["execution"]["correct"] is None


def test_rule_payload_does_not_validate_visible_text():
    item = record()
    item["gold"] = {"kind": "defense", "values": {"12": 4}}
    response = {"intent": "defense", "engine": "llm", "answer": "免疫草攻击。", "defense": [{"type_id": 12, "multiplier": 4}]}
    score = score_response(item, response, SimpleNamespace())
    assert score["execution"]["correct"] is True
    assert score["answer"]["correct"] is None


def test_empty_review_preserves_pending_and_original_records():
    items = [record()]
    original = copy.deepcopy(items)
    updated, totals = apply_reviews(items, [review(items[0])])
    assert items == original
    assert updated[0]["score"]["answer"]["correct"] is None
    assert totals["R2"]["answer_review_coverage"] == 0
    assert totals["R2"]["answer_accuracy"] is None
    assert totals["R2"]["supported_claims"] is None


def test_final_accuracy_requires_all_answers_and_uses_full_denominator():
    items = [record("F001"), record("F002")]
    reviews = [review(items[0], answer_correct="true", **SIGNED), review(items[1])]
    updated, totals = apply_reviews(items, reviews)
    assert totals["R2"]["answer_review_coverage"] == 0.5
    assert totals["R2"]["answer_accuracy"] is None
    reviews[1].update(answer_correct="false", **SIGNED)
    updated, totals = apply_reviews(items, reviews)
    assert totals["R2"]["answer_accuracy"] == 0.5
    assert totals["R2"]["total_answers"] == 2
    assert updated[1]["score"]["execution"]["correct"] is True
    assert updated[1]["score"]["answer"]["correct"] is False


def test_citation_only_review_does_not_approve_answer():
    item = record()
    updated, totals = apply_reviews([item], [review(item, supported_claims="1", total_checkable_claims="2", **SIGNED)])
    assert updated[0]["score"]["answer"]["correct"] is None
    assert totals["R2"]["citation_support_rate"] == 0.5
    assert totals["R2"]["citation_review_coverage"] == 1
    assert totals["R2"]["answer_review_coverage"] == 0


def test_zero_checkable_claims_is_reviewed_but_rate_remains_null():
    item = record()
    updated, totals = apply_reviews([item], [review(item, supported_claims="0", total_checkable_claims="0", **SIGNED)])
    assert updated[0]["score"]["citation"]["reviewed"]
    assert totals["R2"]["citation_review_coverage"] == 1
    assert totals["R2"]["citation_support_rate"] is None


@pytest.mark.parametrize("patch", [
    {"answer_correct": "true"},
    {"answer_correct": "true", "reviewer": "test fixture only"},
    {"answer_correct": "true", **SIGNED, "reviewed_at_utc": "2026-11-19"},
    {"answer_correct": "true", **SIGNED, "reviewed_at_utc": "2026-11-19T13:00:00+08:00"},
    {"answer_correct": "true", **SIGNED, "reviewed_at_utc": "not a date"},
    {"answer_correct": "probably", **SIGNED},
    {"supported_claims": "1", **SIGNED},
    {"total_checkable_claims": "1", **SIGNED},
    {"supported_claims": "2", "total_checkable_claims": "1", **SIGNED},
    {"supported_claims": "-1", "total_checkable_claims": "1", **SIGNED},
    {"supported_claims": "0.5", "total_checkable_claims": "1", **SIGNED},
])
def test_invalid_or_unsigned_review_is_rejected(patch):
    item = record()
    with pytest.raises(ValueError):
        apply_reviews([item], [review(item, **patch)])


@pytest.mark.parametrize("key,value", [
    ("question", "别的问题"), ("answer", "删掉矛盾解读"),
    ("answer_gold", '{"changed": true}'), ("answer_gold", "bad json"),
    ("answer_rubric", '{}'), ("task_context", "另一套范围"),
    ("gold", '{"changed": true}'), ("gold", "bad json"),
    ("evidence", '[{"id":"invented","text":"伪造证据"}]'), ("evidence", "bad json"),
    ("execution_correct", "False"),
])
def test_modified_review_material_rejected_even_when_unfilled(key, value):
    item = record()
    with pytest.raises(ValueError):
        apply_reviews([item], [review(item, **{key: value})])


@pytest.mark.parametrize("variant", ["missing", "duplicate", "wrong_mode", "duplicate_record"])
def test_review_identity_set_must_match(variant):
    item = record()
    items, reviews = [item], [review(item)]
    if variant == "missing":
        reviews = []
    elif variant == "duplicate":
        reviews *= 2
    elif variant == "wrong_mode":
        reviews[0]["mode"] = "R0"
    else:
        items *= 2
    with pytest.raises(ValueError, match="缺失、重复或多余"):
        apply_reviews(items, reviews)


@pytest.mark.parametrize("answer_gold,visible", [
    ({"kind": "entities", "ids": [150, 149, 151, 144, 145], "ordered": True}, "超梦、快龙、梦幻、急冻鸟、闪电鸟。"),
    ({"kind": "team_weaknesses", "weaknesses": {"岩石": [6]}}, "喷火龙弱岩石，倍率为4。"),
])
def test_review_does_not_impose_unrequested_candidate_count_or_full_matrix(answer_gold, visible):
    item = record()
    item.update(answer_gold=answer_gold)
    item["response"]["answer"] = visible
    updated, totals = apply_reviews([item], [review(item, answer_correct="true", **SIGNED)])
    assert updated[0]["score"]["answer"]["correct"] is True
    assert totals["R2"]["answer_accuracy"] == 1


def test_blank_review_does_not_inherit_old_manual_approval():
    item = record()
    item["score"]["answer"]["correct"] = True
    item["human_review"] = SIGNED
    updated, _ = apply_reviews([item], [review(item)])
    assert updated[0]["score"]["answer"]["correct"] is None
    assert "human_review" not in updated[0]


def test_citation_review_rejects_changed_evidence_text():
    item = record()
    item["response"]["evidence"] = [{"id": "source", "text": "总和320", "url": "https://example.test/source"}]
    altered = [{"id": "source", "text": "总和999", "url": "https://example.test/source"}]
    with pytest.raises(ValueError, match="evidence"):
        apply_reviews([item], [review(item, evidence=json.dumps(altered), supported_claims="1", total_checkable_claims="1", **SIGNED)])


def test_unscored_execution_blank_survives_csv_review_roundtrip():
    item = record()
    item["score"]["execution"]["correct"] = None
    updated, totals = apply_reviews([item], [review(item)])
    assert updated[0]["score"]["execution"]["correct"] is None
    assert totals["R2"]["answer_accuracy"] is None


@pytest.mark.parametrize("answer", [
    "种族值总和是 **320**。", "种族值总和为 __320__。",
    "**种族值总和**是 **320**。", "总和：320。",
])
def test_numeric_extraction_accepts_markdown_emphasis_and_copula(answer):
    item = record(mode="R0")
    response = {"intent": "text", "engine": "llm", "answer": answer}
    score = score_response(item, response, SimpleNamespace())
    assert score["execution"]["correct"] is True
    assert score["execution"]["basis"] == "text_field_extraction"
    assert score["answer"]["correct"] is None


@pytest.mark.parametrize("answer", ["总和是 **320**，总和为 **999**。", "总和是三百二十。"])
def test_numeric_extraction_does_not_resolve_conflicts_or_unsupported_formats(answer):
    item = record(mode="R0")
    response = {"intent": "text", "engine": "llm", "answer": answer}
    score = score_response(item, response, SimpleNamespace())
    assert score["execution"]["correct"] is None
    assert score["execution"]["failure_class"] == "ambiguous_numeric_extraction"


def test_numeric_extraction_leaves_unconverted_units_unscored():
    item = record(mode="R0")
    item["gold"] = {"kind": "numbers", "values": {"height": 1.2}}
    response = {"intent": "text", "engine": "llm", "answer": "身高是 **120厘米**。"}
    score = score_response(item, response, SimpleNamespace())
    assert score["execution"]["correct"] is None


@pytest.mark.parametrize("intent,basis", [
    ("fact", "deterministic_answer_extraction"),
    ("defense", "structured_execution"),
    ("clarification", "unavailable"),
])
def test_automatic_score_records_its_evidence_basis(intent, basis):
    item = record()
    response = {"intent": intent, "engine": "llm", "answer": "总和320。"}
    assert score_response(item, response, SimpleNamespace())["execution"]["basis"] == basis
