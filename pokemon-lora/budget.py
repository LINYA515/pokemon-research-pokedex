"""按平台账单口径估算费用；本工具不会停止或释放云实例。"""
from __future__ import annotations

import argparse
import math
import signal
from contextlib import contextmanager
from common import read_json, write_json


@contextmanager
def execution_deadline(seconds):
    """Linux 进程运行时限包含加载阶段；终止作业不等于平台停止计费。"""
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("执行时限必须为正数")
    if not hasattr(signal, "SIGALRM"):
        raise RuntimeError("服务器限时执行要求 Linux SIGALRM；Windows 仅支持准备和离线逻辑验证")
    previous = signal.getsignal(signal.SIGALRM)
    def exceeded(signum, frame):
        raise TimeoutError("已达到含模型加载的作业时限；仍需平台停止/释放实例")
    signal.signal(signal.SIGALRM, exceeded)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def quote(config, stage, wall_seconds):
    required = ("hourly_rate_cny", "billing_quantum_minutes", "spent_cny", "storage_transfer_cny", "stop_billing_instructions", "provider")
    missing = [key for key in required if config.get(key) is None or config.get(key) == ""]
    if missing:
        raise ValueError("计费资料未确认：" + ", ".join(missing))
    for key in ("hourly_rate_cny", "billing_quantum_minutes"):
        if not isinstance(config[key], (int, float)) or not math.isfinite(config[key]) or config[key] <= 0:
            raise ValueError(f"{key} 必须为正数")
    for value in (wall_seconds, config["spent_cny"], config["storage_transfer_cny"]):
        if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValueError("时长与已发生费用必须为非负有限数")
    if not config.get("stop_billing_verified"):
        raise ValueError("平台停止计费方式尚未核验")
    quantum_seconds = config["billing_quantum_minutes"] * 60
    billed_seconds = math.ceil(wall_seconds / quantum_seconds) * quantum_seconds
    compute = billed_seconds / 3600 * config["hourly_rate_cny"]
    reserve = 20.0
    total = config["spent_cny"] + compute + config["storage_transfer_cny"]
    configured_cap = float(config.get("total_cap_cny", 100))
    pilot_spent = float(config.get("pilot_spent_cny", 0))
    if not math.isfinite(configured_cap) or configured_cap <= 0 or not math.isfinite(pilot_spent) or pilot_spent < 0:
        raise ValueError("预算上限或试训累计费用无效")
    limit = min(configured_cap, 100)
    errors = []
    if total + reserve > limit:
        errors.append("本次预算加预留 20 元将超过总上限")
    if stage == "pilot" and pilot_spent + compute > 15:
        errors.append("预检与试训累计将超过 15 元")
    return {"allowed": not errors, "stage": stage, "wall_seconds_including_idle": wall_seconds, "billed_seconds": billed_seconds, "compute_cny": round(compute, 4), "projected_total_cny": round(total, 4), "reserve_cny": reserve, "cap_cny": limit, "errors": errors, "billing_stop_automatic": False, "stop_billing_instructions": config["stop_billing_instructions"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--stage", choices=("pilot", "train", "evaluation"), required=True)
    parser.add_argument("--wall-hours", type=float, required=True, help="包含加载、下载、传输、空闲的实例总时长")
    parser.add_argument("--output")
    args = parser.parse_args()
    result = quote(read_json(args.config), args.stage, args.wall_hours * 3600)
    if args.output:
        write_json(args.output, result)
    print(result)
    raise SystemExit(0 if result["allowed"] else 2)
