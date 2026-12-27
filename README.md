<p align="center"><strong>简体中文</strong> · <a href="README.en.md">English</a></p>

<h1 align="center">宝可梦研究图鉴</h1>

<p align="center"><strong>Pokémon Research Pokédex</strong></p>

<p align="center">
  <a href="#界面演示">界面演示</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#系统架构">系统架构</a> ·
  <a href="#实验结果">实验结果</a>
</p>

在博士问答中输入 **「列出第一世代所有火属性宝可梦」**，就能看到 12 张图鉴卡片和筛选依据。你还可以锁定喜欢的成员，搜索防御互补的队伍，或从图鉴描述中提取外观线索，设计新角色。

[![全国图鉴首页，左侧按编号展示物种，右侧显示妙蛙种子的属性、特性和六项种族值](docs/media/pokedex.png)](docs/media/pokedex.png)

**1,025 个物种 · 18 种属性 · 2,334 篇检索文档**

图鉴、证据问答和组队均可在 CPU 上运行，无需 API 密钥。语义检索、语言模型解释和本地图像生成可[按需启用](#可选模型)。

## 界面演示

<table>
  <tr>
    <th width="33%">博士问答</th>
    <th width="33%">队伍优化</th>
    <th width="34%">创作工坊</th>
  </tr>
  <tr>
    <td align="center"><a href="docs/media/rag.png"><img src="docs/media/rag.png" alt="R2 列出第一世代的 12 只火属性宝可梦，展开执行轨迹" width="100%"></a></td>
    <td align="center"><a href="docs/media/team.png"><img src="docs/media/team.png" alt="遗传算法推荐的六名成员、三项评分和逐代收敛曲线" width="100%"></a></td>
    <td align="center"><a href="docs/media/workshop.png"><img src="docs/media/workshop.png" alt="创作工坊选取火焰、四足、幼年期，显示增强提示词和本地生成结果" width="100%"></a></td>
  </tr>
  <tr>
    <td valign="top">展开执行过程，核对筛选条件和名单。</td>
    <td valign="top">锁定成员，查看防御覆盖和进化曲线。</td>
    <td valign="top">编辑图鉴增强提示词，用本地模型出图。</td>
  </tr>
</table>

点击截图可查看原图。问答示例只使用本地证据。组队得分和工坊图像均来自单次实机演示，汇总结果见[实验记录](docs/research/README.md)。

**切换界面语言**　首次打开默认显示中文。在顶部或运行设置里选择 **中文 / EN** 即可切换，无需刷新。同一浏览器的同站点标签页会同步选择，并在下次打开时恢复。浏览器禁止本地存储时，选择仅对当前页面生效。

图鉴支持按中英文名称或编号搜索。问答仍按中文解析，英文界面的示例会提交对应的中文问题，回答和引用保留原文。

## 快速开始

克隆或下载源码后，在仓库根目录操作。需要 Python 3.11–3.13、Node.js 20.19+ 或 22.12+ 和 npm。首次安装依赖、下载图鉴数据及加载未缓存的立绘需要联网。

### Windows / PowerShell

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

安装脚本创建虚拟环境、安装依赖、构建前端并重建图鉴。再次启动只需运行 `start.ps1`。端口占用时可传入 `-Port 8766`。在 Windows 上复现实验或运行后端测试时，可用 `.\.venv\Scripts\python.exe` 代替下文的 `python`。

<details>
<summary><strong>Linux / macOS 启动命令</strong></summary>

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/build_data.py
cd frontend
npm ci
npm run build
cd ..
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
```

</details>

打开 [本地图鉴](http://127.0.0.1:8765) 或 [API 文档](http://127.0.0.1:8765/docs)。切换到「问答」，选择 R1 或 R2，试试下面三题。

| 输入 | 可以核对的结果 |
|---|---|
| 皮卡丘的种族值是多少？ | 六项分别为 35、55、40、50、50、90，合计 **320** |
| 列出第一世代所有火属性宝可梦 | 检查两个属性槽，按全国编号去重，共 **12 只** |
| 水和地面双属性弱什么？ | 草属性伤害 **4 倍**，电属性伤害 **0 倍** |

只想核对实验数字时，直接运行 `python docs/research/summarize.py` 即可。基础汇总只用 Python 标准库，无需启动应用或下载模型。

## 系统架构

![React 通过 FastAPI 访问从 PokéAPI 快照构建的 SQLite 数据库，分别执行图鉴问答、队伍优化和提示词构造](docs/media/architecture.svg)

**数据从哪里来？** [固定版本的 PokéAPI](https://github.com/PokeAPI/pokeapi/tree/2bf639e5572812a67d2b94903fdcb9d095f5aeb2/data/v2/csv) 提供第 1–9 世代、全国编号 1–1025 的默认形态。SQLite 字段、NetworkX 进化图、属性规则和检索文本共享这份快照。文档库含 1,025 篇物种事实、1,025 篇图鉴描述和 284 篇特性说明。

**为什么要区分检索和计算？** 取最相似的六篇文本能找到相关描述，却未必列全 12 个成员。问题引擎把世代、属性等条件交给 SQL 筛选，按进化关系遍历图，用两个单属性倍率的乘积计算双属性防御。语言模型可根据证据补充解释，未配置或调用失败时仍可查看程序结果。

**图鉴如何参与生成？** 工坊按主题选取最多三段描述，用词表提取火焰、尾巴、甲壳等线索。用户可以比较原始与增强提示词，再交给独立的 SD 1.5 进程。创作记录与事实图鉴分开保存。

<details>
<summary>数据版本、适用范围与本地存储</summary>

- `scripts/build_data.py` 生成 `data/pokedex.sqlite` 和 `data/manifest.json`，记录来源、下载时间和哈希。中文描述缺失时回退到英文并标记语言。
- 英文图鉴介绍和特性说明来自同一版本的 `data/raw/<commit>/`。只部署 SQLite 时仍可浏览图鉴，缺失的英文说明会沿用数据库原文。
- 图鉴只覆盖默认形态。进化图没有收录全部进化条件。防御倍率只考虑基础属性，未模拟招式、特性、道具、天气或太晶化。
- 界面立绘来自 [PokéAPI/sprites](https://github.com/PokeAPI/sprites)，按需缓存到 `data/artwork/`。立绘上游使用可变分支，与固定 CSV 快照分开管理。
- 队伍、收藏和浏览记录保存在当前浏览器。问答逐条独立处理，刷新页面后不保留对话。

</details>

[系统设计与版本差异](docs/architecture.md) · [问题引擎](backend/engine.py) · [组队算法](backend/team_optimizer.py) · [提示词构造](backend/creation_prompts.py)

## 实验结果

### 问答有多少题能自动核对？

[240 道题及标准答案](research/rag/questions.jsonl)涵盖事实、关系和规则三类，每类 20 道开发题、60 道测试题。首轮测试让三种模式各回答相同的 180 题，得到 540 条记录。

![每组 180 题，R0 通过 50、未通过 1、未评分 129；R1 和 R2 各通过 173、未通过 7、未评分 0](docs/media/rag-evaluation.svg)

- **R0** 从最多六篇检索文本生成回答。评分器能从 51 条回答中提取可核对字段，其中 50 条通过。其余 129 条保留为未评分。
- **R1** 执行完整查询和规则计算。**R2** 在列举时每批最多读取 64 条，按物种编号去重，再核对返回数量。两组均有 **173/180** 题通过，30 道枚举题的宏平均 F1 均为 **0.900**。首轮没有观察到分批核对带来的额外收益。
- 三组**共同可核对的 51 题**中，R0、R1、R2 分别通过 50、51、51 题，其中没有规则题。R0 核对文本抽取结果，R1 和 R2 核对程序执行结果，不能据此给三组完整回答的准确率排名。

首轮的 7 道失败题已用于修正解析器。上图保留修正前的首轮结果，最终回答的人工评审和逐项引用核对仍待补充。

[评测指南](research/README.md) · [逐题记录](docs/research/rag-execution.csv) · [评分脚本](research/rag/scoring_v2.py)

### 遗传算法组队

在三个候选范围内，遗传算法的平均得分都高于等预算随机搜索，仅在第一世代场景高于贪心。分数衡量基础防御互补和种族值，不能换算成对战胜率。

| 候选范围 | 遗传算法 | 随机搜索 | 贪心 |
|---|---:|---:|---:|
| 排除传说与幻 | 95.151 ± 0.400 | 92.256 ± 0.476 | **95.671** |
| 第一世代首次登场 | **93.379 ± 0.203** | 90.880 ± 0.708 | 93.084 |
| 锁定皮卡丘、喷火龙和巨沼怪 | 93.424 ± 0.278 | 92.603 ± 0.305 | **93.571** |

遗传算法与随机搜索各用 20 个种子，每轮评价 7,880 支队伍。表中列出均值 ± 样本标准差。贪心每个场景运行一次，评价次数见[组队汇总表](docs/research/team-summary.csv)。

<details>
<summary>查看适应度公式、参数和复现命令</summary>

染色体为六个不重复的宝可梦编号。默认排除传说和幻之宝可梦，可筛选首次登场世代、允许特殊物种或锁定已有成员。

```text
F = 100 × [0.50 C + 0.25 (1 − W) + 0.25 S]
C = 至少有一名队员抵抗或免疫的攻击属性数量 / 18
W = max(0, 同一属性下最多弱点人数 − 2) / 4
S = 六名队员种族值总和 / (6 × 720)
```

种群 80、进化 100 代、三人锦标赛、精英保留 2、交叉概率 0.9、每个后代变异概率 0.2，默认随机种子 42。通常运行评价 7,880 支队伍，重复队伍计入预算；队伍唯一确定时只评分。2 倍和 4 倍弱点在人数中均计一人，矩阵保留实际倍率。

接口为 `POST /api/team/optimize`，输入字段为 `generation`、`include_special`、`locked_ids` 和 `seed`。相同数据、条件和种子得到相同结果。

重新运行三种方法并绘制对照图。

```bash
python -m pip install -r requirements-experiments.txt
python scripts/run_team_experiments.py --output results/genetic-team
```

</details>

### LoRA 和提示词扩写能否提高图文相似度？

SD 1.5 在 667 条训练样本上完成 1,500 步 UNet LoRA 微调。按 4 条独立验证提示的 AI 评分，选用第 500 步检查点。四组共用 24 条需求和 3 个种子，288 次输出中 21 次被过滤，267 次可评分。

| 模型 | 原始提示词 | 检索增强提示词 |
|---|---:|---:|
| SD 1.5 | G0 · 0.3487 | G1 · 0.3436 |
| SD 1.5 + LoRA | G2 · 0.3500 | G3 · 0.3434 |

只有 **9 条需求**在四组、三个种子下都能评分。表中列出这 9 条需求的 CLIP 余弦相似度均值，每条需求先对三个种子求平均。下图的点表示配对均值差，横线表示按需求重采样 10,000 次得到的 95% 区间。

![原始提示和增强提示下，LoRA 对 CLIP 的平均影响分别为正 0.001251 和负 0.000238。四个配对区间均包含零](docs/media/clip-pairs.svg)

**四个区间均包含零。** 这次实验尚不能确认 LoRA 或提示词扩写带来稳定提升。CLIP 反映图文相似度，无法直接判断属性正确性或画面质量。人工盲评仍待补充。

[训练与评估指南](pokemon-lora/README.md) · [逐图评分](docs/research/image-scores.csv) · [完整统计与局限](docs/research/README.md)

<details>
<summary>离线复算问答、训练与生成指标</summary>

```bash
python docs/research/summarize.py
# 复算配对区间需安装 NumPy
python docs/research/summarize.py --bootstrap
```

脚本读取仓库内的匿名 CSV，不访问模型或网络。组队实验可用上面的独立脚本重跑。

</details>

## 可选模型

### 语义检索

默认使用字符 TF-IDF。在项目虚拟环境中执行以下命令可启用本地 E5 + FAISS。

```bash
python -m pip install -r requirements-semantic.txt
python scripts/build_embeddings.py --allow-download
```

该命令明确允许下载固定版本的 `intfloat/multilingual-e5-small`，构建 384 维索引并记录文件哈希。模型加载失败时界面会明确显示回退检索方式。

### 外部聊天模型

Windows 使用 `start.ps1` 时，可复制 [config.example.json](config.example.json) 为 `config.local.json`，在本机填写接口地址、模型名和密钥。脚本优先读取非空配置。直接启动 Uvicorn 时，请设置 `POKE_LLM_BASE_URL`、`POKE_LLM_MODEL` 和 `POKE_LLM_API_KEY` 环境变量。

远端接口使用 HTTPS；本机回环地址可使用 HTTP。不要把密钥放入 URL、前端代码或 Git 提交中。未配置或调用失败时，系统保留程序结果与证据。启用外部服务会向所选服务商发送问题和检索片段，并可能产生费用。

### 本地图像生成与 LoRA

图像生成采用独立 Python 环境，需要可用的 CUDA PyTorch、相应显存和数 GB 模型下载空间。先按 [PyTorch 官方安装指引](https://pytorch.org/get-started/locally/) 准备 GPU 环境，再根据 [生成模型的独立许可](THIRD_PARTY_NOTICES.md) 决定是否下载。

Windows 可将已有 CUDA PyTorch 环境的 Python 显式传给安装脚本：

```powershell
powershell -ExecutionPolicy Bypass -File .\setup-generation.ps1 -BasePython (Get-Command python).Source -DownloadModel -VerifyImage
```

默认目录为 `.venv-generation/` 和 `data/models/sd15/`；自定义路径时按 `config.generation.example.json` 填写本机配置。脚本会执行真实单图探测，界面的可用状态取决于模型文件和探测结果。LoRA 接入脚本 `scripts/import_lora.py --help` 要求兼容基础模型的部署包和 SHA-256；本仓库不附带已训练权重，也不声称克隆后即有可用 LoRA。

## 开发与测试

FastAPI 提供构建后的前端和同源 API。在 `frontend` 目录执行 `npm run dev` 可单独启动 Vite，开发服务器会将 `/api` 请求转发至本机 8765 端口。公网部署参见[部署指南](deploy/README.md)。

<details>
<summary>回归测试与仓库目录</summary>

先完成依赖安装和数据构建，再从仓库根目录执行以下命令。

```bash
python -c "from pathlib import Path; Path('.tmp').mkdir(exist_ok=True)"
python -m pytest tests -q --basetemp=.tmp/pytest
cd frontend
npm test
npm run build
```

以上测试用于检查功能和约束。`--basetemp` 指定 pytest 可能清理的专用目录，请勿指向个人文件夹。

| 路径 | 用途 |
|---|---|
| `backend/` | 图鉴查询、检索、模型适配、属性规则和遗传算法 |
| `frontend/src/` | React 界面、状态管理及前端测试 |
| `scripts/` | 数据重建、可选模型准备与组队对照实验 |
| `research/rag/` | 问答题库、独立参考答案计算和评分规则 |
| `pokemon-lora/` | 图文清洗、审核回放、训练、恢复、盲评和权重导出 |
| `docs/research/` | 匿名指标、样本数、分析脚本和解释范围 |
| `tests/` | 后端、题库和评分回归测试 |
| `deploy/` | 通用轻量服务器配置与说明 |
| `config*.example.json` | 本机配置模板 |

</details>

## 开源许可

本项目自有源代码采用 [MIT License](LICENSE)。[图文审核补充标注](pokemon-lora/configs/ai-review-delta.json)单独采用 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/)。宝可梦名称、形象、第三方数据、依赖和模型保留各自的授权条件，详见[第三方声明](THIRD_PARTY_NOTICES.md)。本项目为非官方学习与研究项目，与相关权利人无隶属或背书关系。

仓库提供界面截图和匿名实验统计，未打包图鉴数据库、立绘素材集、训练图片、模型权重或原始会话。报告问题时请先删除密钥、个人路径和用户内容。安全问题参见 [SECURITY.md](SECURITY.md)。
