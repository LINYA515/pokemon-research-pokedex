"""AI审查使用独立合成记录，不能把空人工表转换成人工批准。"""
import copy
import json
import shutil
from pathlib import Path

import pytest

from research.rag.ai_review import question_digest
from research.rag.benchmark import digest, load_questions
from scripts import run_rag_benchmark


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def ai_candidate(tmp_path, rag_banks):
    target = tmp_path / 'synthetic-ai-seal'
    shutil.copytree(rag_banks / 'benchmark-v2', target)
    rows, manifest = load_questions(target)
    reviews = [{'id':r['id'], 'reviewer_kind':'ai', 'reviewer':'unit-test fixture only',
                'reviewed_at_utc':'2026-11-20T00:00:00Z', 'decision':'approved_for_controlled_evaluation',
                'question_sha256':question_digest(r), 'protocol_sha256':manifest['protocol_sha256'],
                'checks':dict.fromkeys(('wording_and_scope','gold_recomputed','visible_answer_rubric','source_traceability'), True),
                'evidence':{'synthetic':'not an actual review'}, 'notes':'synthetic test fixture only'} for r in rows]
    manifest.update(dataset_status='ai_reviewed_sealed', ai_review_file='ai_question_review.jsonl', ai_review_authorization='synthetic fixture')
    write_reviews(target, reviews, manifest)
    return target, rows, reviews, manifest


def write_reviews(target, reviews, manifest):
    path = target / 'ai_question_review.jsonl'
    path.write_text(''.join(json.dumps(r, ensure_ascii=False)+'\n' for r in reviews), encoding='utf-8')
    manifest['ai_review_sha256'] = digest(path)
    (target/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')


def test_ai_seal_keeps_human_pending_and_original_question_bytes(ai_candidate, rag_banks):
    target, _, _, _ = ai_candidate
    rows, manifest = load_questions(target)
    assert manifest['dataset_status'] == 'ai_reviewed_sealed'
    assert all(r['review_status']=='pending_human_review' for r in rows)
    for name in ('dev.jsonl','test.jsonl','human_review.csv'):
        assert digest(target/name) == digest(rag_banks/'benchmark-v2'/name)


@pytest.mark.parametrize('field,value', [('reviewer_kind','human'),('reviewer',''),('decision','pending'),
    ('question_sha256','changed'),('protocol_sha256','changed'),('checks',{}),('evidence',{}),('notes',''),
    ('reviewed_at_utc','2026-11-20'),('reviewed_at_utc','2026-11-20T08:00:00+08:00')])
def test_invalid_ai_review_rejected_even_after_rehash(ai_candidate, field, value):
    target, _, reviews, manifest = ai_candidate
    reviews[0][field]=value
    write_reviews(target,reviews,manifest)
    with pytest.raises(ValueError):
        load_questions(target)


def test_duplicate_ai_question_rejected(ai_candidate):
    target, _, reviews, manifest = ai_candidate
    reviews[-1]=copy.deepcopy(reviews[0])
    write_reviews(target,reviews,manifest)
    with pytest.raises(ValueError, match='缺失、重复或多余'):
        load_questions(target)


def test_ai_status_cannot_bypass_original_human_seal(ai_candidate):
    target, _, reviews, manifest = ai_candidate
    manifest['dataset_status']='human_reviewed_sealed'
    manifest['review_sha256']=digest(target/'human_review.csv')
    write_reviews(target,reviews,manifest)
    with pytest.raises(ValueError, match='尚未完成'):
        load_questions(target)


def test_ai_test_requires_separate_explicit_flag_before_network(ai_candidate, monkeypatch):
    target, _, _, _ = ai_candidate
    monkeypatch.setattr('sys.argv',['run','--benchmark',str(target),'--split','test','--allow-test','--llm','--output',str(target/'never-created')])
    monkeypatch.setattr(run_rag_benchmark,'load_llm_config',lambda *a,**k:pytest.fail('gate must precede model configuration'))
    with pytest.raises(SystemExit) as error:
        run_rag_benchmark.main()
    assert error.value.code==2
    assert not (target/'never-created').exists()
