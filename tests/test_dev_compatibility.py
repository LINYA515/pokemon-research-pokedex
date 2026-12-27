"""只用修订版开发题回归题面解析与确定性结果。"""

import json
from pathlib import Path

import pytest

import backend.engine as engine_module
from research.rag.benchmark import COMMIT, Reference, score_answer


ROOT = Path(__file__).resolve().parents[1]
DEV = [row for row in map(json.loads, (ROOT / "research/rag/questions.jsonl").read_text(encoding="utf-8").splitlines())
       if row["split"] == "dev"]


@pytest.fixture(scope="module")
def engine():
    # 这些测试只覆盖结构化路径；不加载嵌入模型或调用聊天接口。
    class UnusedRetriever:
        name = "disabled-for-structured-tests"
        warning = None

        def __init__(self, *args):
            pass

        def search(self, *args):
            raise AssertionError("结构化开发题不应回退文本检索")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(engine_module, "TextRetriever", UnusedRetriever)
        patch.setattr(engine_module, "explain", lambda *a, **k: (None, None))
        patch.setattr(engine_module, "model_status", lambda: {"configured": False})
        yield engine_module.PokedexEngine(ROOT / "data/pokedex.sqlite")


@pytest.fixture(scope="module")
def reference():
    return Reference(ROOT / "data/raw" / COMMIT)


@pytest.mark.parametrize("mode", ["R1", "R2"])
@pytest.mark.parametrize("row", DEV, ids=lambda row: row["id"])
def test_development_wording_and_execution_gold(engine, reference, row, mode):
    assert row["split"] == "dev"
    result = engine.ask(row["question"], mode)
    score = score_answer(row, result, reference)
    assert result["intent"] != "clarification", result["answer"]
    assert score["correct"] is True, score


@pytest.mark.parametrize("question", [
    "路卡利欧的六项种族值及总和分别是多少？",
    "多边兽的6项种族值及总和分别是多少？",
    "盐石垒有哪些特性？请区分普通特性和隐藏特性。",
])
def test_new_fact_phrases_keep_structured_route(engine, question):
    assert engine.ask(question)["intent"] == "fact"


@pytest.mark.parametrize("question", [
    "路卡利欧100级的六项种族值及总和分别是多少？",
    "异色路卡利欧的六项种族值及总和分别是多少？",
    "盐石垒有哪些特性？请区分隐藏特性的获得条件。",
    "盐石垒的隐藏特性在晴天的弱点是多少？",
])
def test_new_phrases_do_not_hide_unsupported_conditions(engine, question):
    assert engine.ask(question)["intent"] == "clarification"


@pytest.mark.parametrize("row", [row for row in DEV if row["subtype"] == "team"], ids=lambda row: row["id"])
def test_all_team_weaknesses_visible_and_supported(engine, row):
    result = engine.ask(row["question"])
    summary = result["answer"]
    weak = [m for m in result["team"]["matchups"] if m["weak_count"] > 0]
    # 多于六类弱点也必须完整展示；无需从模型解释中补齐。
    assert summary.count("只弱点") == len(weak)
    for matchup in weak:
        assert f"{matchup['type_name']}：{matchup['weak_count']}只弱点" in summary
    evidence = next(item for item in result["evidence"] if item["id"] == "team-type-chart")
    assert evidence["kind"] == "rule"
    for matchup in result["team"]["matchups"]:
        assert f"{matchup['type_name']}：" in evidence["text"]
        for member, multiplier in zip(result["team"]["members"], matchup["multipliers"]):
            assert f"{member['name']} ×{multiplier:g}" in evidence["text"]
