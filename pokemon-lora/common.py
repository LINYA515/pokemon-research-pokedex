"""训练与评测共用的来源锁定、哈希和文件操作。"""
from __future__ import annotations

import hashlib
import json
import os
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODEL_ID = "stable-diffusion-v1-5/stable-diffusion-v1-5"
MODEL_REVISION = "451f4fe16113bff5a5d2269ed5ad43b0592e9a14"
DATA_ID = "reach-vb/pokemon-blip-captions"
DATA_REVISION = "3790f29981f74ca26bf11662048342e19c5b615e"
DATA_FILE = "data/train-00000-of-00001-566cc9b19d7203f8.parquet"
DATA_SHA256 = "dac20b9c37476bc23b62586ac234c0dd59b9a38dc039078a1181fae8d2d6246f"
DIFFUSERS_COMMIT = "0f252be0ed42006c125ef4429156cb13ae6c1d60"
CLIP_ID = "openai/clip-vit-base-patch32"
CLIP_REVISION = "3d74acf9a28c67741b2f4f2ea7635f0aaf6f0268"
SEEDS = (42, 2026, 3407)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)


def write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def download(url, target, expected_sha256=None, expected_size=None):
    """下载到临时文件，校验后才原子替换；不将残缺文件当作模型。"""
    target = Path(target)
    if target.is_file() and (not expected_sha256 or file_hash(target) == expected_sha256):
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(target.suffix + ".part")
    offset = part.stat().st_size if part.exists() else 0
    if expected_size and offset > expected_size:
        raise ValueError("断点文件大于预期长度，请检查下载路径")
    if not (expected_size and offset == expected_size):
        headers = {"User-Agent": "pokemon-course-research/1.0"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=90) as response:
            append = offset and response.status == 206
            if append and not response.headers.get("Content-Range", "").startswith(f"bytes {offset}-"):
                raise ValueError("断点续传范围不匹配")
            with part.open("ab" if append else "wb") as stream:
                for chunk in iter(lambda: response.read(1024 * 1024), b""):
                    stream.write(chunk)
    if expected_size and part.stat().st_size != expected_size:
        raise ValueError("下载长度不匹配，保留断点供重试")
    if expected_sha256 and file_hash(part) != expected_sha256:
        raise ValueError("下载文件 SHA256 与锁定来源不一致")
    os.replace(part, target)
    return target


def local_model_manifest(path, model_id=MODEL_ID, revision=MODEL_REVISION):
    """基础模型必须携带下载清单；单凭目录名称不足以确定版本。"""
    path = Path(path)
    record = read_json(path / "source_manifest.json")
    if record.get("model_id") != model_id or record.get("revision") != revision:
        raise ValueError("基础模型来源与锁定版本不同")
    files = record.get("files", {})
    if not files:
        raise ValueError("基础模型缺少文件哈希清单")
    for name, expected in files.items():
        candidate = (path / name).resolve()
        if not candidate.is_relative_to(path.resolve()) or file_hash(candidate) != expected:
            raise ValueError(f"基础模型文件校验失败：{name}")
    return record


def model_load_options(path):
    """兼容固定来源的标准权重和 fp16 命名权重；不改变模型版本。"""
    folder = Path(path)
    if not (folder / "unet" / "diffusion_pytorch_model.safetensors").exists() and (folder / "unet" / "diffusion_pytorch_model.fp16.safetensors").exists():
        return {"variant": "fp16"}
    return {}


def verify_dataset(path):
    """校验实际训练图和 metadata，防止只冻结清单但图片已被修改。"""
    path = Path(path)
    manifest = read_json(path / "manifest.json")
    if file_hash(path / "records.jsonl") != manifest["records_sha256"]:
        raise ValueError("数据记录清单哈希不一致")
    records = [json.loads(line) for line in (path / "records.jsonl").read_text(encoding="utf-8").splitlines() if line]
    groups = {}
    for row in records:
        groups.setdefault(row["group_id"], set()).add(row["split"])
        for image in (path / row["image"], path / row["split"] / f"{row['id']}.png"):
            if not image.resolve().is_relative_to(path.resolve()) or file_hash(image) != row["sha256"]:
                raise ValueError(f"图片文件变化：{row['id']}")
    if any(len(splits) != 1 for splits in groups.values()):
        raise ValueError("重复组跨划分泄漏")
    for split in ("train", "validation", "test"):
        expected = [{"file_name": f"{row['id']}.png", "text": row["caption"]} for row in records if row["split"] == split]
        actual = [json.loads(line) for line in (path / split / "metadata.jsonl").read_text(encoding="utf-8").splitlines() if line]
        if actual != expected or {image.name for image in (path / split).glob("*.png")} != {item["file_name"] for item in expected}:
            raise ValueError(f"{split} 实际图片或文本与冻结清单不一致")
    if manifest.get("review_status") in {"reviewed", "ai_reviewed"}:
        evidence = manifest.get("review_evidence_sha256", {})
        required = {"review_audit.json", "review_evidence/captions.csv", "review_evidence/near_duplicates.csv", "review_evidence/source_context.json", "review_evidence/source_manifest.json", "review_evidence/source_records.jsonl", "review_evidence/source_near_duplicates.jsonl"}
        if manifest["review_status"] == "ai_reviewed":
            required.add("review_evidence/authorization.json")
        if not required.issubset(evidence):
            raise ValueError("reviewed 状态缺少真实审核来源与审计材料，不能手工改状态跳过审核")
        for name, expected_hash in evidence.items():
            candidate = (path / name).resolve()
            if not candidate.is_relative_to(path.resolve()) or file_hash(candidate) != expected_hash:
                raise ValueError(f"审核证据缺失或改变：{name}")
        audit = read_json(path / "review_audit.json")
        expected_kind = "ai" if manifest["review_status"] == "ai_reviewed" else "human"
        if audit.get("review_kind", "human") != expected_kind:
            raise ValueError("审核状态与实际审核类型不一致，不能把AI审查改称人工审核")
        if manifest["review_status"] == "ai_reviewed":
            authorization = read_json(path / "review_evidence/authorization.json")
            if audit.get("review_kind") != "ai" or authorization.get("accepted_ai_review") is not True:
                raise ValueError("AI审查来源或用户接受记录不完整")
            if any("human_review" in row or "ai_review" not in row for row in records):
                raise ValueError("AI审查不得标注为人工审核")
    return manifest
