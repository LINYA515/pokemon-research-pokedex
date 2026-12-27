# SD 1.5 LoRA 训练与对照实验

本目录包含数据清洗、分组去重、审核回放、预算检查、试训与恢复、正式训练、四组生成、CLIP 评分、盲评和部署导出。所有示例均从本目录执行。若只想查看实验数据，可直接打开[四组逐项分数](../docs/research/image-scores.csv)。

## 在 CPU 上检查流程

建议为该目录单独创建 Python 3.12 环境。离线测试使用合成数据，不需要图像库、GPU 或聊天模型密钥。安装依赖后可按下列命令核对实验计划。

```bash
python -m pip install -r requirements-data.txt
python -m pytest -q tests
python experiment.py --requirements configs/generation-prompts.json --output runs/plan
python train.py --stage pilot --model models/sd15 --data data/pokemon-v1 --output runs/pilot
```

第三条命令在 `runs/plan/plan.jsonl` 写出 288 个任务。最后一条只打印训练命令。`train.py` 与 `experiment.py` 均需显式传入 `--execute` 才启动 GPU 作业。

## 取得数据并回放审核

运行 `prepare_data.py` 会从 Hugging Face 下载固定版本的 [Pokémon BLIP captions](https://huggingface.co/datasets/reach-vb/pokemon-blip-captions)，校验原始文件后解码 833 条图文。脚本按像素去重，将 dHash 汉明距离不超过 4 的候选对合并成连通组，再用种子 42 按组划分。

```bash
python prepare_data.py --output data/pokemon-v1
python replay_review.py --accept-ai-review
```

第二条命令读取 [AI 审核差异](configs/ai-review-delta.json)，复用 340 条改写、4 条测试集排除决定和 17 对近重复判断。其余 489 条沿用原描述。排除项与其他划分使用了相同的蝶类形态模板。回放程序核对原始与最终图文摘要，成功后在 `data/reviewed` 保留训练 667、验证 83、测试 79 条。核对范围包括样本 ID、划分、重复组、像素摘要和描述。新生成的审核表记录本次回放的时间，结果标为 `ai_reviewed`，人工评价仍待补充。

也可以跳过回放，自行建立人工审核副本。请使用新目录，避免与已经封存的版本混用。

```bash
python review_data.py --source data/pokemon-v1 --reviews reviews/pokemon-v1 --init
python build_review_page.py --data data/pokemon-v1
```

打开 `data/pokemon-v1/review.html` 核对图文。在 `reviews/pokemon-v1/captions.csv` 选择 `approved`、`corrected` 或 `exclude`，修订时填写 `corrected_caption`，排除时在 `notes` 填写原因。在 `near_duplicates.csv` 逐对填写 `near_duplicate` 或 `distinct`。两表均须保留原始字段并填写实际审核人和带时区的 ISO 8601 时间，完成后执行下列命令。

```bash
python review_data.py --source data/pokemon-v1 --reviews reviews/pokemon-v1 --output data/reviewed
```

## GPU 环境与依赖

训练、重载验证和正式生成按 Linux 单卡环境设计，要求 CUDA、BF16 和原生 SDPA。先按驱动安装匹配的 PyTorch 与 torchvision。原实验使用 PyTorch 2.8 和 CUDA 12.8。模型下载参数及逐文件校验值位于 [SD 1.5 清单](configs/sd15-source-lock.json) 和 [CLIP 清单](configs/clip-source-lock.json)。

```bash
python -m pip install -r requirements.txt
python download_trainer.py
python download_models.py --kind sd15 --output models/sd15 --allow-download
python download_models.py --kind clip --output models/clip --allow-download
python preflight.py --output runs/preflight.json
```

`download_trainer.py` 下载 [Diffusers 上游训练脚本](https://github.com/huggingface/diffusers/blob/0f252be0ed42006c125ef4429156cb13ae6c1d60/examples/text_to_image/train_text_to_image_lora.py)，校验 SHA256 后存入 `vendor/`。如需离线传输，请保持上游脚本的原始字节与文件名。两组模型共约 3.6 GB，执行下载前可先省略 `--allow-download` 查看缺少的文件。数据、训练检查点和生成结果需要额外空间。环境预检执行一次小型前向与反向计算并写入 JSON。

将 [计费模板](configs/billing.example.json) 复制为 `billing.local.json`，按当前平台填写单价、计费粒度、累计费用、存储与流量估算、停止计费方式。示例沿用总额上限 100 元、预检及试训累计 15 元和 20 元预留。每次运行前更新当前已发生费用。下方各时长仅用于展示参数，实际应根据可用预算调整。脚本只限制作业时长，云实例仍需要在平台停机或释放。

## 试训、恢复与正式训练

先试训 100 步。为保留原试训记录，将 50 步检查点导出到新目录，再恢复至 100 步。以下命令仅解压本次本地导出的恢复包，恢复包可能包含完整基础模型与优化器状态。

```bash
python budget.py --config billing.local.json --stage pilot --wall-hours 0.5
python train.py --stage pilot --model models/sd15 --data data/pokemon-v1 --output runs/pilot --preflight runs/preflight.json --billing billing.local.json --wall-hours 0.5 --execute
python export_bundle.py --checkpoint runs/pilot/checkpoint-50 --output exports/resume.zip --include-resume
python -c "from pathlib import Path; import zipfile; d=Path('runs/pilot-resume'); d.mkdir(exist_ok=False); zipfile.ZipFile('exports/resume.zip').extractall(d)"
python train.py --stage pilot --model models/sd15 --data data/pokemon-v1 --output runs/pilot-resume --resume checkpoint-50 --preflight runs/preflight.json --billing billing.local.json --wall-hours 0.5 --execute
python verify_run.py --run runs/pilot-resume --model models/sd15 --output runs/pilot-validation --billing billing.local.json --wall-hours 0.25 --reload
```

验证文件依赖本次运行的原始检查点和验证图片，正式训练前请保留这些目录。下面按已有 AI 审核配方执行，若自行完成了人工审核，去掉 `--accept-ai-reviewed-data`。

```bash
python train.py --stage train --model models/sd15 --data data/reviewed --output runs/formal --preflight runs/preflight.json --pilot-verification runs/pilot-validation/verification.json --billing billing.local.json --wall-hours 2 --accept-ai-reviewed-data --execute
python verify_run.py --run runs/formal --model models/sd15 --output runs/formal-validation --billing billing.local.json --wall-hours 0.5 --reload
```

仅更新 UNet 注意力层的 LoRA 参数。分辨率为 512 × 512，rank 为 8，学习率为 1e-4，批大小为 4，梯度累积为 1。训练 1,500 步，每 500 步保存一次。重载验证使用四条独立提示，结果位于 `runs/formal-validation`。请根据验证图记录选模依据。原实验采用 AI 审查选出 500 步检查点，以下以此为例。

## 四组评测与导出

| 组别 | 模型 | 提示词 |
|---|---|---|
| G0 | 基础模型 | 原始需求 |
| G1 | 基础模型 | 检索增强 |
| G2 | 基础模型加 LoRA | 原始需求 |
| G3 | 基础模型加 LoRA | 检索增强 |

24 条需求与种子 42、2026、3407 交叉组合，每组 72 次。四组统一使用 DDIM、30 步、CFG 7.5 和 BF16。[需求配置](configs/generation-prompts.json) 保留原始及增强提示词、PokeAPI 证据 ID、来源链接与快照版本。公开版移除了图鉴原文，因此任务的证据摘要和旧版不同，不能直接复用旧运行目录。

```bash
python experiment.py --requirements configs/generation-prompts.json --output runs/evaluation --model models/sd15 --lora runs/formal/checkpoint-500/pytorch_lora_weights.safetensors --preflight runs/preflight.json --billing billing.local.json --wall-hours 1 --execute
python score.py --experiment runs/evaluation --data data/reviewed --clip --clip-model models/clip --device cpu
python score.py --experiment runs/evaluation --blind
python export_bundle.py --checkpoint runs/formal/checkpoint-500 --output exports/deploy.zip
```

四组图片均与原始英文需求计算 CLIP 余弦相似度。先对每条需求的三个种子取均值，再对四组均完整的需求进行配对比较。原实验的 288 次输出中有 21 次被过滤，267 次可评分，四组只有 9 条需求的三个种子全部有效。结果无法证明稳定提升。训练近邻分数只用于筛查视觉相似性。

盲评时仅向评审展示 `blind_review/`，保留分组映射为私有文件。填写实际分数后运行 `python score.py --experiment runs/evaluation --aggregate-ratings`。空白分数按缺失处理。

将部署包及其独立 SHA256 校验记录传到运行图鉴的设备。在应用环境中调用 [LoRA 导入脚本](../scripts/import_lora.py)，传入 `--bundle` 与 `--sha256`。本地推理需要相同版本的基础模型。

## 来源与许可

本目录未附带模型权重、训练图片、上游原始描述、运行日志或个人审核表。[Diffusers](https://github.com/huggingface/diffusers/tree/0f252be0ed42006c125ef4429156cb13ae6c1d60) 脚本遵循其 Apache-2.0 许可。使用前请查阅 [图文数据集](https://huggingface.co/datasets/reach-vb/pokemon-blip-captions)、[SD 1.5 模型卡](https://huggingface.co/stable-diffusion-v1-5/stable-diffusion-v1-5) 与 [CLIP 模型卡](https://huggingface.co/openai/clip-vit-base-patch32) 的适用条件。审核差异为基于该数据集制作的补充标注，按数据集标明的 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) 单独提供。
