"""复现相对路径验证误报，并保留实际文件变更检查。"""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import MODEL_REVISION, digest, file_hash, write_json
from export_bundle import export
from verify_run import VALIDATION_PROMPTS, inspect_run, reload_images, validate_pilot_verification


@pytest.fixture
def synthetic_pilot(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    run = tmp_path / "runs/pilot"
    for number in (50, 100):
        folder = run / f"checkpoint-{number}"
        folder.mkdir(parents=True)
        for name in ("pytorch_lora_weights.safetensors", "model.safetensors", "optimizer.bin", "scheduler.bin", "random_states_0.pkl"):
            (folder / name).write_bytes(f"synthetic-{number}-{name}".encode())
    write_json(run / "run_config.json", {"stage": "pilot", "steps": 100, "model_revision": MODEL_REVISION})
    write_json(run / "result-1.json", {"exit_code": 0, "timed_out": False, "loss_finite": True, "last_step": 100,
                                       "resume": "checkpoint-50", "resume_message_verified": True})
    report = inspect_run(Path("runs/pilot"))
    samples = []
    for checkpoint in report["checkpoints"]:
        for number, prompt in enumerate(VALIDATION_PROMPTS):
            image = tmp_path / "validation" / Path(checkpoint["path"]).name / f"{number}.png"
            image.parent.mkdir(parents=True, exist_ok=True)
            image.write_bytes(b"synthetic-image-not-training-output")
            samples.append({"checkpoint": Path(checkpoint["path"]).name, "prompt": prompt, "seed": 1700 + number,
                            "image": str(image), "sha256": file_hash(image)})
    report.update(samples=samples, reload_verified=True, validation_prompts_sha256=digest(VALIDATION_PROMPTS), passed=True)
    proof = tmp_path / "verification.json"
    write_json(proof, report)
    return run, proof, report


def test_relative_and_absolute_run_paths_validate_identically(synthetic_pilot, tmp_path, monkeypatch):
    run, proof, report = synthetic_pilot
    assert report["checkpoints"] == inspect_run(run)["checkpoints"]
    assert all(Path(state["path"]).is_absolute() for state in report["checkpoints"])
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert validate_pilot_verification(proof)["passed"]


@pytest.mark.parametrize("name", ["pytorch_lora_weights.safetensors", "model.safetensors", "optimizer.bin", "scheduler.bin", "random_states_0.pkl"])
def test_real_checkpoint_changes_still_rejected(synthetic_pilot, name):
    run, proof, _ = synthetic_pilot
    (run / "checkpoint-50" / name).write_bytes(b"actually-changed")
    with pytest.raises(ValueError, match="检查点权重或优化器状态"):
        validate_pilot_verification(proof)


def test_real_validation_image_change_still_rejected(synthetic_pilot):
    _, proof, report = synthetic_pilot
    Path(report["samples"][0]["image"]).write_bytes(b"actually-changed")
    with pytest.raises(ValueError, match="验证图缺失或改变"):
        validate_pilot_verification(proof)


def test_reload_records_absolute_image_paths_without_gpu(synthetic_pilot, monkeypatch):
    run, _, _ = synthetic_pilot
    import verify_run

    class Pipeline:
        scheduler = SimpleNamespace(config={})
        unet = SimpleNamespace(set_attn_processor=lambda value: None)

        @classmethod
        def from_pretrained(cls, *args, **kwargs):
            return cls()

        def to(self, device):
            return self

        def load_lora_weights(self, *args, **kwargs):
            pass

        def unload_lora_weights(self):
            pass

        def __call__(self, *args, **kwargs):
            return SimpleNamespace(images=[SimpleNamespace(save=lambda path: Path(path).write_bytes(b"synthetic-image"))], nsfw_content_detected=[False])

    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(bfloat16="synthetic", Generator=lambda device: SimpleNamespace(manual_seed=lambda value: value)))
    monkeypatch.setitem(sys.modules, "diffusers", SimpleNamespace(DDIMScheduler=SimpleNamespace(from_config=lambda value: SimpleNamespace(config=value)), StableDiffusionPipeline=Pipeline))
    monkeypatch.setitem(sys.modules, "diffusers.models.attention_processor", SimpleNamespace(AttnProcessor2_0=lambda: None))
    monkeypatch.setattr(verify_run, "local_model_manifest", lambda path: {})
    monkeypatch.setattr(verify_run, "model_load_options", lambda path: {})
    args = SimpleNamespace(model="synthetic-model", run="runs/pilot", output="relative-output")
    report = reload_images(args, inspect_run(run))
    assert len(report["samples"]) == 8
    assert all(Path(sample["image"]).is_absolute() for sample in report["samples"])


@pytest.mark.parametrize("full_weight", ["model.safetensors", "pytorch_model.bin", "model_1.safetensors"])
def test_resume_export_marks_actual_base_weights(tmp_path, full_weight):
    checkpoint = tmp_path / "run/checkpoint-50"
    checkpoint.mkdir(parents=True)
    (checkpoint / "pytorch_lora_weights.safetensors").write_bytes(b"adapter")
    (checkpoint / full_weight).write_bytes(b"full-base-state")
    write_json(checkpoint.parent / "run_config.json", {"model_revision": MODEL_REVISION})
    assert export(checkpoint, tmp_path / "resume.zip", include_resume=True)["base_weights_included"] is True
    assert export(checkpoint, tmp_path / "deploy.zip")["base_weights_included"] is False


def test_adapter_only_resume_does_not_claim_base_weights(tmp_path):
    checkpoint = tmp_path / "run/checkpoint-50"
    checkpoint.mkdir(parents=True)
    (checkpoint / "pytorch_lora_weights.safetensors").write_bytes(b"adapter")
    (checkpoint / "optimizer.bin").write_bytes(b"optimizer")
    write_json(checkpoint.parent / "run_config.json", {"model_revision": MODEL_REVISION})
    assert export(checkpoint, tmp_path / "resume.zip", include_resume=True)["base_weights_included"] is False
