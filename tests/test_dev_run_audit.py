import json

from scripts.run_rag_benchmark import model_diagnostics, read_model_calls


def test_audit_offsets_bind_only_new_calls_with_multibyte_text(tmp_path):
    path = tmp_path / "calls.jsonl"
    first = {"request_sha256": "first", "request": {"question": "开发问题"}, "cached": False,
             "latency_seconds": 2.5, "response": {"model": "synthetic", "choices": [{"finish_reason": "stop"}], "usage": {"total_tokens": 20}}}
    path.write_text(json.dumps(first, ensure_ascii=False) + "\n", encoding="utf-8")
    offset = path.stat().st_size
    second = {**first, "cached": True, "latency_seconds": 0}
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(second, ensure_ascii=False) + "\n")
    calls = read_model_calls(path, offset)
    assert len(calls) == 1 and calls[0]["cached"]
    assert calls[0]["audit_byte_offset"] == offset
    assert "request" not in calls[0]
    assert read_model_calls(path, path.stat().st_size) == []


def test_cached_usage_is_not_counted_as_new_network_usage(tmp_path):
    path = tmp_path / "calls.jsonl"
    rows = [
        {"request_sha256": "same", "cached": False, "latency_seconds": 2, "response": {"choices": [{"finish_reason": "stop"}], "usage": {"prompt_tokens": 50, "completion_tokens": 10, "total_tokens": 60}}},
        {"request_sha256": "same", "cached": True, "latency_seconds": 0, "response": {"choices": [{"finish_reason": "stop"}], "usage": {"prompt_tokens": 50, "completion_tokens": 10, "total_tokens": 60}}},
        {"request_sha256": "failed", "cached": False, "latency_seconds": 35, "failure_class": "ReadTimeout"},
    ]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    summary = model_diagnostics(read_model_calls(path))
    assert summary["network_calls"] == 2 and summary["cached_calls"] == 1
    assert summary["network_response_usage"]["total_tokens"] == 60
    assert summary["network_failure_classes"] == {"ReadTimeout": 1}
    assert summary["finish_reason_counts"] == {"stop": 2}


def test_absent_audit_is_explicitly_empty(tmp_path):
    assert read_model_calls(tmp_path / "no-model-calls") == []
    summary = model_diagnostics([])
    assert summary["network_calls"] == 0
    assert summary["network_latency_seconds_median"] is None
