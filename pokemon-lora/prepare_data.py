"""下载冻结图文数据，清洗、按重复组划分，生成 imagefolder 训练输入。"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import random
from collections import Counter
from pathlib import Path

from PIL import Image, ImageOps

from common import DATA_FILE, DATA_ID, DATA_REVISION, DATA_SHA256, ROOT, digest, download, file_hash, write_json, write_jsonl


def dhash(image):
    pixels = list(image.convert("L").resize((9, 8), Image.Resampling.LANCZOS).getdata())
    value = 0
    for y in range(8):
        for x in range(8):
            value = (value << 1) | (pixels[y * 9 + x] > pixels[y * 9 + x + 1])
    return value


def duplicate_groups(rows, distance=4):
    """近重复是审查候选而非确定同图；连通分量必须整体落入同一划分。"""
    parent = list(range(len(rows)))
    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    pairs = []
    for i, left in enumerate(rows):
        for j in range(i):
            right = rows[j]
            hamming = (int(left["dhash"], 16) ^ int(right["dhash"], 16)).bit_count()
            if hamming <= distance:
                parent[find(i)] = find(j)
                pairs.append({"left": left["id"], "right": right["id"], "distance": hamming, "review": "pending"})
    groups = {}
    for i, row in enumerate(rows):
        groups.setdefault(find(i), []).append(row)
    return list(groups.values()), pairs


def split_groups(groups, seed=42):
    groups = sorted(groups, key=lambda group: min(row["id"] for row in group))
    random.Random(seed).shuffle(groups)
    total = sum(map(len, groups))
    targets = {"train": total * .8, "validation": total * .1, "test": total * .1}
    counts = Counter()
    result = []
    for group in groups:
        split = max(targets, key=lambda key: targets[key] - counts[key])
        group_id = "dup-" + digest(sorted(row["id"] for row in group))[:16]
        for row in group:
            result.append({**row, "group_id": group_id, "split": split})
        counts[split] += len(group)
    return sorted(result, key=lambda row: row["id"])


def write_review_sheet(output, rows):
    """导出待人工填写的审核表；不把默认空白当作审核通过。"""
    path = Path(output) / "caption-review.csv"
    if path.exists():
        raise ValueError("人工审核表已存在，不覆盖")
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        fields = ("id", "image", "split", "caption", "review_status", "corrected_caption", "notes")
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({"id": row["id"], "image": row["image"], "split": row["split"], "caption": row["caption"], "review_status": "pending", "corrected_caption": "", "notes": ""})


def prepare(output):
    import pyarrow.parquet as pq
    output = Path(output)
    manifest_path = output / "manifest.json"
    if manifest_path.exists():
        raise ValueError("输出已有冻结清单，请另选目录，避免覆盖已划分实验数据")
    parquet = download(f"https://huggingface.co/datasets/{DATA_ID}/resolve/{DATA_REVISION}/{DATA_FILE}", output / "raw" / Path(DATA_FILE).name, DATA_SHA256)
    source = pq.read_table(parquet).to_pylist()
    if len(source) != 833:
        raise ValueError("冻结来源预期 833 行，实际数量不一致")
    rows, excluded, seen = [], [], {}
    normalized = output / "normalized"
    normalized.mkdir(parents=True, exist_ok=True)
    for index, item in enumerate(source):
        item_id = f"pokemon-{index:04d}"
        caption = " ".join(str(item.get("text") or "").split())
        try:
            payload = item["image"]
            content = payload.get("bytes") if isinstance(payload, dict) else payload
            if not content:
                raise ValueError("来源未嵌入图片")
            with Image.open(io.BytesIO(content)) as source_image:
                source_image.load()
                image = ImageOps.exif_transpose(source_image).convert("RGBA")
                canvas = Image.new("RGBA", image.size, "white")
                canvas.alpha_composite(image)
                image = canvas.convert("RGB")
            if min(image.size) < 64 or not caption:
                raise ValueError("尺寸过小或描述为空")
            pixel_hash = hashlib.sha256(str(image.size).encode() + image.tobytes()).hexdigest()
            if pixel_hash in seen:
                excluded.append({"id": item_id, "reason": "exact_duplicate", "duplicate_of": seen[pixel_hash]})
                continue
            seen[pixel_hash] = item_id
            path = normalized / f"{item_id}.png"
            image.save(path)
            rows.append({"id": item_id, "source_row": index, "caption": caption, "width": image.width, "height": image.height, "image": str(path.relative_to(output)).replace("\\", "/"), "sha256": file_hash(path), "pixel_sha256": pixel_hash, "dhash": f"{dhash(image):016x}", "caption_review": "pending"})
        except (OSError, ValueError, KeyError) as exc:
            excluded.append({"id": item_id, "reason": "invalid", "detail": str(exc)})
    groups, pairs = duplicate_groups(rows)
    rows = split_groups(groups)
    import shutil
    for split in ("train", "validation", "test"):
        folder = output / split
        folder.mkdir(parents=True, exist_ok=True)
        metadata = []
        for row in rows:
            if row["split"] != split:
                continue
            name = f"{row['id']}.png"
            shutil.copyfile(output / row["image"], folder / name)
            metadata.append({"file_name": name, "text": row["caption"]})
        write_jsonl(folder / "metadata.jsonl", metadata)
    write_jsonl(output / "records.jsonl", rows)
    write_jsonl(output / "excluded.jsonl", excluded)
    write_jsonl(output / "near_duplicate_review.jsonl", pairs)
    write_review_sheet(output, rows)
    manifest = {"source": DATA_ID, "revision": DATA_REVISION, "raw_sha256": DATA_SHA256, "source_count": len(source), "included": len(rows), "excluded": len(excluded), "counts": dict(Counter(row["split"] for row in rows)), "seed": 42, "near_duplicate_hamming_threshold": 4, "records_sha256": file_hash(output / "records.jsonl"), "split_group_sha256": digest([(row["id"], row["split"], row["group_id"]) for row in rows]), "review_status": "automatic_cleaning_only_pending_caption_and_near_duplicate_review", "license": "cc-by-nc-sa-4.0", "split_method": "seeded_group_shuffle_greedy_largest_remaining_target", "official_type_labels": False}
    write_json(manifest_path, manifest)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "pokemon-v1")
    args = parser.parse_args()
    print(prepare(args.output))
