"""只做环境与 CUDA 运算检查，不开始 LoRA 训练。"""
from __future__ import annotations

import argparse
import importlib.metadata
import platform
import subprocess
import sys

from common import utc_now, write_json


def inspect():
    report = {"created_at": utc_now(), "python": sys.version, "platform": platform.platform(), "packages": {}, "ready": False}
    for package in ("torch", "torchvision", "diffusers", "transformers", "peft", "accelerate", "datasets", "safetensors"):
        try:
            report["packages"][package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            report["packages"][package] = None
    try:
        report["nvidia_smi"] = subprocess.check_output(["nvidia-smi", "--query-gpu=name,driver_version,memory.total,memory.free", "--format=csv,noheader"], text=True, timeout=15).strip()
        import torch
        report["cuda_build"] = torch.version.cuda
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA 不可用")
        report["gpu_name"] = torch.cuda.get_device_name(0)
        report["compute_capability"] = list(torch.cuda.get_device_capability(0))
        report["bf16_supported"] = torch.cuda.is_bf16_supported()
        if not report["bf16_supported"]:
            raise RuntimeError("本方案要求 BF16，当前设备未通过检查")
        torch.cuda.reset_peak_memory_stats()
        query = torch.randn(2, 4, 32, 64, device="cuda", dtype=torch.bfloat16, requires_grad=True)
        result = torch.nn.functional.scaled_dot_product_attention(query, query, query)
        result.float().square().mean().backward()
        torch.cuda.synchronize()
        report["sdpa_forward_backward_finite"] = bool(torch.isfinite(query.grad).all().item())
        report["tiny_test_peak_allocated_bytes"] = torch.cuda.max_memory_allocated()
        report["ready"] = report["sdpa_forward_backward_finite"] and all(report["packages"].values())
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="runs/preflight.json")
    args = parser.parse_args()
    report = inspect()
    write_json(args.output, report)
    print(report)
    raise SystemExit(0 if report["ready"] else 2)
