"""执行开发集或已审核封存测试集；默认完全禁用外部语言模型调用。"""

from __future__ import annotations

import argparse
import csv
import json
import importlib.metadata
import math
import os
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.rag.benchmark import COMMIT, Reference, apply_human_review, digest, json_text, load_protocol, load_questions, now, score_answer
from research.rag import scoring_v2


def protocol_explainer(explain, protocol):
    """对所有模式使用同一任务前提；不传入题目query或参考答案。"""
    def wrapped(question, evidence, authoritative=None):
        return explain(question, evidence, authoritative, task_context=protocol["task_context"], max_tokens=protocol["generation"]["max_tokens"])
    return wrapped


def execution_score(score):
    return score.get("execution", score)


def read_model_calls(path: Path, offset: int = 0):
    """用字节位置将原始调用日志绑定到当前题目，不复制密钥或提示内容。"""
    if not path.is_file():
        return []
    calls = []
    with path.open("rb") as handle:
        handle.seek(offset)
        while line := handle.readline():
            call = json.loads(line)
            response = call.get("response", {})
            calls.append({"audit_byte_offset": offset, "request_sha256": call["request_sha256"],
                          "cached": call.get("cached", False), "latency_seconds": call.get("latency_seconds"),
                          "failure_class": call.get("failure_class"), "model": response.get("model"),
                          "finish_reasons": [c.get("finish_reason", "unknown") for c in response.get("choices", [])],
                          "usage": response.get("usage", {})})
            offset = handle.tell()
    return calls


def model_diagnostics(calls):
    fresh = [c for c in calls if not c["cached"]]
    usage = Counter()
    for call in fresh:
        usage.update({k: v for k, v in call["usage"].items() if type(v) is int})
    times = [c["latency_seconds"] for c in fresh if c.get("latency_seconds") is not None]
    return {"logged_calls": len(calls), "network_calls": len(fresh),
            "cached_calls": len(calls) - len(fresh),
            "network_failure_classes": dict(Counter(c["failure_class"] for c in fresh if c.get("failure_class"))),
            "finish_reason_counts": dict(Counter(reason for c in calls for reason in c["finish_reasons"])),
            "network_latency_seconds_median": statistics.median(times) if times else None,
            "network_response_usage": dict(usage),
            "note": "用量仅累计实际网络响应，不重复累计本地缓存；不是账单金额。缓存与固定执行顺序使整体耗时不能用于模式速度排名。"}


def review_fields(v2=False):
    if v2:
        return ["id", "mode", "question", "answer", "gold", "answer_gold", "answer_rubric", "task_context", "evidence", "execution_correct", "answer_correct", "supported_claims", "total_checkable_claims", "reviewer", "reviewed_at_utc", "notes"]
    return ["id", "mode", "question", "answer", "gold", "evidence", "automatic_correct", "manual_correct", "predicted_entity_ids", "predicted_matched_count", "supported_claims", "total_checkable_claims", "reviewer", "notes"]


def review_row(record):
    row = {k: record[k] for k in ("id", "mode", "question")}
    row.update(answer=record["response"].get("answer", ""), gold=json.dumps(record["gold"], ensure_ascii=False), evidence=json.dumps(record["response"].get("evidence", []), ensure_ascii=False))
    if "answer_gold" in record:
        row.update({k: json.dumps(record[k], ensure_ascii=False) for k in ("answer_gold", "answer_rubric")})
        row.update(task_context=record["task_context"], execution_correct=record["score"]["execution"]["correct"])
    else:
        row["automatic_correct"] = record["score"]["correct"]
    return row


def load_llm_config(path: Path, enabled: bool) -> None:
    """仅显式启用模型时，将本机非空配置覆盖当前进程环境。"""
    if not enabled or not path.is_file():
        return
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    for name in ("POKE_LLM_BASE_URL", "POKE_LLM_MODEL", "POKE_LLM_API_KEY"):
        value = config.get(name)
        if isinstance(value, str) and value.strip():
            os.environ[name] = value.strip()


def summarize(records):
    if records and "execution" in records[0]["score"]:
        groups = scoring_v2.summarize(records)
        internal = summarize([{**r, "score": r["score"]["execution"]} for r in records])
        for mode, group in groups.items():
            group["execution_metrics"] = internal[mode]
            current = [r for r in records if r["mode"] == mode]
            group["model_diagnostics"] = model_diagnostics([c for r in current for c in r.get("model_calls", [])])
            group["execution_basis_note"] = "R0为生成文本的有限字段抽取；R1/R2为结构化字段或程序段检查，不能直接作为统一问答准确率比较。"
        return groups
    groups = {}
    for mode in sorted({r["mode"] for r in records}):
        current = [r for r in records if r["mode"] == mode]
        scores = [r["score"] for r in current]
        resolved = [s for s in scores if s["correct"] is not None]
        n = len(current)
        groups[mode] = {"attempted": n, "automatically_scored": len(resolved), "correct_auto": sum(s["correct"] for s in resolved),
                        "auto_scored_accuracy": sum(s["correct"] for s in resolved) / len(resolved) if resolved else None,
                        "scoring_coverage": len(resolved) / n if n else None,
                        "unresolved": n - len(resolved),
                        "model_failures": sum(bool(s.get("model_failure")) for s in scores),
                        "latency_ms_median": statistics.median(r["elapsed_ms"] for r in current) if current else None,
                        "latency_ms_p95": sorted(r["elapsed_ms"] for r in current)[max(0, math.ceil(.95 * n) - 1)] if n else None,
                        "failure_classes": dict(Counter(s["failure_class"] for s in scores if s.get("failure_class"))),
                        "citation_support_rate": None,
                        "citation_support_note": "Evidence existence is not citation support; complete the claim-level review CSV.",
                        "category_results": {}}
        for category in ("fact", "relation", "rule"):
            part = [r for r in current if r["category"] == category]
            auto = [r for r in part if r["score"]["correct"] is not None]
            groups[mode]["category_results"][category] = {"total": len(part), "auto_scored": len(auto), "correct": sum(r["score"]["correct"] for r in auto),
                                                           "accuracy": sum(r["score"]["correct"] for r in auto) / len(auto) if auto else None}
        enumerations = [r["score"] for r in current if r["subtype"] == "enumeration" and "f1" in r["score"]]
        groups[mode]["enumeration_metrics"] = {"scored": len(enumerations), **{key: statistics.mean(x[key] for x in enumerations) if enumerations else None for key in ("precision", "recall", "f1", "exact_match", "count_error")}}
    return groups


def review_summary(directory: Path):
    run = json.loads((directory / "run.json").read_text(encoding="utf-8"))
    if run.get("status") != "completed" or digest(directory / "responses.jsonl") != run.get("responses_sha256"):
        raise ValueError("原始执行未完成或响应文件哈希不匹配。")
    records = [json.loads(line) for line in (directory / "responses.jsonl").read_text(encoding="utf-8").splitlines()]
    review_path = directory / "answer_and_citation_review.csv"
    if run.get("scoring_version") == 2:
        with review_path.open(encoding="utf-8-sig", newline="") as handle:
            reviewed, _ = scoring_v2.apply_reviews(records, list(csv.DictReader(handle)))
        output = {"created_at_utc": now(), "review_sha256": digest(review_path), "responses_sha256": run["responses_sha256"], "run_claim": run["claim"], "scoring_version": 2, "results": summarize(reviewed), "note": "内部执行与最终可见答案分别报告；最终答案未全量审核时准确率为空。"}
        path = directory / ("reviewed_summary_" + now().replace(":", "").replace(".", "_") + ".json")
        path.write_text(json_text(output), encoding="utf-8")
        print(path)
        return
    with review_path.open(encoding="utf-8-sig", newline="") as handle:
        reviewed, citation_counts = apply_human_review(records, list(csv.DictReader(handle)))
    output = {"created_at_utc": now(), "review_sha256": digest(review_path), "responses_sha256": run["responses_sha256"],
              "run_claim": run["claim"], "results": summarize(reviewed), "human_review": citation_counts,
              "note": "仅汇总已填写的审核项；正式比较须覆盖全部目标问题。自动分数和原始响应保留不变。"}
    for mode, summary in output["results"].items():
        if mode in citation_counts:
            summary["citation_support_rate"] = citation_counts[mode]["citation_support_rate"]
            summary["citation_support_note"] = "按人工审核的声明计数汇总；同时报告 citation_review_coverage。"
        summary["scored_accuracy"] = summary.pop("auto_scored_accuracy")
        summary["scored_answers"] = summary.pop("automatically_scored")
        summary["correct_answers"] = summary.pop("correct_auto")
    path = directory / ("reviewed_summary_" + now().replace(":", "").replace(".", "_") + ".json")
    path.write_text(json_text(output), encoding="utf-8")
    print(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", type=Path, default=ROOT / "data/benchmarks/benchmark-v2")
    parser.add_argument("--db", type=Path, default=ROOT / "data/pokedex.sqlite")
    parser.add_argument("--raw", type=Path, default=ROOT / "data/raw" / COMMIT)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--split", choices=("dev", "test"), default="dev")
    parser.add_argument("--allow-test", action="store_true", help="显式允许使用已审核封存测试集")
    parser.add_argument("--allow-ai-reviewed-test", action="store_true", help="用户接受AI审查规程时显式允许AI封存测试；不代表人工审核")
    parser.add_argument("--llm", action="store_true", help="显式启用本机配置或环境变量所配置模型，可能消耗现有额度")
    parser.add_argument("--modes", nargs="+", choices=("R0", "R1", "R2"), default=["R0", "R1", "R2"])
    parser.add_argument("--limit", type=int, default=None, help="仅开发集调试可限制题目数")
    parser.add_argument("--review-only", action="store_true", help="只汇总 output 目录已有回答和人工审核，不调用模型")
    args = parser.parse_args()
    if args.review_only:
        review_summary(args.output)
        return
    rows, manifest = load_questions(args.benchmark)
    protocol = load_protocol(args.benchmark, manifest)
    v2 = bool(protocol)
    if v2 and (type(protocol.get("generation", {}).get("max_tokens")) is not int or not 1 <= protocol["generation"]["max_tokens"] <= 8192):
        parser.error("v2协议必须包含1至8192的整数max_tokens。")
    if args.split == "test":
        ai_sealed = manifest["dataset_status"] == "ai_reviewed_sealed"
        accepted_review = manifest["dataset_status"] == "human_reviewed_sealed" or (ai_sealed and args.allow_ai_reviewed_test)
        if not args.allow_test or not accepted_review:
            parser.error("正式测试要求 --allow-test 和已完成人工审核的封存题库；独立AI审查版本另须 --allow-ai-reviewed-test，不能冒充人工审核。")
        if not ai_sealed and digest(args.benchmark / "human_review.csv") != manifest.get("review_sha256"):
            parser.error("人工审核记录已改变，须重新审核封存。")
        if args.limit:
            parser.error("正式测试不能通过 --limit 截断题库。")
        if not args.llm:
            parser.error("正式 RAG 测试要求实际模型生成；离线开发结果不能冒充正式模型评测。")
    if args.output.exists() and any(args.output.iterdir()):
        parser.error("结果目录非空，请指定新的 --output，保留旧实验。")
    if args.limit is not None and args.limit <= 0:
        parser.error("--limit 必须大于 0。")
    load_llm_config(ROOT / "config.local.json", enabled=args.llm)
    if args.llm:
        # 审计仅记录模型请求和响应，不记录配置或鉴权密钥。
        os.environ["POKE_LLM_AUDIT_PATH"] = str(args.output.resolve() / "calls.jsonl")
        os.environ["POKE_LLM_CACHE_DIR"] = str(ROOT / "data/llm-cache")
    # 显式隔离本进程的模型调用，不能仅依靠未设置密钥来保证离线。
    import backend.engine as engine_module
    if not args.llm:
        engine_module.explain = lambda *a, **k: (None, "本次为离线开发核验，未调用生成模型。")
        engine_module.model_status = lambda: {"configured": False, "name": None, "provider": "disabled-by-benchmark", "local": True, "note": "离线核验"}
    elif not engine_module.model_status()["configured"]:
        parser.error("未发现可用模型配置；请先在独立进程验证连通与余额，再显式启用 --llm。")
    elif v2:
        engine_module.explain = protocol_explainer(engine_module.explain, protocol)
    ref = Reference(args.raw)
    if ref.sources != manifest["source_files"]:
        parser.error("参考 CSV 与题库来源不一致。")
    engine = engine_module.PokedexEngine(args.db)
    if engine.metadata.get("commit") != manifest["data_commit"]:
        parser.error("被测数据库与题库快照版本不一致。")
    selected = [r for r in rows if r["split"] == args.split]
    if args.limit:
        selected = selected[:args.limit]
    args.output.mkdir(parents=True, exist_ok=True)
    records = []
    metadata = {"started_at_utc": now(), "split": args.split, "modes": args.modes, "questions": len(selected),
                "llm_enabled": args.llm, "benchmark_status": manifest["dataset_status"], "benchmark_manifest_sha256": digest(args.benchmark / "manifest.json"),
                "database_sha256": digest(args.db), "data_commit": COMMIT, "retriever": engine.retriever.name,
                "model": engine_module.model_status(), "python": sys.version, "status": "running",
                "model_call_audit": "calls.jsonl" if args.llm else None,
                "model_call_cache": "data/llm-cache" if args.llm else None,
                "claim": "formal_test_pending_completion" if args.split == "test" else "development_only_not_formal_accuracy"}
    metadata["question_review_kind"] = "ai" if manifest["dataset_status"] == "ai_reviewed_sealed" else "human" if manifest["dataset_status"] == "human_reviewed_sealed" else "pending"
    if args.split == "test" and metadata["question_review_kind"] == "ai":
        metadata["claim"] = "ai_reviewed_test_pending_completion_not_human_approved"
    if v2:
        metadata.update(scoring_version=2, protocol=protocol, protocol_sha256=manifest["protocol_sha256"])
    metadata["implementation_sha256"] = {name: digest(ROOT / name) for name in ("backend/engine.py", "backend/retrieval.py", "backend/llm.py", "research/rag/benchmark.py", "scripts/run_rag_benchmark.py")}
    if v2:
        metadata["implementation_sha256"]["research/rag/scoring_v2.py"] = digest(ROOT / "research/rag/scoring_v2.py")
    metadata["packages"] = {}
    for package in ("numpy", "scikit-learn", "networkx", "torch", "sentence-transformers", "faiss-cpu"):
        try:
            metadata["packages"][package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            metadata["packages"][package] = None
    (args.output / "run.json").write_text(json_text(metadata), encoding="utf-8")
    audit_path = args.output / "calls.jsonl"
    with (args.output / "responses.jsonl").open("w", encoding="utf-8") as handle, (args.output / "answer_and_citation_review.csv").open("w", encoding="utf-8-sig", newline="") as review:
        fields = review_fields(v2)
        writer = csv.DictWriter(review, fieldnames=fields)
        writer.writeheader()
        for row in selected:
            for mode in args.modes:
                audit_offset = audit_path.stat().st_size if audit_path.is_file() else 0
                start = time.perf_counter()
                try:
                    response = engine.ask(row["question"], mode)
                    score = scoring_v2.score_response(row, response, ref) if v2 else score_answer(row, response, ref)
                    if args.llm and response.get("engine") != "llm" and response.get("intent") != "clarification":
                        execution_score(score)["model_failure"] = True
                except Exception as exc:
                    response = {"error_type": type(exc).__name__, "answer": "", "evidence": []}
                    score = {"correct": False, "failure_class": "runtime_error", "needs_manual_review": False}
                    if v2:
                        pending = scoring_v2.score_response(row, response, ref)
                        pending["execution"] = score
                        score = pending
                elapsed = round((time.perf_counter() - start) * 1000, 3)
                record = {"id": row["id"], "category": row["category"], "subtype": row["subtype"], "mode": mode, "question": row["question"],
                          "gold": row["gold"], "elapsed_ms": elapsed, "response": response, "score": score}
                record["model_calls"] = read_model_calls(audit_path, audit_offset) if args.llm else []
                if v2:
                    record.update(answer_gold=row["answer_gold"], answer_rubric=row["answer_rubric"], task_context=protocol["task_context"], question_uid=row["question_uid"])
                records.append(record)
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                handle.flush()
                writer.writerow(review_row(record))
                review.flush()
                print(f"{row['id']} {mode}: execution={execution_score(score)['failure_class'] or 'auto_correct'}" + ("; visible_answer=pending_review" if v2 else ""), flush=True)
    summary = {"scope_note": "自动分数只对可自动抽取的回答有效；必须同时报告评分覆盖率。人工审核完成前不得比较不等覆盖的准确率。",
               "results": summarize(records)}
    (args.output / "summary.json").write_text(json_text(summary), encoding="utf-8")
    metadata.update(status="completed", finished_at_utc=now(), responses_sha256=digest(args.output / "responses.jsonl"), records=len(records),
                    model_failures=sum(bool(execution_score(r["score"]).get("model_failure")) for r in records))
    if audit_path.is_file():
        metadata["model_call_audit_sha256"] = digest(audit_path)
        calls = [json.loads(line) for line in audit_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        metadata["finish_reason_counts"] = dict(Counter(choice.get("finish_reason", "unknown") for call in calls for choice in call.get("response", {}).get("choices", [])))
        metadata["model_diagnostics"] = model_diagnostics([c for r in records for c in r["model_calls"]])
    if args.split == "test":
        metadata["claim"] = "ai_reviewed_test_raw_outputs_require_answer_and_citation_review" if metadata["question_review_kind"] == "ai" else "formal_run_raw_outputs_require_answer_and_citation_review"
    (args.output / "run.json").write_text(json_text(metadata), encoding="utf-8")
    print(json_text(summary))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    main()
