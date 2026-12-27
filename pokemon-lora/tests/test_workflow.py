"""验证数据泄漏、预算、实验串组与恢复配置等实质风险。"""
import json
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from budget import quote
from common import digest, file_hash
from experiment import build_plan, can_resume
from prepare_data import duplicate_groups, split_groups
from score import aggregate, aggregate_ratings
from train import build_command, check_resume_destination, validate_resume


def billing():
    return {"provider": "test-only", "hourly_rate_cny": 6, "billing_quantum_minutes": 10, "spent_cny": 0, "pilot_spent_cny": 0, "storage_transfer_cny": 1, "stop_billing_instructions": "测试说明：平台释放后检查账单", "stop_billing_verified": True}


def requirements():
    return [{"requirement_id": f"req-{t}-{b}-{s}", "theme": t, "body": b, "stage": s, "raw_prompt": f"{t} {b} {s}", "enhanced_prompt": f"{t} {b} {s} evidence", "evidence": []} for t in ("fire", "water", "grass", "electric") for b in ("biped", "quadruped", "serpentine") for s in ("juvenile", "adult")]


def test_budget_rejects_missing_price_or_stop_method():
    config = billing()
    config["hourly_rate_cny"] = None
    with pytest.raises(ValueError):
        quote(config, "pilot", 600)
    config = billing()
    config["stop_billing_verified"] = False
    with pytest.raises(ValueError):
        quote(config, "train", 600)


def test_budget_includes_quantum_idle_spend_reserve_and_pilot_limit():
    config = billing()
    assert quote(config, "pilot", 601)["compute_cny"] == 2
    assert not quote(config, "pilot", 3 * 3600)["allowed"]
    config["spent_cny"] = 78
    assert not quote(config, "train", 601)["allowed"]


@pytest.mark.parametrize("value", [-1, float("nan"), float("inf")])
def test_invalid_budget_numbers(value):
    with pytest.raises(ValueError):
        quote(billing(), "train", value)


def test_near_duplicate_transitive_groups_cannot_leak():
    rows = [{"id": "a", "dhash": "00"}, {"id": "b", "dhash": "01"}, {"id": "c", "dhash": "03"}, {"id": "d", "dhash": "ff"}]
    groups, pairs = duplicate_groups(rows, distance=1)
    assert len(groups) == 2
    split = split_groups(groups)
    assert len({row["split"] for row in split if row["id"] in "abc"}) == 1
    assert split == split_groups(groups)


def test_generation_design_is_full_and_shared_conditions():
    plan = build_plan(requirements())
    assert len(plan) == 288 and len({row["job_id"] for row in plan}) == 288
    assert Counter(row["group"] for row in plan) == {"G0": 72, "G1": 72, "G2": 72, "G3": 72}
    for offset in range(0, len(plan), 4):
        g0, g1, g2, g3 = plan[offset:offset + 4]
        assert g0["prompt"] == g2["prompt"] and g1["prompt"] == g3["prompt"]
        assert g0["seed"] == g1["seed"] == g2["seed"] == g3["seed"]
        assert [row["use_lora"] for row in (g0, g1, g2, g3)] == [False, False, True, True]
    with pytest.raises(ValueError):
        build_plan(requirements()[:-1])


def test_resume_rejects_changed_prompt_config_or_image(tmp_path):
    job = build_plan(requirements())[0]
    image = tmp_path / "x.png"
    image.write_bytes(b"actual-file")
    metadata = {"status": "succeeded", "config_sha256": "fixed", "job_sha256": digest(job), "image_sha256": file_hash(image)}
    assert can_resume(metadata, job, "fixed", image)
    assert not can_resume(metadata, {**job, "prompt": "changed"}, "fixed", image)
    assert not can_resume(metadata, job, "other", image)
    image.write_bytes(b"corrupt")
    assert not can_resume(metadata, job, "fixed", image)


def test_metrics_average_seeds_before_requirements():
    rows = [{"requirement_id": "a", "group": "G0", "seed": seed, "clip_raw_cosine": value} for seed, value in zip((42, 2026, 3407), (.1, .2, .3))]
    result = aggregate(rows)
    assert result["groups"]["G0"]["mean"] == pytest.approx(.2)
    assert result["groups"]["G0"]["complete_requirements"] == 1
    assert result["complete"] is False
    assert aggregate(rows[:2])["groups"] == {}


def test_filtered_outputs_remain_missing_and_common_comparison_is_paired():
    rows = [{"requirement_id": req, "group": group, "seed": seed, "clip_raw_cosine": .3}
            for req in ("a", "b") for group in ("G0", "G1", "G2", "G3") for seed in (42, 2026, 3407)]
    rows[0].update(safety_flag=True, clip_raw_cosine=None)
    result = aggregate(rows)
    assert result["filtered_or_unscorable_by_group"] == {"G0": 1}
    assert result["common_complete_requirement_ids"] == ["b"]
    assert all(row["requirements"] == 1 for row in result["common_groups"].values())
    assert all(row["mean"] == pytest.approx(.3) for row in result["common_groups"].values())
    assert not result["complete"]


def test_training_effective_batch_is_four_and_pilot_separate(tmp_path):
    pilot = build_command(tmp_path, tmp_path, tmp_path / "pilot", "pilot")
    formal = build_command(tmp_path, tmp_path, tmp_path / "formal", "train")
    assert pilot[pilot.index("--max_train_steps") + 1] == "100"
    assert formal[formal.index("--max_train_steps") + 1] == "1500"
    assert int(formal[formal.index("--train_batch_size") + 1]) * int(formal[formal.index("--gradient_accumulation_steps") + 1]) == 4
    assert "--push_to_hub" not in formal


def test_empty_human_scores_remain_missing_not_zero(tmp_path):
    from common import write_json
    mapping = [{"review_id": f"r{index}", "job_id": f"j{index}", "requirement_id": "one", "group": "G0"} for index in range(3)]
    write_json(tmp_path / "blind_mapping.private.json", mapping)
    (tmp_path / "blind_review").mkdir()
    (tmp_path / "blind_review" / "ratings.csv").write_text("review_id,theme_1_to_5,shape_1_to_5,integrity_1_to_5\nr0,5,4,3\nr1,,,\nr2,5,5,5\n", encoding="utf-8")
    result = aggregate_ratings(tmp_path)
    assert result["missing_rating_ids"] == ["r1"]
    assert result["per_requirement"] == []
    assert result["complete"] is False


def test_claimed_pilot_pass_without_actual_run_is_rejected(tmp_path):
    from common import write_json
    from verify_run import validate_pilot_verification
    proof = tmp_path / "verification.json"
    write_json(proof, {"passed": True, "resume_verified": True, "run_directory": str(tmp_path / "missing-run")})
    with pytest.raises(FileNotFoundError):
        validate_pilot_verification(proof)


def test_download_lock_covers_training_text_encoder_and_clip():
    from common import ROOT, read_json
    sd15 = read_json(ROOT / "configs" / "sd15-source-lock.json")
    clip = read_json(ROOT / "configs" / "clip-source-lock.json")
    assert "text_encoder/model.safetensors" in sd15["files"]
    assert len(sd15["files"]) == 15 and len(clip["files"]) == 8
    assert all(len(item["sha256"]) == 64 and item["bytes"] > 0 for lock in (sd15, clip) for item in lock["files"].values())


@pytest.mark.parametrize("checkpoint,target", [("checkpoint-100",100),("checkpoint-1500",1500),("checkpoint-0",100),("../checkpoint-50",100)])
def test_resume_never_runs_completed_or_outside_checkpoint(checkpoint,target):
    with pytest.raises(ValueError):
        validate_resume(checkpoint,target)
    assert validate_resume("checkpoint-50",100) == 50


def test_metrics_cannot_fake_full_design_with_96_g0_requirements():
    fake = [{"requirement_id": str(index), "group": "G0", "seed": seed, "clip_raw_cosine": .2} for index in range(96) for seed in (42,2026,3407)]
    assert not aggregate(fake)["complete"]
    with pytest.raises(ValueError):
        aggregate([{**fake[0], "seed": 1}])
    with pytest.raises(ValueError):
        aggregate([fake[0],fake[0]])


def test_resume_bundle_preserves_required_run_layout(tmp_path):
    import zipfile
    from common import MODEL_REVISION, write_json
    from export_bundle import export
    checkpoint=tmp_path/"run"/"checkpoint-500"
    checkpoint.mkdir(parents=True)
    (checkpoint/"pytorch_lora_weights.safetensors").write_bytes(b"test-weights")
    (checkpoint/"optimizer.bin").write_bytes(b"test-optimizer")
    write_json(checkpoint.parent/"run_config.json",{"model_revision":MODEL_REVISION})
    output=tmp_path/"resume.zip"
    export(checkpoint,output,include_resume=True)
    with zipfile.ZipFile(output) as archive:
        assert set(archive.namelist()) == {"bundle_manifest.json","run_config.json","checkpoint-500/pytorch_lora_weights.safetensors","checkpoint-500/optimizer.bin"}


def test_resume_refuses_to_overwrite_later_checkpoint(tmp_path):
    (tmp_path / "checkpoint-50").mkdir()
    later = tmp_path / "checkpoint-100"
    later.mkdir()
    preserved = later / "evidence.txt"
    preserved.write_text("original pilot evidence", encoding="utf-8")
    with pytest.raises(ValueError, match="更晚检查点"):
        check_resume_destination(tmp_path, 50)
    assert preserved.read_text(encoding="utf-8") == "original pilot evidence"


def test_resume_accepts_new_directory_with_only_starting_checkpoint(tmp_path):
    restored = tmp_path / "restored"
    (restored / "checkpoint-50").mkdir(parents=True)
    check_resume_destination(restored, 50)
