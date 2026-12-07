# GACC-Bench d.2 实验运行代码

本目录只保留当前 d.2 实验所需的运行代码：四种等预算记忆策略，以及官方 GACC-Bench Reader / Judge 适配流程。

## 运行要求

- Python 3.9，由 uv 根据 `.python-version` 和 `uv.lock` 管理。
- 本地 `.env` 中配置 `OPENCODE_API_KEY`；该文件不进入版本控制。
- Compressor、Reader、Judge 默认统一使用 `deepseek-v4.1-flash`。
- 输入为 `GACC-Bench/data/GACC-Bench-testmini.jsonl`：62 个源上下文、124 个目标、651 个问题。

同步环境并检查运行计划：

```bash
uv sync --locked
uv run --locked gacc-d2-official --dry-run --limit 1
```

## 小规模真实试跑

```bash
uv run --locked gacc-d2-official \
  --limit 1 \
  --repeats 1 \
  --budgets 5,10 \
  --include-full-context true \
  --workers 8 \
  --qps 2 \
  --output runs/d2_official_smoke_flash
```

该试跑包含 1 个目标、5 个问题、8 个四策略记忆产物和完整上下文参考，计划进行 4 次初始摘要、45 次 Reader 和 45 次 Judge 调用；摘要重写会额外增加调用。

## 全量 testmini 实验

```bash
uv run --locked gacc-d2-official \
  --limit 0 \
  --repeats 3 \
  --budgets 5,10 \
  --include-full-context true \
  --workers 8 \
  --qps 2 \
  --output runs/d2_official_full_flash
```

全量配置计划产生 2,976 个四策略记忆产物、1,488 次初始摘要调用、17,577 次 Reader 调用和 17,577 次 Judge 调用。运行前应检查 API 配额；相同配置可用相同输出目录断点续跑，配置变化时必须使用新目录。

只构建记忆、不运行 Reader / Judge：

```bash
uv run --locked gacc-d2-official \
  --stage compression \
  --limit 0 \
  --repeats 3 \
  --output runs/d2_compression_flash
```

## 策略与产物

- `random_chunks`：可复现随机原文片段。
- `relevant_chunks`：按冻结的目标词项 / IDF 规则选择原文片段。
- `free_summary`：自由摘要。
- `structured_summary`：事实与关系、规则、适用条件、例外四部分摘要。

所有策略共享 `cl100k_base` 和 `max(1, floor(source_tokens × ratio))` 预算；压缩器不能读取问题或参考答案。摘要超限时最多重写一次，仍超限则记录前缀截断审计。

每个策略和 repeat 在 `runs/<实验名>/repeat_NNN/<strategy>/` 下保存官方格式的 memories、answers、judgments 和 reports。总汇总位于 `runs/<实验名>/reports/summary.json`。

当前三种角色统一使用 flash，偏离官方论文固定的 DeepSeek-V4-Pro Reader/Judge，因此结果不能直接与官方结果表比较。
