"""从固定原始 CSV 独立计算参考答案；不导入应用引擎或应用数据库。"""

from __future__ import annotations

import csv
import copy
import hashlib
import json
import math
import random
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path


COMMIT = "2bf639e5572812a67d2b94903fdcb9d095f5aeb2"
SEED = 20261030
STAT_NAMES = {1: "hp", 2: "attack", 3: "defense", 4: "sp_attack", 5: "sp_defense", 6: "speed"}
STAT_LABELS = {"hp": "HP", "attack": "攻击", "defense": "防御", "sp_attack": "特攻", "sp_defense": "特防", "speed": "速度", "total": "总和"}
FILES = ("pokemon.csv", "pokemon_species.csv", "pokemon_species_names.csv", "pokemon_stats.csv",
         "pokemon_types.csv", "type_names.csv", "type_efficacy.csv", "pokemon_abilities.csv", "ability_names.csv")


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def json_text(value) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Reference:
    """参考实现只读取 CSV，使用独立的集合与算术计算。"""

    def __init__(self, raw: Path):
        records = json.loads((raw / "download_manifest.json").read_text(encoding="utf-8"))
        tables = {}
        self.sources = {}
        for filename in FILES:
            path = raw / filename
            actual = digest(path)
            if records[filename]["sha256"] != actual:
                raise ValueError(f"原始 CSV 校验失败：{filename}")
            self.sources[filename] = {"sha256": actual, "url": f"https://github.com/PokeAPI/pokeapi/blob/{COMMIT}/data/v2/csv/{filename}"}
            with path.open(encoding="utf-8-sig", newline="") as handle:
                tables[filename] = list(csv.DictReader(handle))
        names = {int(r["pokemon_species_id"]): r["name"] for r in tables["pokemon_species_names.csv"] if r["local_language_id"] == "12"}
        self.types = {int(r["type_id"]): r["name"] for r in tables["type_names.csv"] if r["local_language_id"] == "12" and int(r["type_id"]) <= 18}
        self.abilities = {}
        for language in ("9", "12"):
            self.abilities.update({int(r["ability_id"]): r["name"] for r in tables["ability_names.csv"] if r["local_language_id"] == language})
        defaults = {int(r["species_id"]): r for r in tables["pokemon.csv"] if r["is_default"] == "1"}
        stats, types, abilities = defaultdict(dict), defaultdict(list), defaultdict(dict)
        for r in tables["pokemon_stats.csv"]:
            stats[int(r["pokemon_id"])][STAT_NAMES[int(r["stat_id"])]] = int(r["base_stat"])
        for r in tables["pokemon_types.csv"]:
            if int(r["type_id"]) <= 18:
                types[int(r["pokemon_id"])].append(int(r["type_id"]))
        for r in tables["pokemon_abilities.csv"]:
            abilities[int(r["pokemon_id"])][int(r["ability_id"])] = bool(int(r["is_hidden"]))
        self.species = {}
        for r in tables["pokemon_species.csv"]:
            pid = int(r["id"])
            if pid > 1025 or int(r["generation_id"]) > 9:
                continue
            p = defaults[pid]
            form = int(p["id"])
            self.species[pid] = {"id": pid, "form_id": form, "name": names[pid], "name_en": r["identifier"],
                                 "generation": int(r["generation_id"]), "parent": int(r["evolves_from_species_id"] or 0),
                                 "height": int(p["height"]) / 10, "weight": int(p["weight"]) / 10,
                                 "legendary": bool(int(r["is_legendary"])), "mythical": bool(int(r["is_mythical"])),
                                 "stats": stats[form], "total": sum(stats[form].values()),
                                 "types": sorted(types[form]), "abilities": abilities[form]}
        self.factors = {(int(r["damage_type_id"]), int(r["target_type_id"])): int(r["damage_factor"]) / 100
                        for r in tables["type_efficacy.csv"] if int(r["damage_type_id"]) <= 18 and int(r["target_type_id"]) <= 18}
        if len(self.species) != 1025 or len(self.factors) != 324:
            raise ValueError("参考快照范围不符合 1025 物种、18×18 属性表约定。")

    def source(self, *files: str, selector: str) -> list[dict]:
        return [{"file": f, **self.sources[f], "row_selector": selector} for f in files]

    def defense(self, types: list[int]) -> dict[str, float]:
        return {str(attack): math.prod(self.factors[attack, target] for target in types) for attack in range(1, 19)}

    def family(self, pid: int) -> list[int]:
        # 参考实现用边集合闭包；不使用生产引擎的 NetworkX 遍历。
        family = {pid}
        edges = [(p["parent"], p["id"]) for p in self.species.values() if p["parent"] in self.species]
        while True:
            expanded = family | {a for a, b in edges if b in family} | {b for a, b in edges if a in family}
            if expanded == family:
                return sorted(family)
            family = expanded

    def select(self, condition: dict) -> tuple[list[int], int]:
        selected = []
        for p in self.species.values():
            ts = set(p["types"])
            if condition.get("all") and not set(condition["all"]) <= ts:
                continue
            if condition.get("any") and not set(condition["any"]) & ts:
                continue
            if set(condition.get("not", [])) & ts:
                continue
            if any(p[k] != condition[k] for k in ("generation", "legendary", "mythical") if k in condition):
                continue
            if "ability" in condition and condition["ability"] not in p["abilities"]:
                continue
            accepted = True
            for field, op, value in condition.get("stats", []):
                actual = p["total"] if field == "total" else p["stats"][field]
                accepted &= {">": actual > value, ">=": actual >= value, "<": actual < value, "<=": actual <= value, "=": actual == value}[op]
            if accepted:
                selected.append(p)
        field = condition.get("sort", "id")
        reverse = condition.get("descending", False)
        def value(p):
            x = p[field] if field in ("id", "total") else p["stats"][field]
            return (-x if reverse else x, p["id"])
        selected.sort(key=value)
        return [p["id"] for p in selected[:condition.get("top", len(selected))]], len(selected)


def build_questions(ref: Reference) -> list[dict]:
    rng = random.Random(SEED)
    rows = []

    def add(category, subtype, split, question, query, gold, sources, group=None):
        canonical = json.dumps(query, sort_keys=True, ensure_ascii=False)
        prefix = {"fact": "F", "relation": "L", "rule": "T"}[category]
        rows.append({"id": f"{prefix}{sum(r['category'] == category for r in rows)+1:03d}",
                     "category": category, "subtype": subtype, "split": split,
                     "group_id": group or hashlib.sha256(canonical.encode()).hexdigest()[:20],
                     "question": question, "query": query, "gold": gold, "sources": sources,
                     "review_status": "pending_human_review", "authorship": "AI-authored; CSV-derived independent reference"})

    # 同一实体的两种事实问法绑定到同一划分。
    popular = [25, 6, 133, 150, 151, 197, 248, 260, 282, 384, 445, 448, 479, 635, 658, 700, 778, 887, 906, 1000]
    candidates = [pid for pid in ref.species if pid not in popular]
    rng.shuffle(candidates)
    fact_ids = popular + candidates[:20]
    rng.shuffle(fact_ids)
    for index, pid in enumerate(fact_ids):
        p = ref.species[pid]
        split = "dev" if index < 10 else "test"
        group = f"fact-entity-{pid}"
        full = index % 2 == 0
        values = {**p["stats"], "total": p["total"]} if full else {"total": p["total"]}
        subtype = "all_stats" if full else "stat_total"
        add("fact", subtype, split, f"{p['name']}的{'种族值' if full else '种族值总和'}是多少？",
            {"kind": "fact", "pokemon_id": pid, "fields": list(values)}, {"kind": "numbers", "values": values},
            ref.source("pokemon.csv", "pokemon_stats.csv", selector=f"default species_id={pid}; pokemon_id={p['form_id']}; stat_id=1..6"), group)
        kind = ("body", "types", "generation")[index % 3]
        if kind == "body":
            text, gold = "身高和体重是多少", {"kind": "numbers", "values": {k: p[k] for k in ("height", "weight")}}
        elif kind == "types":
            text, gold = "属性是什么", {"kind": "types", "ids": p["types"]}
        else:
            text, gold = "首次登场世代是什么", {"kind": "numbers", "values": {"generation": p["generation"]}}
        add("fact", kind, split, f"{p['name']}的{text}？", {"kind": kind, "pokemon_id": pid}, gold,
            ref.source("pokemon.csv", "pokemon_species.csv", "pokemon_types.csv", selector=f"species_id={pid}; default pokemon_id={p['form_id']}"), group)

    conditions = []
    for generation, type_id in [(1, 10), (1, 11), (1, 12), (2, 13), (2, 8), (3, 10), (3, 11), (3, 16), (4, 8), (4, 14), (5, 17), (6, 18), (7, 7), (8, 9), (9, 12)]:
        conditions.append((f"第{generation}世代所有{ref.types[type_id]}系宝可梦有哪些？", {"generation": generation, "all": [type_id]}))
    for pair in [(10, 3), (11, 5), (12, 4), (9, 14), (17, 16), (7, 3), (18, 14)]:
        conditions.append((f"列出所有同时是{ref.types[pair[0]]}系和{ref.types[pair[1]]}系的宝可梦", {"all": sorted(pair)}))
    for generation, pair in [(1, (10, 11)), (2, (12, 13)), (3, (14, 17)), (4, (8, 18)), (9, (9, 16))]:
        conditions.append((f"第{generation}世代有哪些{ref.types[pair[0]]}系或{ref.types[pair[1]]}系宝可梦？", {"generation": generation, "any": sorted(pair)}))
    for first, excluded in [(10, 3), (11, 5), (12, 4), (7, 3)]:
        conditions.append((f"列出所有{ref.types[first]}系且非{ref.types[excluded]}系宝可梦", {"all": [first], "not": [excluded]}))
    conditions.extend([
        ("第三世代水系且种族值超过600的宝可梦有哪些？", {"generation": 3, "all": [11], "stats": [["total", ">", 600]]}),
        ("第一世代速度至少100的宝可梦有哪些？", {"generation": 1, "stats": [["speed", ">=", 100]]}),
        ("第九世代攻击至少120且速度不超过80的宝可梦有哪些？", {"generation": 9, "stats": [["attack", ">=", 120], ["speed", "<=", 80]]}),
        ("第一世代按种族值总和降序列出前5只宝可梦", {"generation": 1, "sort": "total", "descending": True, "top": 5}),
        ("所有传说宝可梦有哪些？", {"legendary": True}),
        ("所有幻之宝可梦有哪些？", {"mythical": True}),
        ("第九世代非传说且非幻的宝可梦有哪些？", {"generation": 9, "legendary": False, "mythical": False}),
        ("特性是静电的宝可梦有哪些？", {"ability": 9}),
        ("特性是漂浮的宝可梦有哪些？", {"ability": 26}),
    ])
    if len(conditions) != 40:
        raise AssertionError("枚举模板数量错误")
    rng.shuffle(conditions)
    for index, (text, condition) in enumerate(conditions):
        ids, matched = ref.select(condition)
        add("relation", "enumeration", "dev" if index < 10 else "test", text,
            {"kind": "enumeration", "condition": condition},
            {"kind": "entities", "ids": ids, "matched_count": matched, "ordered": "top" in condition},
            ref.source("pokemon.csv", "pokemon_species.csv", "pokemon_types.csv", "pokemon_stats.csv", "pokemon_abilities.csv", selector=json.dumps(condition, ensure_ascii=False)))

    families = {}
    for pid in ref.species:
        family = tuple(ref.family(pid))
        if len(family) > 1:
            families[family] = family
    families = list(families)
    rng.shuffle(families)
    for index, family in enumerate(families[:20]):
        pid = rng.choice(family)
        edges = [[ref.species[x]["parent"], x] for x in family if ref.species[x]["parent"] in family]
        add("relation", "evolution", "dev" if index < 5 else "test", f"{ref.species[pid]['name']}的进化链有哪些？",
            {"kind": "evolution", "pokemon_id": pid}, {"kind": "evolution", "ids": list(family), "edges": edges},
            ref.source("pokemon_species.csv", selector=f"evolution connected component={list(family)}"), f"evolution-family-{min(family)}")
    ability_ids = [pid for pid in ref.species if pid not in fact_ids]
    rng.shuffle(ability_ids)
    for index, pid in enumerate(ability_ids[:20]):
        p = ref.species[pid]
        add("relation", "abilities", "dev" if index < 5 else "test", f"{p['name']}有哪些特性？",
            {"kind": "abilities", "pokemon_id": pid}, {"kind": "abilities", "values": {str(k): v for k, v in p["abilities"].items()}},
            ref.source("pokemon.csv", "pokemon_abilities.csv", "ability_names.csv", selector=f"default pokemon_id={p['form_id']}; include hidden ability"))

    # 防御组合与实体防御问题使用不相交的属性组合，避免同义题跨划分。
    pairs = [(a, b) for a in range(1, 19) for b in range(a + 1, 19)]
    rng.shuffle(pairs)
    selected_pairs = [(5, 11)] + [p for p in pairs if p != (5, 11)][:39]
    for index, pair in enumerate(selected_pairs):
        names = "+".join(ref.types[x] for x in pair)
        text = (f"{names}有哪些弱点、抗性和免疫？" if index % 2 else f"分析{names}组合的防御倍率")
        add("rule", "dual_type", "dev" if index < 10 else "test", text, {"kind": "defense", "types": list(pair)},
            {"kind": "defense", "values": ref.defense(list(pair))}, ref.source("type_efficacy.csv", selector=f"target_type_id in {pair}; damage_type_id=1..18"), f"defense-types-{pair[0]}-{pair[1]}")
    by_types = {}
    for pid, p in ref.species.items():
        if tuple(p["types"]) not in selected_pairs:
            by_types.setdefault(tuple(p["types"]), pid)
    entity_types = list(by_types)
    rng.shuffle(entity_types)
    for index, ts in enumerate(entity_types[:20]):
        pid = by_types[ts]
        add("rule", "entity_defense", "dev" if index < 5 else "test", f"{ref.species[pid]['name']}有哪些弱点、抗性和免疫？",
            {"kind": "entity_defense", "pokemon_id": pid}, {"kind": "defense", "values": ref.defense(list(ts))},
            ref.source("pokemon.csv", "pokemon_types.csv", "type_efficacy.csv", selector=f"default species_id={pid}; attacks=1..18"), "defense-types-" + "-".join(map(str, ts)))
    teams = set()
    while len(teams) < 20:
        teams.add(tuple(sorted(rng.sample(list(ref.species), rng.choice([2, 3, 4, 6])))))
    for index, members in enumerate(sorted(teams)):
        matrix = {str(t): [ref.defense(ref.species[pid]["types"])[str(t)] for pid in members] for t in range(1, 19)}
        add("rule", "team", "dev" if index < 5 else "test", "分析" + "、".join(ref.species[pid]["name"] for pid in members) + "这支队伍的防御弱点",
            {"kind": "team", "members": list(members)}, {"kind": "team", "members": list(members), "values": matrix},
            ref.source("pokemon.csv", "pokemon_types.csv", "type_efficacy.csv", selector=f"default species_id in {members}; attacks=1..18"))
    validate(rows)
    return rows


def validate(rows: list[dict]) -> dict:
    if len(rows) != 240:
        raise ValueError("题目数量必须为 240。")
    if len({r["id"] for r in rows}) != len(rows) or len({r["question"] for r in rows}) != len(rows):
        raise ValueError("存在重复题号或完全相同的问题。")
    groups = defaultdict(set)
    semantics = defaultdict(set)
    for row in rows:
        groups[row["group_id"]].add(row["split"])
        semantics[json.dumps(row["query"], sort_keys=True)].add(row["split"])
        if not row["sources"] or not row["gold"]:
            raise ValueError("缺少参考答案或来源。")
    if any(len(s) > 1 for s in (*groups.values(), *semantics.values())):
        raise ValueError("同组或同一语义条件泄漏到开发和测试划分。")
    distribution = Counter((r["category"], r["split"]) for r in rows)
    expected = {(category, split): n for category in ("fact", "relation", "rule") for split, n in (("dev", 20), ("test", 60))}
    if dict(distribution) != expected:
        raise ValueError(f"类别划分错误：{distribution}")
    enums = Counter(r["split"] for r in rows if r["subtype"] == "enumeration")
    if enums != {"dev": 10, "test": 30}:
        raise ValueError("枚举子集必须为开发 10、测试 30。")
    return {"total": len(rows), "categories": dict(Counter(r["category"] for r in rows)),
            "splits": dict(Counter(r["split"] for r in rows)), "enumeration": dict(enums),
            "groups": len(groups), "cross_split_group_overlap": 0}


def set_metrics(expected, predicted) -> dict:
    expected, predicted = set(expected), set(predicted)
    overlap = len(expected & predicted)
    precision = overlap / len(predicted) if predicted else float(not expected)
    recall = overlap / len(expected) if expected else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1, "exact_match": expected == predicted,
            "missing": sorted(expected - predicted), "extra": sorted(predicted - expected)}


def score_answer(row: dict, response: dict, ref: Reference) -> dict:
    """优先核对实际结构化输出；不把 R0 的检索卡片当作最终答案。"""
    if response.get("intent") == "clarification":
        failure = {"correct": False, "failure_class": "clarification", "needs_manual_review": False}
        if row["gold"]["kind"] == "entities":
            failure.update(precision=0.0, recall=0.0, f1=0.0, exact_match=False,
                           count_error=row["gold"]["matched_count"], missing=row["gold"]["ids"], extra=[])
        return failure
    if response.get("intent") == "text" and response.get("engine") != "llm":
        return {"correct": None, "failure_class": "generation_not_enabled", "needs_manual_review": False}
    gold = row["gold"]
    kind = gold["kind"]
    answer = response.get("answer", "").split("\n\n模型解读：", 1)[0]
    if not answer:
        return {"correct": False, "failure_class": "empty_answer", "needs_manual_review": False}
    # 自由文本的名单、图路径和矩阵不做冒进的字符串评分，交人工核验。
    expected_intent = {"entities": "enumeration", "evolution": "evolution", "defense": "defense", "team": "team"}.get(kind)
    if expected_intent and response.get("intent") != expected_intent:
        return {"correct": None, "failure_class": "unstructured_answer_requires_review", "needs_manual_review": True}
    details = {}
    if kind == "entities":
        ids = [p["id"] for p in response.get("pokemon", [])]
        details.update(set_metrics(gold["ids"], ids))
        details["count_error"] = abs(response.get("total", -1) - gold["matched_count"])
        details["duplicate_count"] = len(ids) - len(set(ids))
        details["order_correct"] = ids == gold["ids"] if gold.get("ordered") else None
        correct = details["exact_match"] and not details["count_error"] and not details["duplicate_count"] and details["order_correct"] is not False
    elif kind == "evolution":
        details.update(set_metrics(gold["ids"], [p["id"] for p in response.get("pokemon", [])]))
        predicted_edges = []
        for a, b in re.findall(r"([^\n→]+)\s*→\s*([^\n（(]+)", answer):
            lookup = {p["name"]: pid for pid, p in ref.species.items()}
            if a.strip() in lookup and b.strip() in lookup:
                predicted_edges.append((lookup[a.strip()], lookup[b.strip()]))
        details["edges"] = set_metrics([tuple(x) for x in gold["edges"]], predicted_edges)
        correct = details["exact_match"] and details["edges"]["exact_match"]
    elif kind == "defense":
        predicted = {str(x["type_id"]): x["multiplier"] for x in response.get("defense", [])}
        details["predicted"] = predicted
        correct = predicted == gold["values"]
    elif kind == "team":
        team = response.get("team", {})
        members = [p["id"] for p in team.get("members", [])]
        predicted = {str(x["type_id"]): x["multipliers"] for x in team.get("matchups", [])}
        counts = all(x.get("weak_count") == sum(v > 1 for v in x["multipliers"]) and x.get("immune_count") == x["multipliers"].count(0) and x.get("resist_count") == sum(0 < v < 1 for v in x["multipliers"]) for x in team.get("matchups", []))
        correct = members == gold["members"] and predicted == gold["values"] and counts
        details.update(members_correct=members == gold["members"], counts_correct=counts, predicted=predicted)
    elif kind == "numbers":
        # 只去除成对的 Markdown 强调符，保留数值、单位及潜在矛盾。
        numeric_text = re.sub(r"(\*\*|__)(.+?)\1", r"\2", answer)
        patterns = {"hp": r"\bHP\s*[:：为是]?\s*(\d+(?:\.\d+)?)", "attack": r"(?<!特)攻击\s*[:：为是]?\s*(\d+(?:\.\d+)?)",
                    "defense": r"(?<!特)防御\s*[:：为是]?\s*(\d+(?:\.\d+)?)", "sp_attack": r"特攻\s*[:：为是]?\s*(\d+(?:\.\d+)?)",
                    "sp_defense": r"特防\s*[:：为是]?\s*(\d+(?:\.\d+)?)", "speed": r"速度\s*[:：为是]?\s*(\d+(?:\.\d+)?)",
                    "total": r"(?:种族值总和|总种族值|总和|总计)\s*[:：为是]?\s*(\d+(?:\.\d+)?)", "height": r"身高\s*[:：为是]?\s*(\d+(?:\.\d+)?)\s*(?:m\b|米)",
                    "weight": r"体重\s*[:：为是]?\s*(\d+(?:\.\d+)?)\s*(?:kg\b|千克|公斤)", "generation": r"第\s*([1-9一二三四五六七八九])\s*世代"}
        predictions = {}
        for field in gold["values"]:
            matches = re.findall(patterns[field], numeric_text, re.I)
            values = {float("一二三四五六七八九".index(x) + 1) if x in "一二三四五六七八九" else float(x) for x in matches}
            if len(values) != 1:
                return {"correct": None, "failure_class": "ambiguous_numeric_extraction", "needs_manual_review": True, "field": field}
            predictions[field] = values.pop()
        correct = predictions == gold["values"]
        details["predicted"] = predictions
    elif kind == "types":
        match = re.search(r"属性\s*[:：]\s*([^\n。；;]+)", answer)
        if not match:
            return {"correct": None, "failure_class": "unstructured_types_requires_review", "needs_manual_review": True}
        predicted = [tid for tid, name in ref.types.items() if name in match.group(1)]
        details.update(set_metrics(gold["ids"], predicted))
        correct = details["exact_match"]
    elif kind == "abilities":
        match = re.search(r"特性\s*[:：]\s*([^\n。；;]+)", answer)
        if not match:
            return {"correct": None, "failure_class": "unstructured_abilities_requires_review", "needs_manual_review": True}
        text = match.group(1)
        names = {name: aid for aid, name in ref.abilities.items()}
        predicted = {}
        for token in re.split(r"[、,，/]+", text):
            name = re.sub(r"[（(]隐藏(?:特性)?[）)]", "", token).strip()
            if name not in names:
                return {"correct": None, "failure_class": "unstructured_abilities_requires_review", "needs_manual_review": True}
            predicted[str(names[name])] = bool(re.search(r"[（(]隐藏", token))
        details["predicted"] = predicted
        correct = predicted == gold["values"]
    else:
        raise ValueError(f"不支持的参考答案种类：{kind}")
    return {"correct": bool(correct), "failure_class": None if correct else "answer_mismatch", "needs_manual_review": False, **details}


def load_protocol(directory: Path, manifest: dict) -> dict:
    """v2 的统一任务说明是审核对象；不能在封存后静默替换。"""
    if manifest.get("schema_version", 1) != 2:
        return {}
    if manifest.get("review_schema_version") != 2 or manifest.get("protocol_file") != "protocol.json":
        raise ValueError("v2 缺少有效的审核版本或统一协议文件声明。")
    path = directory / "protocol.json"
    if not path.is_file() or digest(path) != manifest.get("protocol_sha256"):
        raise ValueError("统一评测协议哈希不匹配。")
    protocol = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(protocol, dict) or not isinstance(protocol.get("task_context"), str) or not protocol["task_context"].strip():
        raise ValueError("统一评测协议缺少 task_context。")
    return protocol


def validated_question_reviews(directory: Path, rows: list[dict], manifest: dict, *, check_sealed: bool = False) -> list[dict]:
    """校验实际填写的逐题审核，不推断审核人身份或替空白项批准。"""
    protocol = load_protocol(directory, manifest)
    review_path = directory / "human_review.csv"
    if check_sealed and (not review_path.is_file() or digest(review_path) != manifest.get("review_sha256")):
        raise ValueError("人工审核记录哈希不匹配。")
    with review_path.open(encoding="utf-8-sig", newline="") as handle:
        reviews = list(csv.DictReader(handle))
    lookup = {row["id"]: row for row in rows}
    if len(reviews) != len(rows) or len({r.get("id") for r in reviews}) != len(reviews) or {r.get("id") for r in reviews} != set(lookup):
        raise ValueError("审核表题号缺失、重复或多余。")
    display_hashes = manifest.get("review_display_sha256")
    if "review_display_sha256" in manifest and (not isinstance(display_hashes, dict) or set(display_hashes) != set(lookup)):
        raise ValueError("审核可读列哈希的题号缺失、重复或多余。")
    for review in reviews:
        row = lookup[review["id"]]
        if (review.get("approved") or "").strip().lower() not in ("yes", "true", "1") or not (review.get("reviewer") or "").strip() or not (review.get("reviewed_at_utc") or "").strip():
            raise ValueError(f"{row['id']} 尚未完成署名和日期审核。")
        for field in ("split", "category", "question"):
            if review.get(field) != row[field]:
                raise ValueError(f"{row['id']} 审核 {field} 与题库不一致。")
        for field in (("gold", "answer_gold", "answer_rubric") if protocol else ("gold",)):
            try:
                value = json.loads(review.get(field, ""))
            except (ValueError, TypeError) as exc:
                raise ValueError(f"{row['id']} 审核 {field} 不是有效 JSON。") from exc
            if value != row[field]:
                raise ValueError(f"{row['id']} 审核 {field} 与题库不一致。")
        if protocol and review.get("task_context") != protocol["task_context"]:
            raise ValueError(f"{row['id']} 审核 task_context 与统一协议不一致。")
        if display_hashes is not None:
            display = {key: review.get(key) for key in ("execution_gold_readable", "answer_gold_readable", "sources")}
            if any(not isinstance(value, str) for value in display.values()) or hashlib.sha256(json.dumps(display, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest() != display_hashes[row["id"]]:
                raise ValueError(f"{row['id']} 审核可读答案或来源列与记录的哈希不一致。")
        try:
            timestamp = datetime.fromisoformat(review["reviewed_at_utc"].replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"{row['id']} 审核时间不是有效的 UTC ISO 时间。") from exc
        if timestamp.utcoffset() is None or timestamp.utcoffset().total_seconds() != 0:
            raise ValueError(f"{row['id']} 审核时间必须是带时区的 UTC ISO 时间。")
        if check_sealed and (row.get("review_status") != "human_approved" or row.get("reviewer") != review["reviewer"] or row.get("reviewed_at_utc") != review["reviewed_at_utc"]):
            raise ValueError(f"{row['id']} 封存签署信息与实际审核表不一致。")
        if check_sealed and protocol and row.get("reviewed_protocol_sha256") != manifest["protocol_sha256"]:
            raise ValueError(f"{row['id']} 已审核协议版本与当前协议不一致。")
    return reviews


def load_questions(directory: Path) -> tuple[list[dict], dict]:
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    rows = []
    for split in ("dev", "test"):
        path = directory / f"{split}.jsonl"
        if digest(path) != manifest["files"][path.name]["sha256"]:
            raise ValueError(f"题库封存哈希不匹配：{path.name}")
        part = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if len(part) != manifest["files"][path.name]["count"] or any(row["split"] != split for row in part):
            raise ValueError(f"题库文件数量或划分不匹配：{path.name}")
        rows.extend(part)
    validate(rows)
    if manifest.get("schema_version", 1) == 2:
        load_protocol(directory, manifest)
        uids = set()
        for row in rows:
            uid = row.get("question_uid")
            if not isinstance(uid, str) or not uid.endswith(":" + row["id"]) or uid in uids:
                raise ValueError("v2 question_uid 缺失、重复或与题号不一致。")
            uids.add(uid)
            if any(not isinstance(row.get(field), dict) or not row[field] for field in ("answer_gold", "answer_rubric")):
                raise ValueError(f"{row['id']} 缺少最终答案标准或评分口径。")
        if manifest["dataset_status"] == "human_reviewed_sealed":
            validated_question_reviews(directory, rows, manifest, check_sealed=True)
        elif manifest["dataset_status"] == "ai_reviewed_sealed":
            from .ai_review import validate_ai_question_reviews
            validate_ai_question_reviews(directory, rows, manifest)
    return rows, manifest


def apply_human_review(records: list[dict], reviews: list[dict]) -> tuple[list[dict], dict]:
    """只汇总真实填写的审核项，保留原始自动结果以供审计。"""
    result = copy.deepcopy(records)
    lookup = {(r["id"], r["mode"]): r for r in reviews}
    keys = {(r["id"], r["mode"]) for r in records}
    if len(lookup) != len(reviews) or set(lookup) != keys:
        raise ValueError("答案审核表题号和模式存在缺失、重复或多余。")
    counts = defaultdict(lambda: {"reviewed_answers": 0, "citation_reviewed_answers": 0, "supported_claims": 0, "total_checkable_claims": 0})
    for record in result:
        review = lookup[record["id"], record["mode"]]
        if review["question"] != record["question"] or review["answer"] != record["response"].get("answer", ""):
            raise ValueError("审核问题或回答与原始响应不一致。")
        if record.get("gold") != json.loads(review["gold"]):
            raise ValueError("审核表参考答案与原始记录不一致。")
        manual = review.get("manual_correct", "").strip().lower()
        supported, total = review.get("supported_claims", "").strip(), review.get("total_checkable_claims", "").strip()
        entity_ids = review.get("predicted_entity_ids", "").strip()
        matched_count = review.get("predicted_matched_count", "").strip()
        if any((manual, supported, total, entity_ids, matched_count)) and not review.get("reviewer", "").strip():
            raise ValueError("填写评分或引用支持数量必须同时填写真实审核人。")
        if manual:
            if manual not in ("true", "false", "yes", "no", "1", "0"):
                raise ValueError("manual_correct 只接受 true/false、yes/no 或 1/0。")
            record["automatic_score"] = copy.deepcopy(record["score"])
            record["score"].update(correct=manual in ("true", "yes", "1"), needs_manual_review=False,
                                    failure_class=None if manual in ("true", "yes", "1") else "human_answer_mismatch")
            record["manual_review"] = {"reviewer": review["reviewer"], "notes": review.get("notes", "")}
            counts[record["mode"]]["reviewed_answers"] += 1
        if entity_ids:
            gold = record["gold"]
            if gold["kind"] != "entities" or not matched_count:
                raise ValueError("实体 ID 标注只用于枚举题，且必须同时填写回答中的总匹配数量。")
            predicted = json.loads(entity_ids)
            if not isinstance(predicted, list) or any(type(i) is not int or not 1 <= i <= 1025 for i in predicted):
                raise ValueError("predicted_entity_ids 必须是 JSON 整数数组，编号范围 1–1025。")
            count = int(matched_count)
            if count < 0:
                raise ValueError("匹配数量不得小于零。")
            metrics = set_metrics(gold["ids"], predicted)
            metrics.update(count_error=abs(count - gold["matched_count"]), duplicate_count=len(predicted) - len(set(predicted)),
                           order_correct=predicted == gold["ids"] if gold.get("ordered") else None)
            record["score"].update(metrics)
            computed = metrics["exact_match"] and not metrics["count_error"] and not metrics["duplicate_count"] and metrics["order_correct"] is not False
            if manual and computed != record["score"]["correct"]:
                raise ValueError("人工完整正确性判定与填写的实体 ID／数量不一致。")
        if bool(supported) != bool(total):
            raise ValueError("引用支持数和可核查声明总数必须同时填写。")
        if supported and total:
            supported_n, total_n = int(supported), int(total)
            if not 0 <= supported_n <= total_n:
                raise ValueError("引用数量必须满足 0 ≤ 被支持声明数 ≤ 可核查声明总数。")
            counts[record["mode"]]["citation_reviewed_answers"] += 1
            counts[record["mode"]]["supported_claims"] += supported_n
            counts[record["mode"]]["total_checkable_claims"] += total_n
    for mode, count in counts.items():
        count["citation_support_rate"] = count["supported_claims"] / count["total_checkable_claims"] if count["total_checkable_claims"] else None
        count["citation_review_coverage"] = count["citation_reviewed_answers"] / sum(r["mode"] == mode for r in records)
    return result, dict(counts)
