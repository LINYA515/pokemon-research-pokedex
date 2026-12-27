"""独立校验AI题库审查证据；不写入或代替人工审核表。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path


def question_digest(row: dict) -> str:
    return hashlib.sha256(json.dumps(row, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


def validate_ai_question_reviews(directory: Path, rows: list[dict], manifest: dict) -> list[dict]:
    if manifest.get('schema_version') != 2 or manifest.get('dataset_status') != 'ai_reviewed_sealed':
        raise ValueError('AI封存仅支持明确标记的v2题库。')
    if manifest.get('ai_review_file') != 'ai_question_review.jsonl' or not manifest.get('ai_review_authorization'):
        raise ValueError('缺少AI审查文件声明或用户同意调整审核前置条件的记录。')
    path = directory / 'ai_question_review.jsonl'
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != manifest.get('ai_review_sha256'):
        raise ValueError('AI审查记录哈希不匹配。')
    reviews = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]
    lookup = {row['id']: row for row in rows}
    if len(reviews) != len(rows) or len({r.get('id') for r in reviews}) != len(reviews) or {r.get('id') for r in reviews} != set(lookup):
        raise ValueError('AI审查题号缺失、重复或多余。')
    for review in reviews:
        row = lookup[review['id']]
        if review.get('reviewer_kind') != 'ai' or not str(review.get('reviewer', '')).strip() or review.get('decision') != 'approved_for_controlled_evaluation':
            raise ValueError(f"{row['id']}缺少明确AI身份或仍未审查通过。")
        if review.get('question_sha256') != question_digest(row) or review.get('protocol_sha256') != manifest.get('protocol_sha256'):
            raise ValueError(f"{row['id']}审查绑定的题目、答案或协议已改变。")
        if not isinstance(review.get('checks'), dict) or not all(review['checks'].get(key) is True for key in ('wording_and_scope', 'gold_recomputed', 'visible_answer_rubric', 'source_traceability')):
            raise ValueError(f"{row['id']}缺少完整的AI审查检查项。")
        if not isinstance(review.get('evidence'), dict) or not review['evidence'] or not str(review.get('notes', '')).strip():
            raise ValueError(f"{row['id']}缺少审查依据或局限说明。")
        try:
            reviewed_at = datetime.fromisoformat(review['reviewed_at_utc'].replace('Z', '+00:00'))
        except (KeyError, ValueError, TypeError) as exc:
            raise ValueError('AI审核时间必须是有效UTC ISO时间。') from exc
        if reviewed_at.utcoffset() is None or reviewed_at.utcoffset().total_seconds() != 0:
            raise ValueError('AI审核时间必须包含UTC时区。')
    return reviews
