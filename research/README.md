# 中文图鉴问答评测

[精简题库](rag/questions.jsonl) 收录 240 题。每行一条 JSON，保留题号、题面、语义条件、执行标准答案 `gold` 和用户可见答案的最低要求 `answer_gold`。例如防御题的执行标准包括 18 种攻击属性的倍率，可见答案允许省略中性倍率。队伍题只计算基础属性防御，特性、招式、天气和道具均不参与计算。

| 类别 | 开发 | 测试 | 合计 |
| --- | ---: | ---: | ---: |
| 事实 | 20 | 60 | 80 |
| 关系与枚举 | 20 | 60 | 80 |
| 属性与队伍规则 | 20 | 60 | 80 |
| 合计 | 60 | 180 | 240 |

枚举题属于关系类，其中开发 10 题、测试 30 题。同一语义条件和同组题目不能跨划分。题目和答案均已公开，适合复现和回归测试。评估新系统的泛化能力时应另外准备未使用过的题目。

## 准备与离线运行

在仓库根目录激活项目虚拟环境，按[安装说明](../README.md)安装依赖。如果尚未构建图鉴，先执行 `python scripts/build_data.py`。这会从固定的 [PokéAPI 快照](https://github.com/PokeAPI/pokeapi/tree/2bf639e5572812a67d2b94903fdcb9d095f5aeb2/data/v2/csv) 准备 CSV 和 SQLite 数据库。

```bash
python scripts/build_rag_benchmark.py prepare
python scripts/build_rag_benchmark.py validate
python scripts/run_rag_benchmark.py --split dev --modes R0 R1 R2 --output results/rag-dev
```

`prepare` 从 CSV 重新计算 v1 题库，再按公开题面与四道替换题的条件生成 v2。构建过程逐题比对参考答案，补充来源和评分规则，并在 `data/benchmarks/` 下生成两版题库、修订记录与空白审核表。默认评测和校验使用 `benchmark-v2`。重新构建时可指定空目录，例如 `prepare --output data/another-bank`。随后使用 `validate --output data/another-bank/benchmark-v2` 进行校验，运行评测时用 `--benchmark data/another-bank/benchmark-v2` 指定版本。

离线开发运行处理 60 题、3 种模式，共 180 条回答。可用 `--limit 3` 快速检查文件流程。每次运行请选用新的结果目录。没有聊天模型时，R0 只展示检索资料。可选的 E5 索引和聊天接口按[项目说明](../README.md)配置，运行记录中的 `retriever` 标明实际检索方式。显式添加 `--llm` 才会启用聊天模型，外部服务会接收问题与检索内容，并可能收费。

## 如何解读结果

| 模式 | 执行方式 |
| --- | --- |
| R0 | 取相似度最高的 6 条文本，启用聊天模型后基于文本回答 |
| R1 | 解析条件，执行完整的结构化查询、关系遍历和规则计算 |
| R2 | 列举时分批读取结果，按物种编号去重，核对返回数量与预期数量 |

R1 已完整时，两种结构化模式可以得出相同结果。数量一致也不能排除条件解析错误。不同模式的自动评分覆盖范围可能不同，查看 `summary.json` 时请同时核对覆盖数、执行通过数和人工审核覆盖率。

`run.json` 记录版本、检索器及文件哈希，`responses.jsonl` 保留回答与内部核对结果。按 `answer_and_citation_review.csv` 逐条审阅完整回答和引用后，可执行下列命令生成新的审核汇总。

```bash
python scripts/run_rag_benchmark.py --review-only --output results/rag-dev
```

## 测试集与审核

公开版会生成待审核的草案。请在本地完成 `data/benchmarks/benchmark-v2/human_review.csv` 中全部 240 题的审核，填写 `approved`、`reviewer` 和带时区的 UTC 时间 `reviewed_at_utc`。确认审核完成且已配置聊天模型后，可按以下步骤封存并运行。完整对照共 540 条回答，请事先估算接口费用。

```bash
python scripts/build_rag_benchmark.py seal
python scripts/run_rag_benchmark.py --split test --allow-test --llm --output results/rag-test
```

代码另保留独立 AI 审查记录的校验逻辑。该模式要求已封存的 AI 审核数据，并额外指定 `--allow-ai-reviewed-test`。此仓库不提供历史审核签署、原始模型请求或私人审核记录。题库审核与最终回答评分相互独立，AI 审查不能代替人工评分。

模型调用日志、审核记录和缓存可能含有原始对话或审核人信息，请保留在被 Git 忽略的 `results/` 与 `data/` 下。题库使用的物种名称和第三方数据遵循[第三方声明](../THIRD_PARTY_NOTICES.md)。
