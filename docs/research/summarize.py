"""Recompute historical aggregate metrics from the anonymized CSV files."""

import argparse
import csv
from collections import Counter
from pathlib import Path
from statistics import mean, stdev

HERE = Path(__file__).resolve().parent


def rows(filename):
    with (HERE / filename).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def rag():
    records = rows("rag-execution.csv")
    modes = ["R0", "R1", "R2"]
    ids = {r["question_id"] for r in records}
    grid = {(r["question_id"], r["mode"]): r for r in records}
    if len(ids) != 180 or len(records) != 540 or len(grid) != 540:
        raise ValueError("Unexpected question grid")
    common = [q for q in ids if all(grid[q, m]["check"] != "unscored" for m in modes)]
    print("Model paths:", dict(Counter(r["model_path"] for r in records)))
    for mode in modes:
        result = [grid[q, mode] for q in ids]
        checked = [r for r in result if r["check"] != "unscored"]
        f1 = [float(r["enumeration_f1"]) for r in result if r["enumeration_f1"]]
        paired = sum(grid[q, mode]["check"] == "pass" for q in common)
        passed = sum(r["check"] == "pass" for r in checked)
        print(f"{mode}: {passed}/{len(checked)} passed, paired {paired}/{len(common)}, "
              f"enumeration F1 {mean(f1) if f1 else 'unscored'} (n={len(f1)})")


def generation(bootstrap):
    data = rows("image-scores.csv")
    groups = ["G0", "G1", "G2", "G3"]
    seeds = (42, 2026, 3407)
    requests = sorted({r["requirement"] for r in data})
    grid = {(r["requirement"], r["group"], int(r["seed"])): r for r in data}
    if len(requests) != 24 or len(data) != 288 or len(grid) != 288:
        raise ValueError("Unexpected generation grid")
    if any(bool(int(r["filtered"])) != (r["clip_cosine"] == "") for r in data):
        raise ValueError("Filtered rows must have missing scores")
    common = [q for q in requests if all(grid[q, g, s]["clip_cosine"]
                                        for g in groups for s in seeds)]
    print(f"Complete requirements: {len(common)}/{len(requests)}")
    values = {}
    for group in groups:
        values[group] = [mean(float(grid[q, group, s]["clip_cosine"]) for s in seeds)
                         for q in common]
        filtered = sum(int(r["filtered"]) for r in data if r["group"] == group)
        print(f"{group}: {filtered} filtered, common CLIP "
              f"{mean(values[group]):.6f} +/- {stdev(values[group]):.6f}")
    if bootstrap:
        import numpy as np

        n = len(common)
        samples = np.random.default_rng(20261120).integers(0, n, (10000, n))
        for a, b in [("G2", "G0"), ("G3", "G1"), ("G1", "G0"), ("G3", "G2")]:
            diff = np.array(values[a]) - np.array(values[b])
            lo, hi = np.quantile(diff[samples].mean(axis=1), [0.025, 0.975])
            print(f"{a}-{b}: {diff.mean():+.6f}, 95% [{lo:+.6f}, {hi:+.6f}]")


def training():
    review = rows("checkpoint-review.csv")
    for step in ("500", "1000", "1500"):
        samples = [r for r in review if r["checkpoint"] == step]
        scores = [int(r[k]) for r in samples for k in ("theme_color", "shape", "integrity")]
        print(f"Step {step}: validation mean {mean(scores):.4f} ({len(samples)} samples)")
    windows = rows("training-windows.csv")
    if [(int(r["first_step"]), int(r["last_step"])) for r in windows] != [
        (i + 1, i + 50) for i in range(0, 1500, 50)
    ]:
        raise ValueError("Incomplete training windows")
    print(f"Mean training loss: {mean(float(r['mean_train_loss']) for r in windows):.6f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bootstrap", action="store_true", help="Include paired intervals (requires NumPy)")
    args = parser.parse_args()
    rag()
    training()
    generation(args.bootstrap)
