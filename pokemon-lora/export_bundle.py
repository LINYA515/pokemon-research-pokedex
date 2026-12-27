"""导出可核验的 LoRA 部署包；完整训练断点另包保存。"""
from __future__ import annotations

import argparse
import tempfile
import zipfile
from pathlib import Path

from common import MODEL_ID, MODEL_REVISION, file_hash, read_json, utc_now, write_json


def export(checkpoint, output, include_resume=False):
    checkpoint, output = Path(checkpoint), Path(output)
    adapter = checkpoint / "pytorch_lora_weights.safetensors"
    if not adapter.is_file():
        raise ValueError("检查点没有实际 LoRA 权重，不能导出")
    if output.exists():
        raise ValueError("目标文件已存在，请使用新文件名")
    run = checkpoint.parent
    config = read_json(run / "run_config.json")
    if config["model_revision"] != MODEL_REVISION:
        raise ValueError("检查点基础模型版本不匹配")
    files = {f"{checkpoint.name}/{item.name}": item for item in checkpoint.iterdir() if item.is_file()} if include_resume else {adapter.name: adapter}
    if include_resume:
        files["run_config.json"] = run / "run_config.json"
    base_weights_included = any(item.name.startswith(("model", "pytorch_model")) and item.suffix in (".safetensors", ".bin") for item in files.values())
    manifest = {"created_at": utc_now(), "kind": "resume_checkpoint" if include_resume else "deployment_adapter", "model_id": MODEL_ID, "revision": MODEL_REVISION, "checkpoint": checkpoint.name, "config": config, "files": {name: file_hash(item) for name, item in files.items()}, "base_weights_included": base_weights_included}
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        manifest_path = Path(temp) / "bundle_manifest.json"
        write_json(manifest_path, manifest)
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
            archive.write(manifest_path, "bundle_manifest.json")
            for name, item in files.items():
                archive.write(item, name)
    write_json(output.with_suffix(output.suffix + ".sha256.json"), {"file": output.name, "sha256": file_hash(output), "bytes": output.stat().st_size})
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--include-resume", action="store_true")
    args = parser.parse_args()
    print(export(args.checkpoint, args.output, args.include_resume))
