"""将内部执行指标、完整可见答案和引用支持分别评分。"""
from __future__ import annotations

import copy
import json
from datetime import datetime

from .benchmark import score_answer


def _pending_answer() -> dict:
    return {"correct": None, "needs_manual_review": True, "failure_class": "pending_visible_answer_review"}


def _pending_citation() -> dict:
    return {"support_rate": None, "reviewed": False, "supported_claims": None, "total_checkable_claims": None}


def score_response(row: dict, response: dict, ref) -> dict:
    """标明自动核对依据；包括空回答、澄清在内的完整最终答案均待人审。"""
    if "answer_gold" not in row or "answer_rubric" not in row:
        raise ValueError("v2 题目必须包含用户可见答案标准和评分口径。")
    execution = score_answer(row, response, ref)
    intent = response.get("intent")
    if intent == "text" and response.get("engine") == "llm":
        execution["basis"] = "text_field_extraction"
    elif intent == "fact":
        execution["basis"] = "deterministic_answer_extraction"
    elif intent in ("enumeration", "evolution", "defense", "team"):
        execution["basis"] = "structured_execution"
    else:
        execution["basis"] = "unavailable"
    return {
        "execution": execution,
        "answer": _pending_answer(),
        "citation": _pending_citation(),
    }


def summarize(records: list[dict]) -> dict:
    """未全量审核不输出最终准确率，避免混用不同审核覆盖率。"""
    result = {}
    for mode in sorted({r["mode"] for r in records}):
        current = [r for r in records if r["mode"] == mode]
        total = len(current)
        executed = [r["score"]["execution"] for r in current if r["score"]["execution"].get("correct") is not None]
        answered = [r["score"]["answer"] for r in current if r["score"]["answer"].get("correct") is not None]
        citations = [r["score"]["citation"] for r in current if r["score"]["citation"].get("reviewed")]
        correct = sum(a["correct"] is True for a in answered)
        supported = sum(c["supported_claims"] for c in citations)
        checkable = sum(c["total_checkable_claims"] for c in citations)
        result[mode] = {
            "total_answers": total,
            "execution_scored": len(executed),
            "execution_correct": sum(s["correct"] is True for s in executed),
            "execution_scoring_coverage": len(executed) / total,
            "execution_accuracy_on_scored": sum(s["correct"] is True for s in executed) / len(executed) if executed else None,
            "reviewed_answers": len(answered),
            "unreviewed_answers": total - len(answered),
            "answer_review_coverage": len(answered) / total,
            "correct_reviewed_answers": correct,
            "answer_accuracy": correct / total if len(answered) == total else None,
            "citation_reviewed_answers": len(citations),
            "citation_review_coverage": len(citations) / total,
            "supported_claims": supported if citations else None,
            "total_checkable_claims": checkable if citations else None,
            "citation_support_rate": supported / checkable if checkable else None,
            "scope_note": "执行指标不代表最终答案正确；最终准确率仅全量人审后以全部题为分母。引用率须同时报告审核覆盖率。",
        }
    return result


def _text(row: dict, key: str) -> str:
    value = row.get(key, "")
    if not isinstance(value, str):
        raise ValueError(f"审核字段 {key} 必须为文本。")
    return value.strip()


def _identity(review: dict) -> dict:
    reviewer = _text(review, "reviewer")
    timestamp = _text(review, "reviewed_at_utc")
    if not reviewer or not timestamp:
        raise ValueError("填写答案或引用评分必须提供真实审核人和 UTC 审核时间。")
    try:
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("审核时间必须是带 UTC 时区的 ISO 时间。") from exc
    if parsed.utcoffset() is None or parsed.utcoffset().total_seconds() != 0:
        raise ValueError("审核时间必须是带 UTC 时区的 ISO 时间。")
    return {"reviewer": reviewer, "reviewed_at_utc": timestamp, "notes": _text(review, "notes")}


def apply_reviews(records: list[dict], reviews: list[dict]) -> tuple[list[dict], dict]:
    """依据完整审核表重放人工结论；保留原响应及执行分数，不推断空白项。"""
    lookup = {(r["id"], r["mode"]): r for r in reviews}
    keys = {(r["id"], r["mode"]) for r in records}
    if len(keys) != len(records) or len(lookup) != len(reviews) or set(lookup) != keys:
        raise ValueError("审核题号和模式存在缺失、重复或多余。")
    result = copy.deepcopy(records)
    for record in result:
        review = lookup[record["id"], record["mode"]]
        if review.get("question") != record["question"] or review.get("answer") != record["response"].get("answer", ""):
            raise ValueError("审核问题或完整回答与原始响应不一致。")
        reference_fields = {
            "gold": record["gold"],
            "answer_gold": record["answer_gold"],
            "evidence": record["response"].get("evidence", []),
        }
        if "answer_rubric" in record:
            reference_fields["answer_rubric"] = record["answer_rubric"]
        for key, expected in reference_fields.items():
            try:
                actual = json.loads(review.get(key, ""))
            except (ValueError, TypeError) as exc:
                raise ValueError(f"审核字段 {key} 不是有效 JSON。") from exc
            if actual != expected:
                raise ValueError(f"审核字段 {key} 与原始标准不一致。")
        execution_correct = record["score"]["execution"].get("correct")
        displayed_execution = "" if execution_correct is None else str(execution_correct)
        if str(review.get("execution_correct", "")) != displayed_execution:
            raise ValueError("审核执行分数与原始 execution_correct 不一致。")
        if "task_context" in record and review.get("task_context") != record["task_context"]:
            raise ValueError("审核任务前提与原始 task_context 不一致。")
        # 审核表是本次结论来源，不能继承输入记录中旧的人工评分。
        record["score"]["answer"] = _pending_answer()
        record["score"]["citation"] = _pending_citation()
        record.pop("human_review", None)
        manual = _text(review, "answer_correct").lower()
        supported, checkable = _text(review, "supported_claims"), _text(review, "total_checkable_claims")
        if bool(supported) != bool(checkable):
            raise ValueError("引用支持数和可核查声明总数必须同时填写。")
        if not any((manual, supported, checkable)):
            continue
        record["human_review"] = _identity(review)
        if manual:
            if manual not in ("true", "false", "yes", "no", "1", "0"):
                raise ValueError("answer_correct 只接受 true/false、yes/no 或 1/0。")
            correct = manual in ("true", "yes", "1")
            record["score"]["answer"] = {
                "correct": correct, "needs_manual_review": False,
                "failure_class": None if correct else "human_visible_answer_mismatch",
            }
        if supported:
            try:
                support_n, total_n = int(supported), int(checkable)
            except ValueError as exc:
                raise ValueError("引用声明计数必须是非负整数。") from exc
            if not 0 <= support_n <= total_n:
                raise ValueError("引用声明计数必须满足 0 ≤ 支持数 ≤ 总数。")
            record["score"]["citation"] = {
                "support_rate": support_n / total_n if total_n else None, "reviewed": True,
                "supported_claims": support_n, "total_checkable_claims": total_n,
            }
    return result, summarize(result)
