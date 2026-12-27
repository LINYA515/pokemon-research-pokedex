"""下载固定 revision 与逐文件 SHA256 的基础模型或 CLIP；默认仅显示下载清单。"""
from __future__ import annotations

import argparse
from pathlib import Path

from common import ROOT, download, file_hash, read_json, utc_now, write_json


def prepare(kind, output, allow_download=False):
    lock = read_json(ROOT / "configs" / f"{kind}-source-lock.json")
    output = Path(output)
    pending = [name for name, info in lock["files"].items() if not (output / name).is_file() or file_hash(output / name) != info["sha256"]]
    summary = {"model_id": lock["model_id"], "revision": lock["revision"], "file_count": len(lock["files"]), "pending_files": pending, "pending_bytes": sum(lock["files"][name]["bytes"] for name in pending), "download_enabled": allow_download}
    if not allow_download:
        return summary
    for name, info in lock["files"].items():
        target = output / name
        url = f"https://huggingface.co/{lock['model_id']}/resolve/{lock['revision']}/{name}"
        download(url, target, info["sha256"], info["bytes"])
        if target.stat().st_size != info["bytes"]:
            raise ValueError(f"文件大小不一致：{name}")
    write_json(output / "source_manifest.json", {"model_id": lock["model_id"], "revision": lock["revision"], "created_at": utc_now(), "files": {name: info["sha256"] for name, info in lock["files"].items()}, "source_lock_sha256": file_hash(ROOT / "configs" / f"{kind}-source-lock.json")})
    return {**summary, "complete": True}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kind", choices=("sd15", "clip"), required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--allow-download", action="store_true")
    args = parser.parse_args()
    print(prepare(args.kind, args.output, args.allow_download))
