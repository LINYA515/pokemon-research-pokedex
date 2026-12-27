"""生成本地图文审核索引；不替代人工审核或更改数据状态。"""
from __future__ import annotations
import argparse
import html
import json
import os
from pathlib import Path


def build(directory: Path):
    rows = [json.loads(line) for line in (directory/"records.jsonl").read_text(encoding="utf-8").splitlines() if line]
    pairs = [json.loads(line) for line in (directory/"near_duplicate_review.jsonl").read_text(encoding="utf-8").splitlines() if line]
    by_id = {row["id"]: row for row in rows}
    reviews = Path(__file__).resolve().parent / "reviews" / directory.name
    caption_link = os.path.relpath(reviews / "captions.csv", directory).replace("\\", "/") if (reviews / "captions.csv").exists() else "caption-review.csv"
    pair_link = os.path.relpath(reviews / "near_duplicates.csv", directory).replace("\\", "/") if (reviews / "near_duplicates.csv").exists() else "near_duplicate_review.jsonl"
    def card(row):
        image = (directory/row["image"]).resolve()
        if not image.is_relative_to(directory.resolve()) or not image.is_file():
            raise ValueError("审核图片路径无效")
        return f'<figure><img loading="lazy" src="{html.escape(row["image"],quote=True)}" alt="{html.escape(row["id"])}"><figcaption><b>{html.escape(row["id"])}</b> · {html.escape(row["split"])}<p>{html.escape(row["caption"])}</p><small>{html.escape(row["group_id"])}</small></figcaption></figure>'
    near = ''.join(f'<section class="pair"><h3>候选 {index+1} · dHash 距离 {pair["distance"]}</h3><div class="grid">{card(by_id[pair["left"]])}{card(by_id[pair["right"]])}</div></section>' for index,pair in enumerate(pairs))
    page = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>宝可梦图文数据审核索引</title><style>body{font:16px/1.65 system-ui,sans-serif;background:#f5f6f8;color:#26313c;margin:0}main{max-width:1100px;margin:auto;padding:32px}h1{border-left:6px solid #c92b37;padding-left:18px}.notice{background:#fff3d9;padding:16px}a{color:#b92233}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:18px}figure{margin:0;background:white;border:1px solid #dce0e4;padding:14px}img{width:100%;height:230px;object-fit:contain}figcaption{overflow-wrap:anywhere}small{color:#68737c}.pair{padding:14px 0}.pair .grid{grid-template-columns:repeat(2,minmax(0,1fr))}summary{cursor:pointer;font-size:20px;font-weight:600;margin:24px 0}@media(max-width:520px){main{padding:16px}.pair .grid{grid-template-columns:1fr}}</style><main>'
    page += f'<h1>图文数据审核索引</h1><p>{len(rows)} 条图文 · {len(pairs)} 对近重复候选 · 当前状态：待人工审核</p><p class="notice">页面仅展示原始图片、描述和自动分组。请核对描述中的对象、颜色、形态及重复关系，再填写审核CSV；浏览页面不会自动把数据标记为审核完成。不要为虚拟属性补造标签。</p><p><a href="{html.escape(caption_link,quote=True)}">打开逐图审核CSV</a> · <a href="{html.escape(pair_link,quote=True)}">打开近重复候选清单</a></p><h2>近重复候选</h2>{near}<details><summary>展开全部 {len(rows)} 条图文</summary><div class="grid">'
    page += ''.join(card(row) for row in rows)+'</div></details></main></html>'
    (directory/"review.html").write_text(page,encoding="utf-8")
    return {"records":len(rows),"candidate_pairs":len(pairs),"review_status":"pending"}


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data",type=Path,default=Path(__file__).resolve().parent/"data/pokemon-v1")
    print(build(parser.parse_args().data))
