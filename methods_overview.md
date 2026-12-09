# GACC-Bench d.2 十组方法总览

统一运行入口：`uv run --locked gacc-d2-official`（工作目录 `code/`，百炼兼容模式，模型默认 `deepseek-v4.1-flash`，`.env` 已配）。
本文档覆盖最终 10 组方法：4 类压缩策略的 8 个版本 + 2 个参照条件（baseline / topline）。

## 1. 十组方法总览表

压缩 LLM 调用数按「每 goal、预算数 $B$、重复数 $R$」计；摘要类每条件最多 1 次超长重写（下表以「初始 + 重写上限」表示）。

| # | 组名 | 类别 | 机制一句话 | 版本要点 | prompt/规则版本号 | LLM 压缩调用数 |
|---|------|------|-----------|----------|------------------|----------------|
| 1 | `random_chunks` | compression | 种子化随机排列原文整块，贪心装入预算 | 冻结 v1 路径，零扰动 | `seeded_permutation_greedy_fit_v1` | $0$ |
| 2 | `relevant_chunks` v1 | compression | goal 词项 IDF 打分选原文整块 | `--selection-version v1`，冻结基线 | `goal_term_idf_greedy_fit_v1` | $0$ |
| 3 | `relevant_chunks` v2 | compression | BM25 式打分 + 句/词边界部分填充，确定性 | `--selection-version v2`，$k_1=1.2,\ b=0.5$ | `goal_term_bm25_partial_fit_v2` | $0$ |
| 4 | `relevant_chunks` v3 | compression | BM25 粗筛 + LLM 编号精排（只输出编号，正文逐字原文） | `--selection-version v3`（默认），run 级缓存每 goal 1 次，失败回退 v2 | `llm_rerank_bm25_shortlist_partial_fit_v3` / `d2-selection-v3` | $1$（跨预算、跨 repeat 共享） |
| 5 | `free_summary` v1 | compression | 自由 prose 摘要，一次生成 + 超限重写 1 次 + 前缀截断 | `--summary-version v1`（默认），冻结模板 | `d2-summary-v1` | $B\times R$（+ 至多 $B\times R$ 重写） |
| 6 | `free_summary` v2 | compression | 优先级证据重建：全源扫描、结论前置、85% 软目标 | `--summary-version v2` | `d2-free-summary-v2` | $B\times R$（+ 至多 $B\times R$ 重写） |
| 7 | `structured_summary` v1 | compression | 四标题（Facts/Rules/Conditions/Exceptions）结构化摘要 | `--summary-version v1`（默认），冻结模板 | `d2-summary-v1` | $B\times R$（+ 至多 $B\times R$ 重写） |
| 8 | `structured_summary` v2 | compression | draft.md 四节规则布局：R1 单规则 + F1/F2… key=value 事实 + METRIC 对比行 | `--summary-version v2`，仅格式段替换，外层模板与 v1 一致 | `d2-structured-summary-v2` | $B\times R$（+ 至多 $B\times R$ 重写） |
| 9 | `no_context` | baseline | 空记忆参照：reader 不收任何上下文直接答题 | `--include-no-context true`，`reference_condition=True`，ratio=0、budget_utilization=0 | 无 prompt | $0$ |
| 10 | `full_context` | topline | 完整未压缩上下文参照 | `--include-full-context true`，`reference_condition=True`，不压缩 | 无 prompt | $0$ |

参照条件（9/10）与任意压缩策略可在同一 run 组合；`--stage compression` 下参照条件不运行。

## 2. 每组运行命令（唯一确定的 CLI 组合）

通用部分（各组相同）：

```bash
uv run --locked gacc-d2-official \
  --input GACC-Bench/data/validation_new.jsonl \
  --budgets 5,10 --repeats 1
```

各组差异开关与独立输出目录（`--output` 每组必须不同，见 §5）：

| 组 | 差异参数 | 输出目录示例 |
|----|----------|--------------|
| random_chunks | `--strategies random_chunks` | `runs/random_valnew` |
| relevant_chunks v1 | `--strategies relevant_chunks --selection-version v1` | `runs/relevant_v1_valnew` |
| relevant_chunks v2 | `--strategies relevant_chunks --selection-version v2` | `runs/relevant_v2_valnew` |
| relevant_chunks v3 | `--strategies relevant_chunks --selection-version v3` | `runs/relevant_v3_valnew` |
| free_summary v1 | `--strategies free_summary --summary-version v1` | `runs/free_v1_valnew` |
| free_summary v2 | `--strategies free_summary --summary-version v2` | `runs/free_v2_valnew` |
| structured_summary v1 | `--strategies structured_summary --summary-version v1` | `runs/structured_v1_valnew` |
| structured_summary v2 | `--strategies structured_summary --summary-version v2` | `runs/structured_v2_valnew` |
| no_context | `--strategies random_chunks --include-no-context true` | `runs/no_context_valnew` |
| full_context | `--strategies random_chunks --include-full-context true` | `runs/full_context_valnew` |

完整示例（structured v2）：

```bash
uv run --locked gacc-d2-official \
  --input GACC-Bench/data/validation_new.jsonl \
  --strategies structured_summary --summary-version v2 \
  --budgets 5,10 --repeats 1 --output runs/structured_v2_valnew
```

说明：
- 参照条件本身不占 `--strategies` 名额，需挂一个最小策略（如 `random_chunks`，0 次压缩调用）承载 run；也可与任意压缩策略同 run，例如 `--strategies free_summary --summary-version v2 --include-no-context true --include-full-context true` 一次得到 3 个条件族。
- 只跑参照条件对比时可用 `--strategies random_chunks --include-no-context true --include-full-context true`。
- 任意组合加 `--dry-run` 可打印调用预估，不发起请求。

## 3. 版本开关语义

- `--selection-version {v1,v2,v3}`（默认 v3）：**只作用于 `relevant_chunks`**。v1 冻结 IDF 整块基线；v2 确定性 BM25 + 部分填充（强制 0 次 LLM）；v3 在 v2 之上加 LLM 编号精排（每 goal 1 次，run 级缓存跨预算/跨 repeat 共享，解析或调用失败回退 v2 序）。对其它策略无影响。
- `--summary-version {v1,v2}`（默认 v1）：**同时作用于 `free_summary` 与 `structured_summary`，各用自己的版本模板**：
  - v1：两者都用冻结的 `d2-summary-v1` 外层模板（格式段分别为自由 prose / 四标题）；
  - v2：free 用 `d2-free-summary-v2`（优先级证据重建，独立模板）；structured 用 `d2-structured-summary-v2`（v1 外层模板 + draft.md 格式段）。
  - 对 chunks 类与参照条件无影响。
- 元数据回显：记忆产物 `prompt_version` 记实际生效版本（structured v2 记 `d2-structured-summary-v2`）；dry-run plan 在策略含 free/structured 时分别回显 `free_summary_version` / `structured_summary_version`。
- `--include-no-context` / `--include-full-context`（默认 false）：仅 `--stage all` 生效，各自追加 1 个参照条件。

### 模板指纹（sha256，固定输入渲染）

| 模板 | initial | rewrite |
|------|---------|---------|
| free v1（冻结） | `bba30d4d…` | `290e73c6…` |
| free v2（冻结） | `840fc860…` | `ffec1dbc…` |
| structured v1（冻结） | `2ddc80cd…` | `e4189e9f…` |
| structured v2（本次新增） | `354c5188…` | `f59ca105…` |

`summary_versions.py` 相对 DRL 冻结版（sha `559b9833`）的本地扩展：新增 `STRUCTURED_V2 = "d2-structured-summary-v2"` 与 draft.md 格式段常量；`effective_version` 不再把 structured 在 v2 下回落 v1，而是路由到 structured 自己的 v2；free_summary 的 v1/v2 模板与路由逐字节不变。structured v2 格式段与 `draft.md` 三引号内提示词本体逐字节一致（去掉 Python 字典包装，无其它取舍）。

## 4. 预算、打分与调用预估公式

预算（cl100k_base，与官方一致）：

$$\mathrm{limit\_tokens}=\max\!\left(1,\ \lfloor \mathrm{source\_tokens}\times r\rfloor\right),\quad r\in\{5\%,10\%\}$$

v2/v3 BM25 式打分（$N$ 为候选块数，$df_t$ 为含词项 $t$ 的块数，$f_{t,d}$ 为词频，$|d|$ 为块词项数）：

$$\mathrm{IDF}(t)=\log\!\left(1+\frac{N-df_t+0.5}{df_t+0.5}\right),\qquad
\mathrm{score}(q,d)=\sum_{t\in q}\mathrm{IDF}(t)\cdot\frac{f_{t,d}\,(k_1+1)}{f_{t,d}+k_1\left(1-b+b\cdot\frac{|d|}{\mathrm{avgdl}}\right)}$$

其中 $k_1=1.2$、$b=0.5$（`--bm25-b` 可调，进 manifest 指纹）。

dry-run 调用预估（$Q$ 题数、$G$ goal 数、$S$ 策略数、$B$ 预算数、$R$ repeats、$C$ 参照条件数）：

$$\mathrm{reader\_calls}=\mathrm{judge\_calls}=Q\times(S\times B+C)\times R$$

压缩调用：摘要类 $G\times B\times R$（每摘要策略）；v3 精排 $G$（每 goal 1 次，不乘 $B$、$R$）；其余为 $0$。参照条件每条件 reader/judge 各 $Q\times R$ 次（与预算数无关，空记忆/全文不随预算变化）。

## 5. 输出目录纪律

- **每组方法独立输出目录**：`run_manifest.json` 记录完整 config（含 `selection_version`、`prompt_version`、`include_no_context` 等）并派生 `run_fingerprint`；异配置复用同一目录会被直接拒绝。不要为省目录而混跑不同版本。
- 参照条件产物树与压缩策略并列且互不冲突：`repeat_XXX/<strategy>/…`、`repeat_XXX/full_context/…`、`repeat_XXX/no_context/…`（空记忆产物在 `no_context/memories/0%`，ratio=0）；`reports/summary.json` 中压缩条件键为 `<strategy>@<budget>%`，参照条件键为 `full_context` / `no_context`。
- 冒烟目录（`runs/smoke_structured_v2`、`runs/smoke_refs`）已在独立核验通过后清理。
- 禁改 `GACC-Bench/` 官方源码与 `DRL_Project/`；所有本地扩展只落在 `src/gacc_memory/`。