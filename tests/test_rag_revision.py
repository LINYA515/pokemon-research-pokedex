import csv
import json
import sys
from pathlib import Path

import pytest

from research.rag.benchmark import COMMIT, digest, load_questions
from research.rag.scoring_v2 import score_response
from scripts.revise_rag_benchmark import create, answer_standard
from scripts.run_rag_benchmark import protocol_explainer, review_fields, review_row, summarize

ROOT = Path(__file__).resolve().parents[1]


def test_revision_preserves_parent_and_split_and_blank_reviews(tmp_path, rag_banks):
    source = rag_banks / "benchmark-v1"
    before = {p.name: digest(p) for p in source.iterdir() if p.is_file()}
    output = tmp_path / "revision"
    args = (source, output, ROOT / "research/rag/questions.jsonl", ROOT / "data/raw" / COMMIT)
    manifest = create(*args)
    rows, _ = load_questions(output)
    original, _ = load_questions(source)
    assert manifest["distribution"]["splits"] == {"dev": 60, "test": 180}
    assert manifest["distribution"]["enumeration"] == {"dev": 10, "test": 30}
    assert manifest["replaced_test_ids"] == ["L018", "L024", "L033", "L036"]
    assert len(manifest["review_display_sha256"]) == 240
    assert [(r["id"], r["split"], r["subtype"]) for r in rows] == [(r["id"], r["split"], r["subtype"]) for r in original]
    with (output / "human_review.csv").open(encoding="utf-8-sig", newline="") as handle:
        review = list(csv.DictReader(handle))
    assert len(review) == 240
    assert all(not r[k] for r in review for k in ("approved", "reviewer", "reviewed_at_utc", "notes"))
    with pytest.raises(ValueError, match="非空"):
        create(*args)
    assert before == {p.name: digest(p) for p in source.iterdir() if p.is_file()}


def test_top_answer_count_and_internal_count_are_distinct():
    answer, rubric = answer_standard({"kind": "entities", "ids": [10, 20], "matched_count": 100, "ordered": True})
    assert answer["count"] == 2 and answer["count_required"] is False
    assert "matched_count" not in answer


def test_rule_answer_does_not_require_neutral_rows_or_team_matrix():
    answer, _ = answer_standard({"kind": "defense", "values": {"1": 1, "2": 2, "3": 0}})
    assert answer["values"] == {"2": 2, "3": 0}
    team, _ = answer_standard({"kind": "team", "members": [10, 20], "values": {"1": [1, 1], "2": [2, 4], "3": [0.5, 0]}})
    assert team["weakness_counts"] == {"2": 2} and "values" not in team


def test_shared_context_and_budget_forwarded_without_gold():
    captured = []
    def explain(*args, **kwargs):
        captured.append((args, kwargs))
        return "合成回答", None
    adapter = protocol_explainer(explain, {"task_context": "合成共同前提", "generation": {"max_tokens": 4096}})
    for authoritative in (None, "合成程序结果", "合成完整性结果"):
        adapter("同一个原始问题", [{"id": "synthetic"}], authoritative)
    assert all(args[0] == "同一个原始问题" for args, _ in captured)
    assert all(kwargs == {"task_context": "合成共同前提", "max_tokens": 4096} for _, kwargs in captured)


def test_runner_review_roundtrip_keeps_visible_answer_pending():
    from types import SimpleNamespace
    row = {"gold": {"kind": "numbers", "values": {"total": 320}}, "answer_gold": {"kind": "numbers", "values": {"total": 320}}, "answer_rubric": {"required": ["全段不得矛盾"]}}
    response = {"intent": "fact", "engine": "llm", "answer": "总和320\n\n模型解读：\n总和999。", "evidence": []}
    record = {**row, "id": "SYNTHETIC", "question": "合成问题", "mode": "R2", "category": "fact", "subtype": "stat_total", "elapsed_ms": 1, "task_context": "合成前提", "response": response, "score": score_response(row, response, SimpleNamespace())}
    result = summarize([record])["R2"]
    assert result["execution_correct"] == 1 and result["answer_accuracy"] is None
    assert result["answer_review_coverage"] == 0
    review = review_row(record)
    assert review["answer"] == response["answer"]
    assert "answer_correct" not in review
    assert set(review) <= set(review_fields(True))
    assert json.loads(review["answer_gold"]) == row["answer_gold"]


@pytest.mark.parametrize("version", ["benchmark-v1", "benchmark-v2"])
def test_unsigned_formal_run_rejected_before_config_or_model(tmp_path, monkeypatch, capsys, version, rag_banks):
    import scripts.run_rag_benchmark as runner
    monkeypatch.setattr(runner, "load_llm_config", lambda *a, **kw: pytest.fail("待审核题库不应读取密钥或启用模型"))
    monkeypatch.setattr(sys, "argv", ["run_rag_benchmark", "--benchmark", str(rag_banks / version), "--split", "test", "--allow-test", "--llm", "--output", str(tmp_path / "no-run")])
    with pytest.raises(SystemExit) as exc:
        runner.main()
    assert exc.value.code == 2
    assert "已完成人工审核" in capsys.readouterr().err
    assert not (tmp_path / "no-run").exists()


def test_v2_runner_and_blank_review_use_synthetic_engine_only(tmp_path, monkeypatch, rag_banks):
    from types import SimpleNamespace
    import backend.engine as engine_module
    import scripts.run_rag_benchmark as runner

    class SyntheticEngine:
        def __init__(self, path):
            self.metadata = {"commit": COMMIT}
            self.retriever = SimpleNamespace(name="synthetic-test-only")

        def ask(self, question, mode):
            return {"intent": "clarification", "engine": "evidence", "answer": "仅用于文件流程的合成响应", "evidence": []}

    monkeypatch.setattr(engine_module, "PokedexEngine", SyntheticEngine)
    monkeypatch.setattr(engine_module, "explain", lambda *a, **kw: pytest.fail("不应调用模型"))
    monkeypatch.setattr(engine_module, "model_status", lambda: {})
    output = tmp_path / "synthetic-run"
    monkeypatch.setattr(sys, "argv", ["run_rag_benchmark", "--benchmark", str(rag_banks / "benchmark-v2"), "--limit", "1", "--modes", "R0", "R1", "R2", "--output", str(output)])
    runner.main()
    summary = json.loads((output / "summary.json").read_text(encoding="utf-8"))
    assert all(r["answer_accuracy"] is None for r in summary["results"].values())
    assert not (output / "calls.jsonl").exists()
    runner.review_summary(output)
    reviewed = json.loads(next(output.glob("reviewed_summary_*.json")).read_text(encoding="utf-8"))
    assert all(r["answer_review_coverage"] == 0 for r in reviewed["results"].values())
