"""从已审查的 v1 创建独立 v2 草案，保留原件、修改记录和空白人工审核表。"""
from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from research.rag.benchmark import COMMIT, Reference, digest, json_text, load_questions, now, validate

TASK_CONTEXT = (
    "本评测使用固定PokéAPI快照2bf639e5572812a67d2b94903fdcb9d095f5aeb2中1–1025物种的默认形态；"
    "世代指首次登场世代，不是历史游戏版本。身高、体重标准单位是米、千克，接受准确的等价单位换算。"
    "属性与队伍题只按18属性基础防御表计算，不计特性、道具、招式、天气、太晶化或形态变化。"
    "特性名单含普通及隐藏特性，单体特性题须区分两者。进化链指含本体、祖先与分支的完整家族及有向进化边，不要求具体进化条件。"
    "完整列举题要求完整名单及其数量；前N名题只要求按题面排序的N只名单，不要求截取前的总候选数，同分按全国图鉴编号升序。"
    "防御题须列出弱点、抗性和免疫及倍率，中性倍率可省略。队伍题须列出所有至少使一名成员受到超有效攻击的属性及对应弱点成员数；"
    "成员细节、抗性、免疫及中性矩阵均可选，但提供的信息不得错误。仅依据提供证据回答，证据不足须明确说明，不补造事实。"
)
PROTOCOL = {
    "version": "pokemon-rag-v2", "task_context": TASK_CONTEXT,
    "generation": {"max_tokens": 4096, "temperature": 0, "status": "candidate_pending_development_validation"},
    "evaluation": {
        "execution": "内部集合、计数、排序、完整倍率矩阵，不能替代最终答案分数。",
        "answer": "按answer_gold与answer_rubric人工审阅完整可见回答，包含模型解读；待审核为null。",
        "citation": "逐条核查声明是否获引用支持，存在引用编号不等于支持。",
        "accuracy": "同一模式全部回答审核后才报告最终答案准确率；始终报告审核覆盖率。",
    },
    "fairness": ["R0/R1/R2使用完全相同的task_context与输出上限。", "不向系统传递query、gold、answer_gold或审核规则中的具体答案。", "R1完整查询不截断，允许R1与R2结果相同。", "原始question用于路由；统一task_context独立传给语言模型，不删除问题中的条件或按gold改写问题。"],
    "limits": ["没有执行模型预算试验；4096为开发前候选上限，正式封存前须验证并冻结。", "数据和评分准备不证明当前自然语言解析器已兼容全部修订问法；只允许用开发集调试。"],
}


def recompute(row, ref):
    q = row["query"]
    kind = q["kind"]
    p = ref.species.get(q.get("pokemon_id"))
    if kind == "fact":
        return {"kind": "numbers", "values": {k: p["total"] if k == "total" else p["stats"][k] for k in q["fields"]}}
    if kind in ("body", "generation"):
        return {"kind": "numbers", "values": {k: p[k] for k in (("height", "weight") if kind == "body" else ("generation",))}}
    if kind == "types":
        return {"kind": "types", "ids": p["types"]}
    if kind == "abilities":
        return {"kind": "abilities", "values": {str(k): v for k, v in p["abilities"].items()}}
    if kind == "enumeration":
        ids, count = ref.select(q["condition"])
        return {"kind": "entities", "ids": ids, "matched_count": count, "ordered": "top" in q["condition"]}
    if kind == "evolution":
        ids = ref.family(p["id"])
        return {"kind": "evolution", "ids": ids, "edges": [[ref.species[i]["parent"], i] for i in ids if ref.species[i]["parent"] in ids]}
    if kind in ("defense", "entity_defense"):
        return {"kind": "defense", "values": ref.defense(q["types"] if kind == "defense" else p["types"])}
    members = q["members"]
    return {"kind": "team", "members": members, "values": {str(t): [ref.defense(ref.species[i]["types"])[str(t)] for i in members] for t in range(1, 19)}}


def answer_standard(gold):
    answer = copy.deepcopy(gold)
    rubric = {"scope": "完整可见回答，包括模型解读；按共同task_context解释题面。", "required": [], "optional": [], "contradictions": "必需答案正确但附加说明矛盾，最终答案仍判错；不得忽略模型解读。"}
    kind = gold["kind"]
    if kind == "entities":
        answer.pop("matched_count")
        answer.update(count=len(gold["ids"]), count_required=not gold["ordered"])
        rubric["required"] = ["实体集合完整、无重复；有序题顺序正确。", "非前N名题报告名单数量；前N名题不要求截取前候选数量。"]
        rubric["optional"] = ["前N名题额外给出内部候选总数不加分，给出时不能错误。"]
    elif kind == "defense":
        answer["values"] = {k: v for k, v in gold["values"].items() if v != 1}
        rubric["required"] = ["列出全部非中性攻击类型及正确倍率，区分弱点、抗性、免疫。"]
        rubric["optional"] = ["中性倍率可省略；若提供应为1。"]
    elif kind == "team":
        answer = {"kind": "team_weaknesses", "members": gold["members"], "weakness_counts": {k: sum(v > 1 for v in values) for k, values in gold["values"].items() if any(v > 1 for v in values)}}
        rubric["required"] = ["列出所有使至少一名成员受超有效攻击的属性及弱点成员数；不得仅列最多5项。"]
        rubric["optional"] = ["完整18×N矩阵、各成员倍率、抗性及免疫数量不要求；提供时按执行gold核查，不得矛盾。", "不作完整对战胜负、配招或特性推断。"]
    elif kind == "numbers":
        rubric["required"] = ["逐字段核对数值；六项种族值题已明确要求总和；不按输出格式或关键词判语义正确。"]
        rubric["optional"] = ["身高体重接受准确等价单位换算，例如0.4米与40厘米。"]
        if "height" in gold["values"]:
            answer["units"] = {"height": "m", "weight": "kg"}
    elif kind == "evolution":
        rubric["required"] = ["完整家族含本体、祖先及分支；全部有向边正确，名单次序不限。"]
        rubric["optional"] = ["进化条件不要求，不能以未提供证据补造。"]
    elif kind == "abilities":
        rubric["required"] = ["列全特性并正确区分普通和隐藏特性；顺序不限。"]
    else:
        rubric["required"] = ["默认形态属性集合正确；顺序不限。"]
    return answer, rubric


def item_sources(row, ref):
    q = row["query"]
    kind = q["kind"]
    ids = q.get("members", [q["pokemon_id"]] if "pokemon_id" in q else [])
    forms = [ref.species[i]["form_id"] for i in ids]
    selectors = {}
    if ids:
        selectors["pokemon_species_names.csv"] = {"pokemon_species_id": ids, "local_language_id": 12}
    if kind != "defense" and kind != "evolution":
        selectors["pokemon.csv"] = {"species_id": ids or "1..1025", "is_default": 1}
    if kind == "fact":
        selectors["pokemon_stats.csv"] = {"pokemon_id": forms, "stat_id": "1..6"}
    elif kind == "generation":
        selectors["pokemon_species.csv"] = {"id": ids, "field": "generation_id"}
    elif kind == "evolution":
        family = row["gold"]["ids"]
        selectors["pokemon_species.csv"] = {"id": family, "fields": ["evolves_from_species_id", "evolution_chain_id"]}
        selectors["pokemon_species_names.csv"]["pokemon_species_id"] = family
    elif kind == "abilities":
        selectors["pokemon_abilities.csv"] = {"pokemon_id": forms, "is_hidden": "0 or 1"}
        selectors["ability_names.csv"] = {"ability_id": [int(k) for k in row["gold"]["values"]], "local_language_id": "12 preferred, 9 fallback"}
    elif kind == "enumeration":
        c = q["condition"]
        selectors["pokemon_species.csv"] = {"id": "1..1025", "filters": {k: c[k] for k in ("generation", "legendary", "mythical") if k in c}}
        selectors["pokemon_species_names.csv"] = {"pokemon_species_id": row["gold"]["ids"], "local_language_id": 12}
        ts = sorted(set(c.get("all", []) + c.get("any", []) + c.get("not", [])))
        if ts:
            selectors["pokemon_types.csv"] = {"pokemon_id": "all default forms", "type_predicates": {k: c[k] for k in ("all", "any", "not") if k in c}}
            selectors["type_names.csv"] = {"type_id": ts, "local_language_id": 12}
        if c.get("stats") or c.get("sort", "id") != "id":
            selectors["pokemon_stats.csv"] = {"pokemon_id": "all default forms", "stat_id": "1..6", "filters": c.get("stats", []), "sort": c.get("sort", "id")}
        if "ability" in c:
            selectors["pokemon_abilities.csv"] = {"pokemon_id": "all default forms", "ability_id": c["ability"], "is_hidden": "0 or 1"}
            selectors["ability_names.csv"] = {"ability_id": c["ability"], "local_language_id": "12 preferred, 9 fallback"}
    if kind in ("types", "entity_defense", "team"):
        selectors["pokemon_types.csv"] = {"pokemon_id": forms, "slot": "1 or 2"}
        selectors["type_names.csv"] = {"type_id": "1..18", "local_language_id": 12}
    if kind in ("defense", "entity_defense", "team"):
        selectors["type_efficacy.csv"] = {"damage_type_id": "1..18", "target_type_id": q.get("types", sorted({t for i in ids for t in ref.species[i]["types"]}))}
        selectors["type_names.csv"] = {"type_id": "1..18", "local_language_id": 12}
    return [{"file": filename, **ref.sources[filename], "row_selector": json.dumps(selector, ensure_ascii=False, sort_keys=True)} for filename, selector in sorted(selectors.items())]


def readable(gold, ref):
    kind = gold["kind"]
    label = lambda i: f"#{int(i):04d} {ref.species[int(i)]['name']}"
    if kind == "numbers":
        labels = {"hp": "HP", "attack": "攻击", "defense": "防御", "sp_attack": "特攻", "sp_defense": "特防", "speed": "速度", "total": "总和", "height": "身高(米)", "weight": "体重(千克)", "generation": "首次登场世代"}
        return "；".join(f"{labels[k]}={v:g}" for k, v in gold["values"].items())
    if kind == "entities":
        count = gold.get("count", gold.get("matched_count"))
        return f"{'内部匹配数' if 'matched_count' in gold else '返回数'}={count}；返回{len(gold['ids'])}只；有序={gold['ordered']}；" + "、".join(label(i) for i in gold["ids"])
    if kind == "types":
        return " / ".join(ref.types[i] for i in gold["ids"])
    if kind == "abilities":
        return "；".join(ref.abilities[int(i)] + ("（隐藏）" if hidden else "（普通）") for i, hidden in gold["values"].items())
    if kind == "evolution":
        return "完整家族：" + "、".join(label(i) for i in gold["ids"]) + "；有向边：" + "、".join(ref.species[a]["name"] + "→" + ref.species[b]["name"] for a, b in gold["edges"])
    if kind == "team_weaknesses":
        return "队伍：" + "、".join(label(i) for i in gold["members"]) + "；弱点成员数：" + "；".join(f"{ref.types[int(i)]}={n}只" for i, n in gold["weakness_counts"].items())
    if kind == "defense":
        return "；".join(f"{ref.types[int(i)]}×{v:g}" for i, v in gold["values"].items())
    return "列序：" + "、".join(label(i) for i in gold["members"]) + "；" + "；".join(f"{ref.types[int(i)]}=[{','.join(f'{v:g}' for v in values)}]" for i, values in gold["values"].items())


def create(source: Path, output: Path, questions: Path, raw: Path):
    if output.exists() and any(output.iterdir()):
        raise ValueError("输出目录非空；拒绝覆盖题库或人工审核。")
    originals, old_manifest = load_questions(source)
    old_hashes = {p.name: digest(p) for p in source.iterdir() if p.is_file()}
    expected = [json.loads(line) for line in questions.read_text(encoding="utf-8").splitlines()]
    fields = {"id", "split", "category", "subtype", "group_id", "question", "query", "gold", "answer_gold"}
    if not all(set(row) == fields for row in expected):
        raise ValueError("公开题目字段不完整，无法校验执行和可见答案。")
    if len(expected) != 240 or [r["id"] for r in expected] != [r["id"] for r in originals]:
        raise ValueError("公开题目缺失、重复或顺序已变。")
    # These are the only four conditions deliberately replaced after v1.
    selected = {"L018", "L024", "L033", "L036"}
    ref = Reference(raw)
    assert ref.sources == old_manifest["source_files"]
    rows, changes = [], []
    for original, published in zip(originals, expected):
        row = copy.deepcopy(original)
        reasons = ["补齐逐题来源、统一任务范围并分离执行标准与可见答案标准。"]
        if row["id"] in selected:
            replacement = published
            assert original["split"] == "test" and original["subtype"] == "enumeration"
            for key in ("question", "query", "group_id"):
                row[key] = copy.deepcopy(replacement[key])
            reasons.append("替换已知开发/演示重合条件；新题条件在计算答案前固定，未运行被测系统挑题。")
        else:
            row["question"] = published["question"]
            if row["question"] != original["question"]:
                reasons.append("按审查建议明确题面要求或标准名称。")
        calculated = recompute(row, ref)
        if row["id"] not in selected and calculated != original["gold"]:
            raise ValueError(f"{row['id']} 与 v1 参考答案不一致。")
        row["gold"] = calculated
        row["answer_gold"], row["answer_rubric"] = answer_standard(calculated)
        row["sources"] = item_sources(row, ref)
        row.update(question_uid=f"benchmark-v2:{row['id']}", review_status="pending_human_review", revision=2,
                   authorship="AI-revised candidate; CSV-derived reference; pending real human review")
        if {k: row[k] for k in published} != published:
            raise ValueError(f"{row['id']} 与公开题面、划分或标准答案不一致。")
        rows.append(row)
        changes.append({"id": row["id"], "replaced_test_condition": row["id"] in selected, "reasons": reasons, "changed_fields": [k for k in sorted(set(row) | set(original)) if row.get(k) != original.get(k)], "before": original, "after": row})
    distribution = validate(rows)
    assert all((a["id"], a["split"], a["category"], a["subtype"]) == (b["id"], b["split"], b["category"], b["subtype"]) for a, b in zip(originals, rows))
    output.mkdir(parents=True, exist_ok=True)
    files = {}
    for split in ("dev", "test"):
        path = output / f"{split}.jsonl"
        part = [r for r in rows if r["split"] == split]
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in part), encoding="utf-8")
        files[path.name] = {"sha256": digest(path), "count": len(part)}
    (output / "protocol.json").write_text(json_text(PROTOCOL), encoding="utf-8")
    (output / "changes.jsonl").write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in changes), encoding="utf-8")
    (output / "retired_test_questions.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in originals if r["id"] in selected), encoding="utf-8")
    fields = ["id", "split", "category", "question", "gold", "answer_gold", "answer_rubric", "task_context", "execution_gold_readable", "answer_gold_readable", "sources", "approved", "reviewer", "reviewed_at_utc", "notes"]
    display_hashes = {}
    with (output / "human_review.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            cells = {k: row[k] for k in ("id", "split", "category", "question")} | {k: json.dumps(row[k], ensure_ascii=False) for k in ("gold", "answer_gold", "answer_rubric", "sources")} | {"task_context": TASK_CONTEXT, "execution_gold_readable": readable(row["gold"], ref), "answer_gold_readable": readable(row["answer_gold"], ref)}
            writer.writerow(cells)
            display_hashes[row["id"]] = hashlib.sha256(json.dumps({k: cells[k] for k in ("execution_gold_readable", "answer_gold_readable", "sources")}, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    lines = ["# 240题修订版：题面与可见答案标准", "", "状态：AI修订候选，待真实人工审核；本文件只供阅读，审核请填写human_review.csv。", "", "## 所有题共同前提", "", TASK_CONTEXT, ""]
    for row in sorted(rows, key=lambda r: r["id"]):
        lines += [f"## {row['id']} · {row['split']} · {row['subtype']}", "", row["question"], "", "标准答案：" + readable(row["answer_gold"], ref), "", "必须：" + "；".join(row["answer_rubric"]["required"]), "", "可选：" + ("；".join(row["answer_rubric"]["optional"]) or "无额外格式要求。"), ""]
    (output / "题库与标准答案.md").write_text("\n".join(lines), encoding="utf-8")
    manifest = {"schema_version": 2, "review_schema_version": 2, "dataset_status": "draft_pending_human_review", "created_at_utc": now(), "data_commit": COMMIT, "source_files": ref.sources, "files": files, "distribution": distribution,
                "protocol_file": "protocol.json", "protocol_sha256": digest(output / "protocol.json"), "review_display_sha256": display_hashes, "parent_version": source.name, "parent_files_sha256": old_hashes,
                "replaced_test_ids": sorted(selected), "question_text_changed": sum(c["before"]["question"] != c["after"]["question"] for c in changes),
                "execution_gold_changed_ids": [c["id"] for c in changes if c["before"]["gold"] != c["after"]["gold"]],
                "supporting_files_sha256": {name: digest(output / name) for name in ("changes.jsonl", "retired_test_questions.jsonl", "题库与标准答案.md")},
                "limitations": ["题库审核者可见测试内容，不是盲评或模板完全隔离。", "测试题和参考答案已公开，只适合作为复现或回归测试。", "尚未真实人工审核、开发模型预算试验或正式系统评测。"]}
    (output / "manifest.json").write_text(json_text(manifest), encoding="utf-8")
    assert {p.name: digest(p) for p in source.iterdir() if p.is_file()} == old_hashes, "原版被修改"
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "data/benchmarks/benchmark-v1")
    parser.add_argument("--output", type=Path, default=ROOT / "data/benchmarks/benchmark-v2")
    parser.add_argument("--questions", type=Path, default=ROOT / "research/rag/questions.jsonl")
    parser.add_argument("--raw", type=Path, default=ROOT / "data/raw" / COMMIT)
    args = parser.parse_args()
    manifest = create(args.source, args.output, args.questions, args.raw)
    print(json_text({"output": str(args.output), "distribution": manifest["distribution"], "question_text_changed": manifest["question_text_changed"], "gold_changes": manifest["execution_gold_changed_ids"]}))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
