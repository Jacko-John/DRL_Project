# test_new 十组方法正式测评报告

## 测评设定

- **评测集**：`GACC-Bench/data/test_new.jsonl`（context 级去泄漏切分后的测试集），100 goals / 50 contexts / 518 题。最大 context 为 `Loong_d555c2dbf54f066c`，**214,415 token**（cl100k_base；任务描述中曾记为 LongBench-v2_c0429e20126d1e29，实测该 id 不在 test_new 中，最长 context 实属 Loong，token 数一致）。
- **数据集分布**（goals / contexts / 题数）：

| 数据集 | goals | contexts | 题数 |
|---|---|---|---|
| HELMET | 12 | 6 | 61 |
| LEval | 26 | 13 | 148 |
| LongBench-v2 | 2 | 1 | 8 |
| LongCodeBench | 18 | 9 | 95 |
| Loong | 10 | 5 | 53 |
| MeetingBank | 22 | 11 | 102 |
| SWE-agent | 10 | 5 | 51 |
| **合计** | **100** | **50** | **518** |

- **预算**：$r\in\{5\%,10\%\}$，$\mathrm{limit\_tokens}=\max(1,\lfloor \mathrm{source\_tokens}\times r\rfloor)$（cl100k_base，与官方一致）。
- **repeats**：1（repeat_000）。
- **模型**：compressor / reader / judge 三角色统一 `deepseek-v4.1-flash`，**thinking off**（`GACC_ENABLE_THINKING=false`），端点为百炼兼容模式（token-plan compatible-mode，URL 与密钥仅由 `.env` 持有，dry-run plan 已核对键来源均为 `.env`，shell 无残留 `OPENCODE_*` export）。
- **入口**：`uv run --locked gacc-d2-official`，代码冻结（禁改 `src/`、`GACC-Bench/` 官方源码、prompts、summary_versions），失败题计入分母口径按官方 `evaluate.py` 现状。
- **指标**（官方 `evaluate.py` 口径）：$\mathrm{micro}=\dfrac{\text{正确题数}}{\text{planned 题数}}$（reader 失败题计 0 分且留在分母）；$\mathrm{macro}=\dfrac{\text{全部题答对的 goal 数}}{\text{planned goal 数}}$（goal 级全对率）。均直接从 `reports/summary.json` / metrics 读取，不手算。

### 10 组方法与输出目录命名约定

约定：`runs/<组名>_testnew_ds`（每组独立目录，异配置禁止复用；实际目录以各 run 的 `run_manifest.json` 为准）。

| # | 组 | CLI 差异参数 | 输出目录 |
|---|---|---|---|
| 1 | random_chunks + no_context + full_context（本 run，3 条件族） | `--strategies random_chunks --include-no-context true --include-full-context true` | `runs/random_refs_testnew_ds` |
| 2 | relevant_chunks v1 | `--strategies relevant_chunks --selection-version v1` | `runs/relevant_v1_testnew_ds` |
| 3 | relevant_chunks v2 | `--strategies relevant_chunks --selection-version v2` | `runs/relevant_v2_testnew_ds` |
| 4 | relevant_chunks v3 | `--strategies relevant_chunks --selection-version v3` | `runs/relevant_v3_testnew_ds` |
| 5 | free_summary v1 | `--strategies free_summary --summary-version v1` | `runs/free_v1_testnew_ds` |
| 6 | free_summary v2 | `--strategies free_summary --summary-version v2` | `runs/free_v2_testnew_ds` |
| 7 | structured_summary v1 | `--strategies structured_summary --summary-version v1` | `runs/structured_v1_testnew_ds` |
| 8 | structured_summary v2 | `--strategies structured_summary --summary-version v2` | `runs/structured_v2_testnew_ds` |

参照条件 no_context（baseline，空记忆）与 full_context（topline，完整上下文）不随预算重复：每参照条件 reader/judge 各 = 题数 518；压缩条件 reader/judge 各 = $518\times 2$ 预算。`summary.json` 中压缩条件键为 `<strategy>@<budget>%`，参照条件键为 `no_context` / `full_context`。

### 可比性说明

本轮 test_new 结果与旧 `hy4`（HunYuan）及 `validation_new`（deepseek）历史结果**不可比**：评测集不同（test_new 为 context 级去泄漏后的测试切分，题目与 context 均不同于 validation_new）、模型不同（相对 hy4 系列）。只可在本轮 10 组之间横向比较。

### 长上下文冒烟结论（前置核验，已通过）

主 run 前用最长 context（`Loong_d555c2dbf54f066c`，214,415 token，1 goal / 7 题）做最小冒烟（`free_summary v1 @5% + full_context`，全新目录 `runs/smoke_longctx_testnew`）：

- **compressor**：214k 全文输入 ok，api_usage.prompt_tokens=212,625，一次生成 7,892 token 摘要（limit 10,720，within_budget=true，无重写无截断），延迟约 54.4s；
- **reader（full_context，记忆=全文）**：7 题全部 ok 非空；free_summary reader 7 题亦 ok；
- **judge**：14 次调用全部 ok。

结论：`deepseek-v4.1-flash` 在百炼端点对 214k 输入的 reader 与 compressor 均可用，full_context topline 与后续摘要组不受阻断。冒烟临时 jsonl 与 `runs/smoke_longctx_testnew` 已在通过后删除。

## 第 1 组 run：random_chunks / no_context / full_context

- **命令**：`uv run --locked gacc-d2-official --input GACC-Bench/data/test_new.jsonl --strategies random_chunks --include-no-context true --include-full-context true --budgets 5,10 --repeats 1 --output runs/random_refs_testnew_ds --compressor-model deepseek-v4.1-flash --reader-model deepseek-v4.1-flash --judge-model deepseek-v4.1-flash`
- **dry-run 核对**：518 题 / 100 goals / 50 contexts；reader_calls = judge_calls = 2072 = $518\times(1\times 2+2)$（random_chunks 1036 + no_context 518 + full_context 518）；压缩调用 0；enable_thinking=false；三角色 URL 均为百炼 compatible-mode。
- **状态**：已完成（`{"status": "ok", "completed_repeats": 1}`）。实际 reader 调用 2072（ok 2038 / failed 34），judge 调用 2038（全 ok；34 题 reader 失败后 judge 不调用，judgment 记 `reader failed`），compressor 调用 0（`api_calls/compressor.jsonl` 不存在）。运行历时约 13 小时（2026-12-08T16:53Z 首次 reader 调用 → 2026-12-09T06:02Z 末次 judge），期间端点出现间歇性挂起（详见下文异常记录）。

### 总体结果（repeats=1，失败题计入分母 518）

| 条件 | micro | macro | 正确题 | 失败题 | 全对 goal / 总 goal |
|---|---|---|---|---|---|
| random_chunks@5% | **1.93%**（10/518） | **0.00%** | 10 | 17 | 0/100 |
| random_chunks@10% | **5.21%**（27/518） | **0.00%** | 27 | 17 | 0/100 |
| no_context（baseline） | **0.19%**（1/518） | **0.00%** | 1 | 0 | 0/100 |
| full_context（topline） | **85.71%**（444/518） | **47.00%** | 444 | 0 | 47/100 |

口径说明（官方 `evaluate.py`）：$\mathrm{micro}=\frac{\text{正确题数}}{\text{planned 题数}}$，reader 失败题计 0 分且留在分母；$\mathrm{macro}=\frac{\text{全部题答对的 goal 数}}{\text{planned goal 数}}$（goal 级全对率，非逐 goal 准确率的平均）。random 两预算各有 17 题 reader 失败（@5% 涉及 13 个 goal、@10% 涉及 10 个 goal 含失败题）。

### 逐数据集 micro（macro 均为 goal 级全对率）

| 数据集（题数） | random@5% | random@10% | no_context | full_context |
|---|---|---|---|---|
| HELMET（61） | 0.00% | 1.64% | 0.00% | 85.25% |
| LEval（148） | 2.03% | 4.73% | 0.00% | 89.86% |
| LongBench-v2（8） | 0.00% | 0.00% | 0.00% | 100.00% |
| LongCodeBench（95） | 1.05% | 8.42% | 0.00% | 73.68% |
| Loong（53） | 1.89% | 3.77% | 0.00% | 83.02% |
| MeetingBank（102） | 0.00% | 2.94% | 0.00% | 86.27% |
| SWE-agent（51） | 9.80% | 11.76% | 1.96% | 96.08% |

full_context 逐数据集 macro：HELMET 50.0%、LEval 57.7%、LongBench-v2 100%、LongCodeBench 16.7%、Loong 20.0%、MeetingBank 50.0%、SWE-agent 80.0%。

### 调用计数与预算占用

- 记忆产物：random_chunks 200 份（100 goals × 2 预算）全部 status=ok、within_budget=true；no_context 100 份空记忆（ratio=0，memory 全空）；full_context 不落记忆产物，reader 直接收全文（reader 输入 prompt_tokens 最大 212,625，>100k 的调用共 22 次 = 两个超大 Loong context 的 12+10 题，与全文输入一致）。
- 预算占用（budget_utilization，random_chunks）：@5% 均值 **71.29%**（min 4.80% / max 100%）；@10% 均值 **84.66%**（min 21.13% / max 100%）。整块贪心装入导致小预算下碎片浪费更明显。
- verbatim 核验：200 份记忆全部等于所选原文块按原文位置拼接（`join_in_source_order`）；其中 190 份为完整块，10 份（@5% 8 份、@10% 2 份）末块因 `no_complete_chunk_fits` 做 cl100k token 前缀截断（truncations 有完整记录，保留文本仍为原文逐字前缀，无任何生成改写）。按截断记录还原后 200/200 逐字匹配。
- 参照条件不随预算重复：no_context / full_context 各 518 题 reader+judge，与预算数无关 ✓。

### baseline 与 topline 分离

no_context micro 0.19%（仅 SWE-agent 1 题猜对）≈ 0，符合“无上下文几乎不可答”的基准预期；full_context micro 85.71% / macro 47.00% 显著高，topline 有效。random_chunks（1.93% / 5.21%）远高于 baseline 但远低于 topline，说明随机原文片段只保留极少可用证据；10% 预算约为 5% 的 2.7 倍 micro，预算敏感性明显。后续 8 个压缩版本的结果应落在 (random, full_context) 区间内才有意义。

### 异常记录（34 题 reader 失败，均为端点瞬时故障）

- 失败分布：@5% 17 题（LongCodeBench 10、SWE-agent 4、MeetingBank 2、LongBench-v2 1）；@10% 17 题（Loong 7、LEval 6、HELMET 4）。错误类型：`The read operation timed out`（600s 读超时）24 题、`[Errno 54] Connection reset by peer` 10 题；均经冻结代码内置重试（max_attempts=4）后仍失败，按官方口径计 0 分入分母。
- 运行中段（约 2026-12-09T03:29–05:30Z）端点曾对该 run 的请求间歇性挂起约 1–2 小时；期间用独立小请求（11 token，0.7s）与中输入（8.9k token，1.1s）探测均正常，确认端点本身可用、非代码故障，故未中止；随后 run 自行恢复并跑完。no_context 与 full_context（含全部 214k/146k 全文输入）0 失败。
- 对结果解读的影响：random 两预算各 17 题（3.3%）计 0 分，若这些题与已评测题正确率同分布，micro 低估幅度约 0.06–0.17 个百分点，不改变任何结论；后续 run 若复现同类挂起，按相同口径记录即可。

## 第 2 组 run：relevant_chunks v1

- **命令**：`uv run --locked gacc-d2-official --input GACC-Bench/data/test_new.jsonl --strategies relevant_chunks --selection-version v1 --budgets 5,10 --repeats 1 --output runs/selection_v1_testnew_ds --compressor-model deepseek-v4.1-flash --reader-model deepseek-v4.1-flash --judge-model deepseek-v4.1-flash`
- **输出目录**：`runs/selection_v1_testnew_ds`（本组实际目录，与命名表中的示例 `runs/relevant_v1_testnew_ds` 不同名，以本 run `run_manifest.json` 为准；`selection_version=v1` 已入 manifest 与 `run_fingerprint`）。
- **dry-run 核对**：518 题 / 100 goals / 50 contexts；`selection_version=v1`；压缩调用 0（`initial_summary_llm_calls=0`、`selection_llm_calls_estimate=0`、`compressor_calls_estimate=0`）；reader_calls = judge_calls = 1036 = $518\times 2$ 预算；`enable_thinking=false`；三角色 URL 均为百炼 compatible-mode；键来源核对 `OPENCODE_API_KEY`/`OPENCODE_BASE_URL`/`OPENCODE_MODEL`/`GACC_ENABLE_THINKING` 均为 `.env`，shell 无 `OPENCODE_*` 残留 export（shell 中另有 `DASHSCOPE_API_KEY` 变量，冻结代码不读取该键，无影响）。
- **状态**：已完成（`{"status": "ok", "completed_repeats": 1}`）。实际 reader 调用 1036（**ok 1036 / failed 0**），judge 调用 1036（全 ok），compressor 调用 0（`api_calls/compressor.jsonl` 不存在）。answers/judgments 产物 @5% 与 @10% 各 518 份、全部 status=ok。运行历时约 **17 分钟**（2026-12-09T06:11:58Z 首次 reader → 06:29:14Z 末次 judge；reader 平均延迟 1.14s / 最大 4.19s），本次端点全程顺畅，未复现首组的挂起/超时。

### 总体结果（repeats=1，失败题 0，分母 518）

| 条件 | micro | macro | 正确题 | 失败题 | 全对 goal / 总 goal |
|---|---|---|---|---|---|
| relevant_chunks v1@5% | **5.02%**（26/518） | **0.00%** | 26 | 0 | 0/100 |
| relevant_chunks v1@10% | **9.85%**（51/518） | **1.00%** | 51 | 0 | 1/100 |

指标直接取自 `reports/summary.json` 与 `repeat_000/relevant_chunks/reports/metrics.json`（官方口径，$\mathrm{micro}=\frac{\text{正确题数}}{\text{planned 题数}}$，$\mathrm{macro}=\frac{\text{全对 goal 数}}{\text{planned goal 数}}$）。@10% 唯一全对 goal 为 `LongCodeBench_b2e4ed9302cc695f_g04`（4 题全对）。

### 逐数据集 micro（macro 除 LCB@10% 外均为 0）

| 数据集（题数） | v1@5% | v1@10% |
|---|---|---|
| HELMET（61） | 0.00% | 3.28% |
| LEval（148） | 2.70% | 8.11% |
| LongBench-v2（8） | 0.00% | 0.00% |
| LongCodeBench（95） | 9.47% | 11.58% |
| Loong（53） | 9.43% | 20.75% |
| MeetingBank（102） | 0.00% | 2.94% |
| SWE-agent（51） | 15.69% | 23.53% |

逐数据集观察：SWE-agent 与 Loong 收益最大（@10% 分别 23.53% / 20.75%），代码/文档类 goal 的词项与原文词法重合度高，IDF 选块能命中证据；LongCodeBench 次之（11.58%，并贡献唯一 macro 全对 goal）。HELMET / MeetingBank / LongBench-v2 几乎无收益（@5% 全 0，@10% ≤3.28%）：多跳聚合与会议叙述类问题的 goal 词项在全文中弥散，256-token 整块词法选块难以覆盖分散证据；LongBench-v2 仅 8 题且 full_context 也才 100%，样本过小。LEval 居中（8.11%）。所有数据集均远低于 full_context 对应值（73.68%–100%）。

### 调用计数与预算占用

- 记忆产物：200 份（100 goals × 2 预算）全部 status=ok、**within_budget=true（200/200）**；选块规则 200/200 为 `goal_term_idf_greedy_fit_v1`。
- 预算占用（budget_utilization）：@5% 均值 **72.73%**（min 4.80% / max 100%）；@10% 均值 **84.79%**（min 52.67% / max 100%）。与首组 random（71.29% / 84.66%）几乎一致——整块贪心装入的碎片浪费由块粒度决定，与选块排序基本无关。
- verbatim 核验：200/200 记忆按原文位置拼接（`join_in_source_order`）后与源 context **逐字符匹配**；其中 188 份为完整块，12 份（@5% 10 份、@10% 2 份）末块因 `no_complete_chunk_fits` 做 cl100k token 前缀截断（truncations 记录完整，保留文本仍为原文逐字前缀，无任何生成改写；产物 `verbatim=false` 标记仅指含截断块）。按截断记录还原后 200/200 逐字匹配 ✓。
- `zero_score_fallback`（goal 词项全零分回退顺序选块）共 4 份记忆：`Loong_97138569ad1985ef` 的 g01/g03 × 两预算，属冻结规则内行为，非异常。
- reader 输入 prompt_tokens 最大 **21,522**（最长 context `Loong_d555c2dbf54f066c` 214,415 token 的 @10% 预算侧），无 >100k 输入——与 random 组同为小输入，端点压力远低于 full_context。

### 与首组对照（random_chunks / no_context / full_context）

| 条件 | micro@5% | micro@10% | macro@5% | macro@10% |
|---|---|---|---|---|
| no_context（baseline） | 0.19% | 0.19% | 0.00% | 0.00% |
| random_chunks | 1.93% | 5.21% | 0.00% | 0.00% |
| **relevant_chunks v1** | **5.02%** | **9.85%** | **0.00%** | **1.00%** |
| full_context（topline） | 85.71% | 85.71% | 47.00% | 47.00% |

v1 符合预期区间：micro 高于 random（@5% 约 2.6 倍、@10% 约 1.9 倍）、远低于 full_context（@10% 9.85% vs 85.71%），且 macro 首次脱离 0（1/100）。词法 IDF 相关性选块相对随机有实质增益，但 5%/10% 预算下保留的原文证据仍只覆盖极少数题目的完整证据链。注意本组 failed=0 而 random 两预算各 17 题 reader 失败计 0 入分母，random 的真实 micro 略被低估（首组已估约 0.06–0.17 个百分点），不改变 v1 > random 的结论。10% 预算 micro 约为 5% 的 1.96 倍，预算敏感性与 random（2.7 倍）同向。

### 失败题与端点异常记录

本 run **0 题失败**（reader/judge 2072 次调用全 ok，无重试后失败记录），全程无端点挂起、无 600s 读超时、无连接重置；与首组（13 小时、34 题失败）形成对照，说明首组异常确系端点瞬时故障而非代码问题。首组约定的"失败题计 0 入分母"口径本组无需触发。

## 第 3 组 run：relevant_chunks v2

- **命令**：`uv run --locked gacc-d2-official --input GACC-Bench/data/test_new.jsonl --strategies relevant_chunks --selection-version v2 --budgets 5,10 --repeats 1 --output runs/selection_v2_testnew_ds --compressor-model deepseek-v4.1-flash --reader-model deepseek-v4.1-flash --judge-model deepseek-v4.1-flash`
- **输出目录**：`runs/selection_v2_testnew_ds`（全新目录，与命名表中示例 `runs/relevant_v2_testnew_ds` 不同名，以本 run `run_manifest.json` 为准；`selection_version=v2`、`bm25_b=0.5` 已入 manifest 与 `run_fingerprint`）。
- **机制**：句级细粒度切分（`sentence_merge_fine_v2`，64–128 token）+ BM25 式打分（$k_1=1.2,\ b=0.5$，停用词过滤）+ 三级部分填充（整块优先 → 句边界前缀 → 词边界前缀填满预算），确定性 0 次压缩 LLM 调用。
- **dry-run 核对**：518 题 / 100 goals / 50 contexts；`selection_version=v2`、`bm25_b=0.5`；压缩调用 0（`initial_summary_llm_calls=0`、`selection_llm_calls_estimate=0`、`compressor_calls_estimate=0`）；reader_calls = judge_calls = 1036 = $518\times 2$ 预算；`enable_thinking=false`；三角色 URL 均为百炼 compatible-mode；键来源 `OPENCODE_API_KEY`/`OPENCODE_BASE_URL`/`OPENCODE_MODEL`/`GACC_ENABLE_THINKING` 均为 `.env`，shell 无 `OPENCODE_*` 残留 export。
- **状态**：已完成（`{"status": "ok", "completed_repeats": 1}`）。实际 reader 调用 1036（**ok 1036 / failed 0**，平均延迟 1.13s / 最大 4.19s），judge 调用 1036（全 ok，平均 0.98s / 最大 3.71s），compressor 调用 0（`api_calls/compressor.jsonl` 不存在）。answers/judgments 产物 @5% 与 @10% 各 518 份、全部 status=ok。reader+judge 阶段历时约 **17 分钟**（2026-12-09T06:41:50Z 首次 reader → 06:59:06Z 末次 judge，另有约 2 分钟确定性记忆构建），端点全程顺畅，无挂起/超时/连接重置。

### 总体结果（repeats=1，失败题 0，分母 518）

| 条件 | micro | macro | 正确题 | 失败题 | 全对 goal / 总 goal |
|---|---|---|---|---|---|
| relevant_chunks v2@5% | **5.21%**（27/518） | **0.00%** | 27 | 0 | 0/100 |
| relevant_chunks v2@10% | **10.81%**（56/518） | **0.00%** | 56 | 0 | 0/100 |

指标直接取自 `reports/summary.json` 与 `repeat_000/relevant_chunks/reports/metrics.json`（官方口径，$\mathrm{micro}=\frac{\text{正确题数}}{\text{planned 题数}}$，$\mathrm{macro}=\frac{\text{全对 goal 数}}{\text{planned goal 数}}$）。注意 macro@10% 为 0：v1 唯一全对 goal `LongCodeBench_b2e4ed9302cc695f_g04`（4 题）在 v2 下 q020/q063 仍对、q040/q090 转错——细粒度重排使该 goal 的部分证据片段被替换，goal 级全对率对单题翻转极其敏感，属选块方差而非代码异常。

### 逐数据集 micro（macro 全部为 0）

| 数据集（题数） | v2@5% | v2@10% | v1@5%（对照） | v1@10%（对照） |
|---|---|---|---|---|
| HELMET（61） | 3.28% | 9.84% | 0.00% | 3.28% |
| LEval（148） | 2.03% | 6.08% | 2.70% | 8.11% |
| LongBench-v2（8） | 0.00% | 12.50% | 0.00% | 0.00% |
| LongCodeBench（95） | 12.63% | 15.79% | 9.47% | 11.58% |
| Loong（53） | 7.55% | 20.75% | 9.43% | 20.75% |
| MeetingBank（102） | 0.00% | 0.00% | 0.00% | 2.94% |
| SWE-agent（51） | 11.76% | 27.45% | 15.69% | 23.53% |

逐数据集观察：v2 相对 v1 有涨有跌——HELMET（两预算 +3.28/+6.56pp）、LongCodeBench（+3.16/+4.21pp）、SWE-agent@10%（+3.92pp，27.45% 为本组最高）、LongBench-v2@10%（0→12.50%，仅 1 题、样本过小）上涨；LEval（−0.67/−2.03pp）、Loong@5%（−1.88pp）、SWE-agent@5%（−3.93pp）、MeetingBank@10%（2.94%→0）回落；Loong@10% 持平（20.75%）。MeetingBank 两预算仍全 0：会议叙述类问题的 goal 词项在全文弥散，句级词法选块依旧无法覆盖分散证据。总体上细粒度 + BM25 重排改变了命中证据的分布，但净收益有限（见下）。

### 调用计数与预算占用（重点：三级部分填充的利用率修复）

- 记忆产物：200 份（100 goals × 2 预算）全部 status=ok、**within_budget=true（200/200）**；选块规则 200/200 为 `goal_term_bm25_partial_fit_v2`，切分规则 200/200 为 `sentence_merge_fine_v2`（64–128 token），`selection_mode=bm25_fallback`（v2 强制无 LLM，确定性路径，非异常回退）。
- 预算占用（budget_utilization）：@5% 均值 **99.95%**（min 99.22% / max 100%）；@10% 均值 **99.97%**（min 99.56% / max 100%）。对照 v1 的 **72.73% / 84.79%**，提升约 **+27.2 / +15.2 个百分点**，三级部分填充按设计把碎片浪费几乎清零：@5% 92/100、@10% 87/100 份记忆利用率 ≥99.99%。
- 部分填充计数：@5% 共 1735 次（均值 17.35 次/goal）、@10% 共 1968 次（均值 19.68 次/goal）；平均选中片段数 27.3 / 40.0 个（v1 为 256-token 整块，片段数少得多）。**token 前缀截断事件 0 份**（v1 有 12 份 `no_complete_chunk_fits` 截断）——预算总能被句/词边界前缀填满，无需回退到 v1 式截断。
- verbatim 核验：200/200 记忆按 `selected_chunks` 的 char 区间从源 context 取子串、按原文位置拼接后**逐字符匹配**；每个选中片段（含部分填充的句/词边界前缀）均为原文连续子串，无任何生成改写 ✓。
- `zero_score_fallback`（goal 词项全零分回退顺序选块）共 6 份：`Loong_97138569ad1985ef` g01/g03 × 两预算（与 v1 相同的 4 份）+ `LEval_20f2502199ccf22d_g01` × 两预算（v2 新增：停用词过滤后剩余 14 个 goal 词项在全部细粒度块中 BM25 得分为零）。均属冻结规则内行为，非异常。
- reader 输入 prompt_tokens 最大 **21,659**（略高于 v1 的 21,522，因利用率更高），无 >100k 输入；judge 输入含完整原文（官方 judge prompt 口径），prompt_tokens 最大 228,313、>100k 共 44 次，全部 ok。

### 与 v1 / random / no_context / full_context 对照

| 条件 | micro@5% | micro@10% | macro@5% | macro@10% | 预算占用@5% / @10% |
|---|---|---|---|---|---|
| no_context（baseline） | 0.19% | 0.19% | 0.00% | 0.00% | 0 / 0 |
| random_chunks | 1.93% | 5.21% | 0.00% | 0.00% | 71.29% / 84.66% |
| relevant_chunks v1 | 5.02% | 9.85% | 0.00% | 1.00% | 72.73% / 84.79% |
| **relevant_chunks v2** | **5.21%** | **10.81%** | **0.00%** | **0.00%** | **99.95% / 99.97%** |
| full_context（topline） | 85.71% | 85.71% | 47.00% | 47.00% | — |

- **v2 > v1 但幅度很小**：micro@5% +0.19pp（27 vs 26，+1 题）、@10% +0.96pp（56 vs 51，+5 题）；macro@10% 反而 1.00%→0.00%（单 goal 单题翻转所致，见上）。装入利用率修复（+27.2/+15.2pp）只兑换出 +1/+5 题的净收益，说明当前瓶颈**不在装入碎片浪费，而在词法相关性排序对完整证据链的覆盖**：多装进的 ~15–27% 预算大多为零分/低分兜底片段，边际信息量低；同时细粒度重排也挤掉了 v1 曾命中的部分整块证据（LEval、SWE@5%、MeetingBank@10% 等回落）。
- 相对 random 的增益保持：@5% 约 2.7 倍、@10% 约 2.1 倍；仍远低于 full_context（10.81% vs 85.71%），落在预期区间。10%/5% micro 比约 2.07 倍（v1 为 1.96 倍），预算敏感性同向。
- 本组与 v1 同为 failed=0，对照 random（两预算各 17 题失败计 0 入分母）的横向结论不受失败口径影响。

### 失败题与端点异常记录

本 run **0 题失败**（reader/judge 2072 次调用全 ok，含 44 次 >100k 的 judge 大输入），全程无端点挂起、无读超时、无连接重置、无重试后失败记录；与 v1（17 分钟 0 失败）一致，未复现首组的间歇性挂起。无需 resume，无异常需要记录。

## 第 4 组 run：relevant_chunks v3

- **命令**：`uv run --locked gacc-d2-official --input GACC-Bench/data/test_new.jsonl --strategies relevant_chunks --selection-version v3 --budgets 5,10 --repeats 1 --output runs/selection_v3_testnew_ds --compressor-model deepseek-v4.1-flash --reader-model deepseek-v4.1-flash --judge-model deepseek-v4.1-flash`
- **输出目录**：`runs/selection_v3_testnew_ds`（全新目录，与命名表中示例 `runs/relevant_v3_testnew_ds` 不同名，以本 run `run_manifest.json` 为准；`selection_version=v3`、`bm25_b=0.5`、`shortlist_token_limit=24000` 已入 manifest config）。
- **机制**：在 v2 确定性路径（`sentence_merge_fine_v2` 句级细粒度切分 + BM25 打分，$k_1=1.2,\ b=0.5$）之上，先 BM25 粗筛短名单（$\le 24000$ token / $\le 260$ 片段），再由 LLM 单次精排**只输出编号 JSON**（正文仍逐字原文，无任何生成改写），run 级缓存每 goal 恰 1 次调用、跨预算/跨 repeat 共享；解析或调用失败回退 BM25 序。选块规则 `llm_rerank_bm25_shortlist_partial_fit_v3`，prompt 版本 `d2-selection-v3`。
- **dry-run 核对**：518 题 / 100 goals / 50 contexts；`selection_version=v3`、`bm25_b=0.5`、`shortlist_token_limit=24000`；`selection_llm_calls_estimate=100` = `compressor_calls_estimate`（每 goal 1 次，**不乘 budgets/repeats**，run 级缓存），`initial_summary_llm_calls=0`；reader_calls = judge_calls = 1036 = $518\times 2$ 预算；`enable_thinking=false`；三角色 URL 均为百炼 compatible-mode；键来源 `OPENCODE_API_KEY`/`OPENCODE_BASE_URL`/`OPENCODE_MODEL`/`GACC_ENABLE_THINKING` 均为 `.env`，shell 无 `OPENCODE_*` 残留 export。
- **状态**：已完成（`{"status": "ok", "completed_repeats": 1}`）。实际 compressor 调用 **100（全 ok）**，reader 调用 1036（**ok 1036 / failed 0**，平均延迟 1.24s / 最大 13.91s），judge 调用 1036（全 ok，平均 1.09s / 最大 5.68s）。answers/judgments 产物 @5% 与 @10% 各 518 份、全部 status=ok。运行历时约 **21 分钟**（2026-12-09T07:04:47Z 首次 compressor 完成 → 07:08:15Z 末次 compressor（精排阶段约 3.5 分钟）→ 07:16:54Z 末次 reader → 07:25:32Z 末次 judge），端点全程顺畅，无挂起/超时/连接重置，无需 resume。

### 总体结果（repeats=1，失败题 0，分母 518）

| 条件 | micro | macro | 正确题 | 失败题 | 全对 goal / 总 goal |
|---|---|---|---|---|---|
| relevant_chunks v3@5% | **10.62%**（55/518） | **0.00%** | 55 | 0 | 0/100 |
| relevant_chunks v3@10% | **19.69%**（102/518） | **1.00%** | 102 | 0 | 1/100 |

指标直接取自 `reports/summary.json` 与 `repeat_000/relevant_chunks/reports/metrics.json`（官方口径，$\mathrm{micro}=\frac{\text{正确题数}}{\text{planned 题数}}$，$\mathrm{macro}=\frac{\text{全对 goal 数}}{\text{planned goal 数}}$）。@10% 唯一全对 goal 为 `SWE-agent_4cde7960bf08540a_g02`（5 题全对；该 goal @5% 只对 2/5）——与 v1 的全对 goal（`LongCodeBench_b2e4ed9302cc695f_g04`）**不同**，v1 那个 goal 在 v3 下未全对（LCB macro=0），再次印证 goal 级全对率对单题翻转极其敏感。

### 逐数据集 micro（macro 除 SWE@10% 外均为 0）

| 数据集（题数） | v3@5% | v3@10% | v2@5%（对照） | v2@10%（对照） |
|---|---|---|---|---|
| HELMET（61） | 9.84% | 24.59% | 3.28% | 9.84% |
| LEval（148） | 8.11% | 13.51% | 2.03% | 6.08% |
| LongBench-v2（8） | 12.50% | 12.50% | 0.00% | 12.50% |
| LongCodeBench（95） | 16.84% | 30.53% | 12.63% | 15.79% |
| Loong（53） | 16.98% | 28.30% | 7.55% | 20.75% |
| MeetingBank（102） | 1.96% | 3.92% | 0.00% | 0.00% |
| SWE-agent（51） | 17.65% | 35.29% | 11.76% | 27.45% |

逐数据集观察：**7 个数据集两预算全部上涨或持平，无一下跌**——这是 v2 相对 v1（有涨有跌）做不到的。涨幅最大的是此前词法选块最吃亏的两类：HELMET（+6.56/+14.75pp，多跳聚合类 goal 词项弥散，LLM 语义精排能把语义相关但词法不重合的片段排进预算）与 LEval（+6.08/+7.43pp）；LongCodeBench@10% 30.53%（+14.74pp）、SWE-agent@10% 35.29%（+7.84pp，本组最高）、Loong@10% 28.30%（+7.55pp）均大幅刷新 chunks 类最好成绩。**MeetingBank 首次破零**（1.96%/3.92%，v1@10% 曾 2.94%、v2 两预算全 0），但仍是全部数据集中最低——会议叙述类问题的证据高度分散，即使语义精排，5%/10% 预算也只能覆盖极少数题目的完整证据链。LongBench-v2 持平（各 1 题，样本过小无解读价值）。所有数据集仍远低于 full_context 对应值（73.68%–100%）。

### 调用计数、run 级缓存与 fallback / repaired 统计

- **compressor（精排）调用恰 100 次**（`api_calls/compressor.jsonl` 100 行，全 ok，100 个唯一 `prompt_sha256`），每 goal `new_call_count` 恰为 1（100/100 无例外）；缓存计数 `cache=miss` 100 份 + `cache=hit` 100 份记忆——@5% 与 @10% 各 100 份记忆中每 goal 一份首建（miss+1 次调用）、一份复用（hit+0 次调用），**跨预算缓存共享按设计生效** ✓。
- **fallback 回退 BM25：0 份**（200/200 记忆 `selection_mode=llm`、`fallback_reason=null`），无解析失败也无调用失败触发回退。
- **ranking 解析 repaired：25/100 goals**（50/200 份记忆，跨预算共享同一 ranking）。goal 级修复计数合计：无效/未知编号 115、重复编号 600、缺失编号 71（记忆级 ×2 为 230/1200/142）。修复均在冻结规则内完成（去重、剔除未知编号、缺失编号按 BM25 序补齐），修复后仍走 LLM 序，无一升级到 fallback。重复编号是主要瑕疵（600 次，集中于长名单 goal），说明 flash 模型输出长编号数组时易复读，但解析修复层完全兜住。
- **短名单规模**：平均 95.1 片段 / 7,935 token（cl100k 计），最大 23,968 token（<24,000 上限，token 上限触发 0 次）；**片段数上限 260 触发 12 goals**（24 份记忆），均为超长 context 的粗筛截断，属设计内行为。精排调用 api_usage.prompt_tokens 最大 22,116、completion 最大 1,504（纯编号 JSON），平均延迟 4.86s / 最大 83.22s（单次慢调用但 ok，无重试后失败）。
- 记忆产物：200 份（100 goals × 2 预算）全部 status=ok、**within_budget=true（200/200）**；选块规则 200/200 `llm_rerank_bm25_shortlist_partial_fit_v3`，切分规则 200/200 `sentence_merge_fine_v2`，selection prompt 版本 200/200 `d2-selection-v3`。
- 预算占用（budget_utilization）：@5% 均值 **99.96%**（min 99.22% / max 100%）；@10% 均值 **99.98%**（min 99.56% / max 100%），≥99.99% 各 93/100 份。与 v2（99.95%/99.97%）一致——三级部分填充保留，精排只改片段顺序不改装入机制。**token 前缀截断 0 份**。
- 平均选中片段数 **21.7 / 36.1 个**（v2 为 27.3 / 40.0）：精排把语义更相关（往往更长）的片段排前，同预算下装入片段数更少、单片段信息密度更高。
- verbatim 核验：200/200 记忆按 `selected_chunks` 的 char 区间从源 context 取子串拼接后**逐字符匹配**，无任何生成改写（LLM 只输出编号排序，正文全部为原文连续子串）✓。
- `zero_score_fallback`（goal 词项全零分回退顺序粗筛）共 6 份记忆：`Loong_97138569ad1985ef` g01/g03 + `LEval_20f2502199ccf22d_g01` × 两预算，**与 v2 完全相同**（粗筛层未变），属冻结规则内行为，非异常。
- reader 输入 prompt_tokens 最大 **21,659**（与 v2 一致），无 >100k 输入；judge 输入含完整原文（官方 judge prompt 口径），prompt_tokens 最大 228,341、>100k 共 44 次，全部 ok。

### 与 v1 / v2 / random / no_context / full_context 对照

| 条件 | micro@5% | micro@10% | macro@5% | macro@10% | 预算占用@5% / @10% | 压缩 LLM 调用 |
|---|---|---|---|---|---|---|
| no_context（baseline） | 0.19% | 0.19% | 0.00% | 0.00% | 0 / 0 | 0 |
| random_chunks | 1.93% | 5.21% | 0.00% | 0.00% | 71.29% / 84.66% | 0 |
| relevant_chunks v1 | 5.02% | 9.85% | 0.00% | 1.00% | 72.73% / 84.79% | 0 |
| relevant_chunks v2 | 5.21% | 10.81% | 0.00% | 0.00% | 99.95% / 99.97% | 0 |
| **relevant_chunks v3** | **10.62%** | **19.69%** | **0.00%** | **1.00%** | **99.96% / 99.98%** | **100** |
| full_context（topline） | 85.71% | 85.71% | 47.00% | 47.00% | — | 0 |

- **v3 显著高于 v2**：micro@5% +5.41pp（55 vs 27，约 2.04 倍）、@10% +8.88pp（102 vs 56，约 1.82 倍）。在装入利用率几乎相同（99.96% vs 99.95%）、切分与粗筛打分完全相同的前提下，**唯一变量是 LLM 语义精排替换 BM25 序**，收益可完全归因于排序质量：v2 的结论「瓶颈不在装入碎片浪费，而在词法相关性排序对完整证据链的覆盖」被 v3 直接验证——同样的预算装进语义更相关的片段，正确题接近翻倍。
- **macro@10% 破零**（1.00%，v2 为 0）：全对 goal 换成 `SWE-agent_4cde7960bf08540a_g02`（5 题），v1 的 LCB 全对 goal 在 v3 反而未全对，macro 在 0–1% 区间波动主要由单 goal 单题翻转驱动，不宜过度解读；micro 的大幅提升才是稳健信号。
- 相对 random 增益扩大：@5% 约 5.5 倍、@10% 约 3.8 倍（v2 为 2.7/2.1 倍）；相对 v1 为 +5.60/+9.84pp。仍远低于 full_context（19.69% vs 85.71%，约至 23% topline），落在预期区间——语义精排改善「选哪些片段」，但 5%/10% 预算的绝对信息量上限仍在。10%/5% micro 比约 1.85 倍（v2 2.07、v1 1.96），预算敏感性同向略缓，与精排在更小预算下也能命中关键证据一致。
- 成本侧：v3 用 100 次小输入精排调用（平均 prompt 7,935 token、completion 317 token，精排阶段仅约 3.5 分钟）换取 +5.4/+8.9pp，远低于摘要类 $G\times B\times R$ 的调用量级，性价比高。
- 本组与 v1/v2 同为 failed=0，对照 random（两预算各 17 题失败计 0 入分母）的横向结论不受失败口径影响。

### 失败题与端点异常记录

本 run **0 题失败**（compressor 100 + reader/judge 2072 次调用全 ok，含 44 次 >100k 的 judge 大输入），全程无端点挂起、无读超时、无连接重置、无重试后失败记录；精排阶段仅 1 次 83.22s 的慢调用（其余平均 4.86s），未触发重试失败。与 v1/v2（各约 17 分钟 0 失败）一致，未复现首组的间歇性挂起。无需 resume，无异常需要记录。

## 第 5 组 run：free_summary v1

- **命令**：`uv run --locked gacc-d2-official --input GACC-Bench/data/test_new.jsonl --strategies free_summary --summary-version v1 --budgets 5,10 --repeats 1 --output runs/free_v1_testnew_ds --compressor-model deepseek-v4.1-flash --reader-model deepseek-v4.1-flash --judge-model deepseek-v4.1-flash`
- **输出目录**：`runs/free_v1_testnew_ds`（全新目录，与命名表一致；`prompt_version=d2-summary-v1` 已入 manifest config 与 `run_fingerprint`）。
- **机制**：自由 prose 摘要，compressor 输入为**全文 context**（非选块短名单），每 goal×预算一次 initial 生成；初始输出超预算则重写 1 次（length_rewrite）；重写后仍超限则做 cl100k token 前缀截断。冻结模板 `d2-summary-v1`，记忆为生成文本（不要求 verbatim，只要求预算内）。
- **dry-run 核对**：518 题 / 100 goals / 50 contexts；`free_summary_version=v1`；`initial_summary_llm_calls=200` = `compressor_calls_estimate`（$100\ \text{goals}\times 2$ 预算，预估不含重写增量）、`selection_llm_calls_estimate=0`；reader_calls = judge_calls = 1036 = $518\times 2$ 预算；`enable_thinking=false`；三角色 URL 均为百炼 compatible-mode；键来源 `OPENCODE_API_KEY`/`OPENCODE_BASE_URL`/`OPENCODE_MODEL`/`GACC_ENABLE_THINKING` 均为 `.env`，shell 无 `OPENCODE_*` 残留 export。
- **状态**：已完成（`{"status": "ok", "completed_repeats": 1}`）。实际 compressor 调用 **365（全 ok）**= 200 initial + 165 重写，reader 调用 1036（**ok 1036 / failed 0**，平均延迟 1.28s / 最大 27.98s），judge 调用 1036（全 ok，平均 1.11s / 最大 3.85s）。answers/judgments 产物 @5% 与 @10% 各 518 份、全部 status=ok。运行历时约 **25 分钟**（2026-12-09T07:31:36Z 首次 compressor 完成 → 07:38:46Z 末次 compressor（压缩阶段约 7.5 分钟）→ 07:47:38Z 末次 reader（约 9 分钟）→ 07:56:16Z 末次 judge（约 8.6 分钟）），端点全程顺畅，无挂起/超时/连接重置，无需 resume。

### 总体结果（repeats=1，失败题 0，分母 518）

| 条件 | micro | macro | 正确题 | 失败题 | 全对 goal / 总 goal |
|---|---|---|---|---|---|
| free_summary v1@5% | **19.69%**（102/518） | **1.00%** | 102 | 0 | 1/100 |
| free_summary v1@10% | **32.05%**（166/518） | **8.00%** | 166 | 0 | 8/100 |

指标直接取自 `reports/summary.json` 与 `repeat_000/free_summary/reports/metrics.json`（官方口径，$\mathrm{micro}=\frac{\text{正确题数}}{\text{planned 题数}}$，$\mathrm{macro}=\frac{\text{全对 goal 数}}{\text{planned goal 数}}$）。@5% 唯一全对 goal 为 `Loong_97138569ad1985ef_g03`（4 题）；@10% 8 个全对 goal：SWE-agent 5 个（`4cde7960bf08540a_g02/g05`、`5d2cbfa0a48c9d98_g03`、`9184fa35386f0460_g01/g03`）、LongCodeBench 2 个（`3fd4d8700102081d_g07`、`d0b2f3b2ab202c17_g01`）、HELMET 1 个（`51b31ec157b17aa2_g04`）——macro 首次在多个数据集上破零，不再是单 goal 单题翻转驱动的 0–1% 波动。

### 逐数据集 micro（macro 除注明外均为 0）

| 数据集（题数） | free v1@5% | free v1@10% | v3@5%（对照） | v3@10%（对照） |
|---|---|---|---|---|
| HELMET（61） | 21.31% | 42.62% | 9.84% | 24.59% |
| LEval（148） | 12.16% | 20.27% | 8.11% | 13.51% |
| LongBench-v2（8） | 12.50% | 12.50% | 12.50% | 12.50% |
| LongCodeBench（95） | 20.00% | 32.63% | 16.84% | 30.53% |
| Loong（53） | 39.62% | 50.94% | 16.98% | 28.30% |
| MeetingBank（102） | 9.80% | 15.69% | 1.96% | 3.92% |
| SWE-agent（51） | 39.22% | 68.63% | 17.65% | 35.29% |

逐数据集 macro：@5% 仅 Loong 10.0%；@10% HELMET 8.33%、LongCodeBench 11.11%、SWE-agent 50.0%，其余 0。逐数据集观察：**6 个数据集两预算全部高于 relevant v3，LongBench-v2 持平（各 1 题，样本过小），无一下跌**。涨幅最大的是证据最分散的两类：Loong（+22.64/+22.64pp，@10% 50.94% 过半）与 SWE-agent（+21.57/+33.34pp，@10% 68.63% 为本组最高、已接近 full_context 的 96.08%）；**MeetingBank 9.80%/15.69%**，相对 chunks 类最好成绩（v3 的 1.96%/3.92%）提升约 4–5 倍——会议叙述类问题的证据高度弥散，选块式方法难以覆盖，而自由摘要能把分散证据聚合进短文本。HELMET@10% 42.62%（+18.03pp）同样验证多跳聚合类问题受益于生成式压缩。LongCodeBench 涨幅相对小（+3.16/+2.10pp）：代码类问题的答案常依赖逐字细节（变量名、数值、代码行），摘要改写会丢失部分精确证据，选块式保原文的相对优势在这类数据上最明显。所有数据集仍低于 full_context 对应值（73.68%–100%）。

### 调用计数、重写/截断统计与预算占用

- **compressor 调用 365 次全 ok**（`api_calls/compressor.jsonl` 365 行，与 200 份记忆 `llm_calls` 总数逐一对账一致）：每 goal×预算 initial 恰 1 次（200/200 无例外）；初始超预算触发重写 165 份（@5% 87/100、@10% 78/100），每份至多 1 次 length_rewrite，无超限重试链。
- **重写与截断流水**：初始输出超预算 165 份 → 重写后达标 3 份（@5% 2、@10% 1）→ 仍超限 **162 份做 cl100k token 前缀截断**（@5% 85、@10% 77，`reason` 全部 `rewrite_still_over_limit`，保留逐字前缀、截断记录完整）。`rewrite_count` 分布：1×165、0×35。重写压缩效果有限：被重写记忆的初始输出均值 @5% 1043.6 / @10% 1307.1 token，重写后均值 1007.1 / 1241.9 token（仅缩约 3.5–5.0%），故 98% 的重写（162/165）仍需截断兜底。
- **prompt 版本与指纹**：200/200 记忆 `prompt_version=d2-summary-v1`；冻结模板渲染指纹 initial `bba30d4d…` / rewrite `290e73c6…` 与 methods_overview §3 一致；抽验 8 份记忆（每预算 3 份含重写 + 1 份无重写）共 14 个 prompt，用冻结代码按 goal/context/limit 重渲染的 digest 与实际调用 `prompt_sha256` **14/14 匹配** ✓。
- **预算内核验**：200/200 记忆 status=ok、**within_budget=true**；用 cl100k 对全部记忆文本重新计数，retained_tokens 逐份一致且 ≤ limit_tokens（0 份不匹配）✓。摘要为生成文本，按冻结规则不做 verbatim 要求。
- 预算占用（budget_utilization）：@5% 均值 **96.77%**（min 32.14% / max 100%，100% 共 87 份）；@10% 均值 **94.27%**（min 23.15% / max 100%，100% 共 77 份）。retained 均值 685.45 / 1096.21 token（budget 均值 822.10 / 1644.62）。**低于 chunks v2/v3 的 ~99.96%**，原因不在截断（162 份截断记忆全部恰满预算），而在大 context 侧摘要天然填不满：模型单次生成受端点 ~8192 token 输出上限约束且自发凝练，如 `Loong_a6b8b83b67656662_g01` @10% 预算 14,622 仅生成 3,385 token（23.2%）、`Loong_d555c2dbf54f066c_g03` @10% 预算 21,441 仅 8,206 token（38.3%）。
- **compressor 输入规模**：全文输入，prompt_tokens 均值 13,353 / 最大 **212,629**，**>100k 共 9 次全部 ok**（含最长 context 214k 的两次预算侧初建与重写）；延迟均值 9.39s / 最大 73.56s；completion 均值 1,258 / 最大 8,192（**9 次达端点 8192 输出上限**，均由冻结规则的重写/截断兜住，无调用失败）。
- reader 输入 prompt_tokens 最大 **8,422**（摘要实际长度远小于大 context 预算上限所致），无 >100k 输入；judge 输入含完整原文（官方 judge prompt 口径），prompt_tokens 最大 228,294、>100k 共 44 次，全部 ok。

### 与 relevant v1/v2/v3 / random / no_context / full_context 对照

| 条件 | micro@5% | micro@10% | macro@5% | macro@10% | 预算占用@5% / @10% | 压缩 LLM 调用 |
|---|---|---|---|---|---|---|
| no_context（baseline） | 0.19% | 0.19% | 0.00% | 0.00% | 0 / 0 | 0 |
| random_chunks | 1.93% | 5.21% | 0.00% | 0.00% | 71.29% / 84.66% | 0 |
| relevant_chunks v1 | 5.02% | 9.85% | 0.00% | 1.00% | 72.73% / 84.79% | 0 |
| relevant_chunks v2 | 5.21% | 10.81% | 0.00% | 0.00% | 99.95% / 99.97% | 0 |
| relevant_chunks v3 | 10.62% | 19.69% | 0.00% | 1.00% | 99.96% / 99.98% | 100 |
| **free_summary v1** | **19.69%** | **32.05%** | **1.00%** | **8.00%** | **96.77% / 94.27%** | **365** |
| full_context（topline） | 85.71% | 85.71% | 47.00% | 47.00% | — | 0 |

- **自由摘要显著优于选择式原文片段**：相对 chunks 类最强的 v3，micro@5% +9.07pp（102 vs 55，约 1.85 倍）、@10% +12.36pp（166 vs 102，约 1.63 倍）；一个标志性对照是 **free v1@5%（19.69%）恰好等于 v3@10%（19.69%）**——自由摘要用一半预算达到语义精排选块的水平。macro@10% 8.00% vs v3 的 1.00%，全对 goal 从单点跃升到 3 个数据集 8 个 goal。
- 机制解读：v3 的语义精排改善的是「选哪些原文片段」，但 5%/10% 预算内片段仍无法覆盖分散证据链；自由摘要则把全文证据**跨片段聚合改写**进连贯短文本，等效信息密度远高于同预算的原文拼接，尤其利于多跳聚合（HELMET）、会议叙述（MeetingBank）与跨文档整合（Loong、SWE-agent）类问题。代价是丢失逐字细节：LongCodeBench 涨幅最小（+2.10pp@10%），代码/精确值类问题上原文保真仍有相对价值。总体上本预算区间内生成式压缩的收益远大于改写损失。
- 相对 random 增益进一步扩大：@5% 约 10.2 倍、@10% 约 6.2 倍；仍低于 full_context（32.05% vs 85.71%，约至 37% topline），落在预期区间。10%/5% micro 比约 1.63 倍（v3 1.85、v2 2.07），预算敏感性进一步趋缓，与摘要在 5% 预算下已能聚合关键证据一致。
- 成本侧：365 次全文输入调用（prompt 均值 13,353 token、9 次 >100k、含 165 次重写）vs v3 的 100 次小输入精排（均值 7,935 token）；压缩阶段 7.5 分钟 vs 3.5 分钟，调用量与 token 成本显著更高，但换来 +9.07/+12.36pp，且 reader 输入更小（max 8,422 vs 21,659）。
- 本组与 v1/v2/v3 同为 failed=0，对照 random（两预算各 17 题失败计 0 入分母）的横向结论不受失败口径影响。

### 失败题与端点异常记录

本 run **0 题失败**（compressor 365 + reader/judge 2072 次调用全 ok，含 compressor 9 次 >100k 全文输入与 judge 44 次 >100k 大输入），全程无端点挂起、无读超时、无连接重置、无重试后失败记录，无需 resume。唯一值得记录的行为现象：**端点默认输出上限 8192 token** 被触达 10 次——compressor 9 次（初建/重写输出被截停在 8192，冻结规则的重写/前缀截断全部兜住，产物均预算内）；reader 1 次（@10% `LongCodeBench_c3856c283bb0263e_q029`，模型冗长推理输出 27,407 字符未完即停，judge 判 INCORRECT，按官方口径计错入分母，属模型行为而非调用失败）。未复现首组的间歇性挂起。

## 第 6 组 run：free_summary v2

- **命令**：`uv run --locked gacc-d2-official --input GACC-Bench/data/test_new.jsonl --strategies free_summary --summary-version v2 --budgets 5,10 --repeats 1 --output runs/free_v2_testnew_ds --compressor-model deepseek-v4.1-flash --reader-model deepseek-v4.1-flash --judge-model deepseek-v4.1-flash`
- **输出目录**：`runs/free_v2_testnew_ds`（全新目录，与命名表一致；`prompt_version=d2-free-summary-v2` 已入 manifest config 与 `run_fingerprint`）。
- **机制**：自由摘要增强提示词（独立模板 `d2-free-summary-v2`）：先读全文再选证据、最重要信息放开头、覆盖 goal 的不同实体/阶段/观点、对比事实并排保留标签/精确值/单位/期间/比较基准、软目标 $\mathrm{target}=\max(1,\ \lfloor \mathrm{budget}\times 85/100\rfloor)$ 留计数余量、重写时从全源最高优先级证据重建。compressor 输入仍为**全文 context**，每 goal×预算一次 initial；超预算重写 1 次（length_rewrite）；仍超限则 cl100k token 前缀截断（与 v1 同一冻结兜底链）。
- **dry-run 核对**：518 题 / 100 goals / 50 contexts；`free_summary_version=v2`；`initial_summary_llm_calls=200` = `compressor_calls_estimate`（$100\ \text{goals}\times 2$ 预算，预估不含重写增量）、`selection_llm_calls_estimate=0`；reader_calls = judge_calls = 1036 = $518\times 2$ 预算；`enable_thinking=false`；三角色 URL 均为百炼 compatible-mode；键来源 `OPENCODE_API_KEY`/`OPENCODE_BASE_URL`/`OPENCODE_MODEL`/`GACC_ENABLE_THINKING` 均为 `.env`，shell 无 `OPENCODE_*` 残留 export。
- **状态**：已完成（`{"status": "ok", "completed_repeats": 1}`）。实际 compressor 调用 **364（全 ok）**= 200 initial + 164 重写，reader 调用 1036（**ok 1036 / failed 0**，平均延迟 1.59s / 最大 7.25s），judge 调用 1036（全 ok，平均 1.25s / 最大 5.27s）。answers/judgments 产物 @5% 与 @10% 各 518 份、全部 status=ok。运行历时约 **25 分钟**（2026-12-09T08:03:41Z 首次 compressor 完成 → 08:10:30Z 末次 compressor（压缩阶段约 7 分钟）→ 08:19:09Z 末次 reader（约 8.6 分钟）→ 08:27:48Z 末次 judge（约 8.6 分钟）），端点全程顺畅，无挂起/超时/连接重置，无需 resume。

### 总体结果（repeats=1，失败题 0，分母 518）

| 条件 | micro | macro | 正确题 | 失败题 | 全对 goal / 总 goal |
|---|---|---|---|---|---|
| free_summary v2@5% | **23.75%**（123/518） | **2.00%** | 123 | 0 | 2/100 |
| free_summary v2@10% | **39.38%**（204/518） | **6.00%** | 204 | 0 | 6/100 |

指标直接取自 `reports/summary.json` 与 `repeat_000/free_summary/reports/metrics.json`（官方口径，$\mathrm{micro}=\frac{\text{正确题数}}{\text{planned 题数}}$，$\mathrm{macro}=\frac{\text{全对 goal 数}}{\text{planned goal 数}}$）。@5% 2 个全对 goal：`Loong_97138569ad1985ef_g03`（v1 也有）、`SWE-agent_4cde7960bf08540a_g05`（新增）；@10% 6 个全对 goal：SWE-agent 3 个（`4cde7960bf08540a_g05`、`9184fa35386f0460_g01`、`5d2cbfa0a48c9d98_g03`）、HELMET 1 个（`65da72a53f6da1fa_g04`）、LongBench-v2 1 个（`94a2d3c2e6a28c9a_g01`，该数据集首次有 goal 全对）、LongCodeBench 1 个（`3fd4d8700102081d_g07`）。相对 v1 @10% 的 8 个全对 goal：保留 4 个、丢失 4 个（SWE `4cde_g02`/`9184_g03`、LCB `d0b2_g01`、HELMET `51b3_g04`）、新增 2 个——macro@10% 8.00%→6.00% 的回落由 goal 级单题翻转驱动（每 goal 5–7 题全对极其脆弱），与 micro 的大幅上涨并不矛盾，不宜过度解读。

### 逐数据集 micro（macro 除注明外均为 0）

| 数据集（题数） | free v2@5% | free v2@10% | free v1@5%（对照） | free v1@10%（对照） |
|---|---|---|---|---|
| HELMET（61） | 31.15% | 50.82% | 21.31% | 42.62% |
| LEval（148） | 18.24% | 29.05% | 12.16% | 20.27% |
| LongBench-v2（8） | 25.00% | 62.50% | 12.50% | 12.50% |
| LongCodeBench（95） | 22.11% | 35.79% | 20.00% | 32.63% |
| Loong（53） | 35.85% | 45.28% | 39.62% | 50.94% |
| MeetingBank（102） | 14.71% | 31.37% | 9.80% | 15.69% |
| SWE-agent（51） | 39.22% | 68.63% | 39.22% | 68.63% |

逐数据集 macro：@5% Loong 10.0%、SWE-agent 10.0%；@10% LongBench-v2 50.0%、HELMET 8.33%、LongCodeBench 5.56%、SWE-agent 30.0%，其余 0。逐数据集观察（v2−v1 逐题翻转账本）：

- **5 个数据集上涨**：MeetingBank@10% **+15.68pp**（15.69%→31.37%，21 题转对/5 题转错，全场最大涨幅——「覆盖不同实体/阶段/观点 + 对比事实并排保留标签数值」正对会议叙述类分散证据的聚合需求）；HELMET +9.84/+8.20pp（多跳聚合类同样受益）；LEval +6.08/+8.78pp（22 题转对/9 题转错@10%）；LongCodeBench +2.11/+3.16pp（涨幅最小，11↑/9↓、12↑/9↓接近对冲——代码/精确值类问题上提示词增强的边际收益有限，与 v1 相对 v3 涨幅最小的结论一致）；LongBench-v2@10% 12.50%→62.50%（+4 题，仅 8 题样本过小，不宜过度解读）。
- **SWE-agent 两预算 micro 恰好持平**（39.22%/68.63%），但并非逐题不动：@5% 6↑/6↓、@10% 3↑/3↓精确对冲，属题目级方差抵消而非记忆不变。
- **Loong 是唯一下跌的数据集**：−3.77/−5.66pp（@5% 4↑/6↓、@10% 3↑/6↓）。Loong 多为跨文档对比/多跳推理题且 context 超大（含 214k 最长件），v2 的 85% 软目标与「省略重复背景」使摘要更短（见预算占用），可能丢掉了 v1 较长摘要恰好保留的部分对比基准/次要实体细节；「对比事实并排保留」的指令未能完全补偿这种变短。
- 所有数据集仍低于 full_context 对应值（73.68%–100%）。

### 调用计数、重写/截断统计与预算占用（重点对比 v1）

- **compressor 调用 364 次全 ok**（`api_calls/compressor.jsonl` 364 行，与 200 份记忆 `llm_calls` 总数及 `prompt_sha256` 逐一对账一致）：每 goal×预算 initial 恰 1 次（200/200）；初始超预算触发重写 **164 份**（@5% 86/100、@10% 78/100；v1 为 165 = 87+78），每份至多 1 次 length_rewrite。`rewrite_count` 分布：1×164、0×36。
- **重写与截断流水（vs v1）**：初始超预算 164 份 → 重写后达标 3 份（@5% 1、@10% 2）→ 仍超限 **161 份前缀截断**（@5% 85、@10% 76；v1 为 162 = 85+77），`reason` 全部 `rewrite_still_over_limit`。**截断份数几乎持平（161 vs 162），但丢弃 token 大幅下降**：v2 截断丢弃合计 **48,813 token**（@5% 22,624 / @10% 26,189），v1 为 **85,307**（42,400 / 42,907），**减少 42.8%**；单份截断记忆平均丢弃 303 token（v1 527）。机制：85% 软目标让初始输出显著变短——被重写记忆的初始输出均值 @5% **691.7** / @10% **1001.6** token（v1 1043.6 / 1307.1），超限幅度小了，截断虽仍频繁但每次削掉的尾巴短得多。重写本身的压缩率依旧有限：重写后均值 670.0 / 975.3 token（仅缩 3.1% / 2.6%；v1 缩 3.5% / 5.0%），98% 的重写（161/164）仍需截断兜底——「重写从最高优先级证据重建」并未让模型输出大幅缩短，收益主要来自 initial 侧的软目标。
- **prompt 版本与指纹**：200/200 记忆 `prompt_version=d2-free-summary-v2`；冻结模板渲染指纹 initial `840fc860…` / rewrite `ffec1dbc…` 与 methods_overview §3 一致；抽验 8 份记忆（每预算 3 份含重写 + 1 份无重写）共 14 个 prompt，用冻结代码按 goal/context/limit（重写另加 initial draft）重渲染的 digest 与实际调用 `prompt_sha256` **14/14 匹配** ✓。
- **预算内核验**：200/200 记忆 status=ok、**within_budget=true**；cl100k 对全部记忆文本重新计数，retained_tokens 逐份一致且 ≤ limit_tokens（0 份不匹配）✓。摘要为生成文本，按冻结规则不做 verbatim 要求。
- 预算占用（budget_utilization）：@5% 均值 **95.91%**（min 22.80% / max 100%，100% 共 85 份）；@10% 均值 **93.62%**（min 20.50% / max 100%，100% 共 76 份）。较 v1（96.77% / 94.27%）各降约 0.9 / 0.7pp：retained 均值 **596.04 / 1051.04** token（v1 685.45 / 1096.21；budget 均值 822.10 / 1644.62），85% 软目标 + 更凝练的初始输出让摘要整体略短。大 context 侧仍天然填不满（端点 8192 输出上限 + 模型自发凝练），与 v1 同因。
- **compressor 输入规模**：全文输入，prompt_tokens 均值 12,731.8 / 最大 **212,713**，**>100k 共 8 次全部 ok**（v1 为 9 次，差异来自重写次数分布）；延迟均值 8.91s / 最大 80.39s；completion 均值 977.4 / 最大 8,192（**5 次达端点 8192 输出上限**，v1 为 9 次，均由冻结重写/截断兜住，无调用失败）。
- reader 输入 prompt_tokens 最大 **8,422**，无 >100k 输入；completion 最大 489（v1 曾 1 次触达 8192 截停，本组无）。judge 输入含完整原文（官方 judge prompt 口径），prompt_tokens 最大 228,314、>100k 共 44 次，全部 ok。

### 与 free v1 / relevant v3 / random / no_context / full_context 对照

| 条件 | micro@5% | micro@10% | macro@5% | macro@10% | 预算占用@5% / @10% | 压缩 LLM 调用 |
|---|---|---|---|---|---|---|
| no_context（baseline） | 0.19% | 0.19% | 0.00% | 0.00% | 0 / 0 | 0 |
| random_chunks | 1.93% | 5.21% | 0.00% | 0.00% | 71.29% / 84.66% | 0 |
| relevant_chunks v1 | 5.02% | 9.85% | 0.00% | 1.00% | 72.73% / 84.79% | 0 |
| relevant_chunks v2 | 5.21% | 10.81% | 0.00% | 0.00% | 99.95% / 99.97% | 0 |
| relevant_chunks v3 | 10.62% | 19.69% | 0.00% | 1.00% | 99.96% / 99.98% | 100 |
| free_summary v1 | 19.69% | 32.05% | 1.00% | 8.00% | 96.77% / 94.27% | 365 |
| **free_summary v2** | **23.75%** | **39.38%** | **2.00%** | **6.00%** | **95.91% / 93.62%** | **364** |
| full_context（topline） | 85.71% | 85.71% | 47.00% | 47.00% | — | 0 |

- **v2 提示词增强有实质净收益，micro 全面高于 v1**：@5% +4.06pp（123 vs 102，+21 题，约 1.21 倍）、@10% +7.33pp（204 vs 166，+38 题，约 1.23 倍），刷新本轮 10 组已完成方法的最好成绩。收益归因于提示词的证据组织方式（结论前置、实体/阶段覆盖、对比事实并排保标签数值）而非装入机制——两版预算占用几乎相同（95.91% vs 96.77%），v2 甚至略短。macro@10% 6.00% vs 8.00% 的回落是 goal 级全对率的单题翻转方差（丢失 4 个/新增 2 个全对 goal），micro +38 题才是稳健信号。
- **成本几乎不变、输出更省**：364 vs 365 次调用，prompt 均值 12,732 vs 13,353 token、completion 均值 977 vs 1,258 token（初始输出更短），8192 上限触达 5 vs 9 次，截断丢弃 token −42.8%。增强提示词在成本侧是净改善。
- 相对 chunks 类最强 v3：@5% 约 2.24 倍、@10% 约 2.00 倍（v1 为 1.85/1.63 倍）；相对 random @5% 约 12.3 倍、@10% 约 7.6 倍。仍低于 full_context（39.38% vs 85.71%，约至 **46% topline**，v1 为 37%），落在预期区间。10%/5% micro 比约 1.66 倍（v1 1.63），预算敏感性同向。
- 逐数据集净结论：生成式压缩内部，「怎么组织证据」的提示词差异可兑换 +4.1/+7.3pp，量级与 v2→v3 选块排序升级（+5.4/+8.9pp）相当；但 Loong 的回落与 LCB 的微小涨幅提示：摘要变短对跨文档对比与逐字细节类题目有代价，增强指令不能完全替代保留更多原文/更长输出。
- 本组与 v1/v2/v3 及 free v1 同为 failed=0，对照 random（两预算各 17 题失败计 0 入分母）的横向结论不受失败口径影响。

### 失败题与端点异常记录

本 run **0 题失败**（compressor 364 + reader/judge 2072 次调用全 ok，含 compressor 8 次 >100k 全文输入与 judge 44 次 >100k 大输入），全程无端点挂起、无读超时、无连接重置、无重试后失败记录，无需 resume。端点 8192 输出上限触达 **5 次（全部 compressor，v1 为 9 次）**，冻结重写/截断全部兜住，产物均预算内；reader 无截停（v1 曾 1 次冗长输出截停判错，本组 reader completion 最大仅 489）。最长单次调用 80.39s（compressor，ok）。未复现首组的间歇性挂起。

## 第 7 组 run：structured_summary v1

- **命令**：`uv run --locked gacc-d2-official --input GACC-Bench/data/test_new.jsonl --strategies structured_summary --summary-version v1 --budgets 5,10 --repeats 1 --output runs/structured_v1_testnew_ds --compressor-model deepseek-v4.1-flash --reader-model deepseek-v4.1-flash --judge-model deepseek-v4.1-flash`
- **输出目录**：`runs/structured_v1_testnew_ds`（全新目录，与命名表一致；`prompt_version=d2-summary-v1` 已入 manifest config 与 `run_fingerprint`）。
- **机制**：四标题结构化摘要（Facts and relationships / Rules / Applicability conditions / Exceptions，空节保留标题），与 free v1 共用冻结外层模板 `d2-summary-v1`，**唯一差异是格式段**（自由 prose → 四标题）。compressor 输入为**全文 context**，每 goal×预算一次 initial；超预算重写 1 次（length_rewrite）；仍超限则 cl100k token 前缀截断（与 free 组同一冻结兜底链）。
- **dry-run 核对**：518 题 / 100 goals / 50 contexts；`structured_summary_version=v1`；`initial_summary_llm_calls=200` = `compressor_calls_estimate`（$100\ \text{goals}\times 2$ 预算，预估不含重写增量）、`selection_llm_calls_estimate=0`；reader_calls = judge_calls = 1036 = $518\times 2$ 预算；`enable_thinking=false`；三角色 URL 均为百炼 compatible-mode；键来源 `OPENCODE_API_KEY`/`OPENCODE_BASE_URL`/`OPENCODE_MODEL`/`GACC_ENABLE_THINKING` 均为 `.env`，shell 无 `OPENCODE_*` 残留 export。
- **状态**：已完成（`{"status": "ok", "completed_repeats": 1}`）。实际 compressor 调用 **381（全 ok）**= 200 initial + 181 重写，reader 调用 1036（**ok 1036 / failed 0**，平均延迟 1.25s / 最大 3.61s），judge 调用 1036（全 ok，平均 1.17s / 最大 5.32s）。answers/judgments 产物 @5% 与 @10% 各 518 份、全部 status=ok。运行历时约 **26 分钟**（2026-12-09T08:35:00Z 首次 compressor 完成 → 08:42:55Z 末次 compressor（压缩阶段约 8 分钟）→ 08:51:35Z 末次 reader（约 8.7 分钟）→ 09:00:14Z 末次 judge（约 8.6 分钟）），端点全程顺畅，无挂起/超时/连接重置，无需 resume。

### 总体结果（repeats=1，失败题 0，分母 518）

| 条件 | micro | macro | 正确题 | 失败题 | 全对 goal / 总 goal |
|---|---|---|---|---|---|
| structured_summary v1@5% | **24.13%**（125/518） | **4.00%** | 125 | 0 | 4/100 |
| structured_summary v1@10% | **34.36%**（178/518） | **6.00%** | 178 | 0 | 6/100 |

指标直接取自 `reports/summary.json` 与 `repeat_000/structured_summary/reports/metrics.json`（官方口径，$\mathrm{micro}=\frac{\text{正确题数}}{\text{planned 题数}}$，$\mathrm{macro}=\frac{\text{全对 goal 数}}{\text{planned goal 数}}$）。@5% 4 个全对 goal：`Loong_97138569ad1985ef_g03`（free v1/v2 也有）、`HELMET_51b31ec157b17aa2_g03`、SWE-agent 2 个（`4cde7960bf08540a_g02`、`5d2cbfa0a48c9d98_g03`）——**macro@5% 4.00% 为本轮已完成 8 组中最高**（free v2 2.00%、free v1 1.00%）。@10% 6 个全对 goal：SWE-agent 4 个（`4cde7960bf08540a_g05`、`9184fa35386f0460_g01/g03`、`5d2cbfa0a48c9d98_g03`）、LongCodeBench 2 个（`d0b2f3b2ab202c17_g01`、`b2e4ed9302cc695f_g04`，后者即 relevant v1 曾全对、v2/v3 丢失的 goal，结构化摘要将其找回）。

### 逐数据集 micro（macro 除注明外均为 0）

| 数据集（题数） | structured v1@5% | structured v1@10% | free v1@5%（对照） | free v1@10%（对照） |
|---|---|---|---|---|
| HELMET（61） | 22.95% | 34.43% | 21.31% | 42.62% |
| LEval（148） | 15.54% | 20.95% | 12.16% | 20.27% |
| LongBench-v2（8） | 25.00% | 25.00% | 12.50% | 12.50% |
| LongCodeBench（95） | 22.11% | 38.95% | 20.00% | 32.63% |
| Loong（53） | 39.62% | 33.96% | 39.62% | 50.94% |
| MeetingBank（102） | 12.75% | 28.43% | 9.80% | 15.69% |
| SWE-agent（51） | 60.78% | 78.43% | 39.22% | 68.63% |

逐数据集 macro：@5% HELMET 8.33%、Loong 10.0%、SWE-agent 20.0%；@10% LongCodeBench 11.11%、SWE-agent 40.0%，其余 0。逐数据集观察：

- **SWE-agent 是最大赢家**：60.78% / 78.43%，相对 free v1/v2（两版恰好同为 39.22%/68.63%）+21.56 / +9.80pp，@5% 与 @10% 均刷新全部压缩方法在该数据集的最好成绩，@10% 78.43% 已达 full_context（96.08%）的 82%。SWE 类 goal（issue 复现/修复、agent 轨迹）天然对应「事实—规则—条件—例外」的证据组织，四标题模板与任务结构高度匹配。
- **LongCodeBench@10% 38.95% 为压缩方法最佳**（free v2 35.79%、free v1 32.63%、v3 30.53%）：四标题下带标签的事实条目更接近「键=值」式精确记录，部分弥补了自由 prose 改写丢失逐字细节的短板（free v1 相对 v3 涨幅最小的数据集，结构化格式在这里收复最多）。
- **Loong 是唯一预算倒挂的数据集**：@10% 33.96% **低于** @5% 39.62%（其余数据集均随预算上涨）。对 free v1 的逐题翻转账本 @10% 为 3↑/12↓。机制观察：Loong 超大 context 侧 @10% 有 4 次 compressor 输出触达 8192 截停（@5% 3 次），长输出偏向 Facts 节、尾部节被截断/截停丢掉；@10% Loong 记忆预算占用仅 66.43%（@5% 86.29%），更长预算并未兑换成更多有效证据。跨文档对比类题目对「对比基准/次要实体」敏感，与 free v2 在 Loong 回落的观察同向。
- HELMET@10% 34.43% 低于 free v1 的 42.62%（7↑/12↓）、LEval@10% 20.95% 与 free v1 基本持平（9↑/8↓）：多跳聚合与长文档问答上四标题的固定分区不如自由 prose 灵活。MeetingBank@10% 28.43% 显著高于 free v1（15.69%，20↑/7↓）但低于 free v2（31.37%）。LongBench-v2 25.00%（各 2 题，样本过小无解读价值）。所有数据集仍低于 full_context 对应值（73.68%–100%）。

### 调用计数、重写/截断统计与预算占用

- **compressor 调用 381 次全 ok**（`api_calls/compressor.jsonl` 381 行，381 个唯一 `prompt_sha256`，与 200 份记忆 `llm_calls` 总数及 sha 多重集逐一对账一致）：每 goal×预算 initial 恰 1 次（200/200）；初始超预算触发重写 **181 份**（@5% 94/100、@10% 87/100；free v1 为 165 = 87+78、free v2 为 164 = 86+78），每份至多 1 次 length_rewrite。`rewrite_count` 分布：1×181、0×19。**结构化输出更长、更易超预算**：被重写记忆的初始输出均值 @5% 956.3 / @10% 1449.8 token（free v1 1043.6 / 1307.1），@10% 侧显著更长。
- **重写与截断流水**：初始超预算 181 份 → 重写后达标 **0 份** → 仍超限 **181 份全部前缀截断**（@5% 94、@10% 87，`reason` 全部 `rewrite_still_over_limit`）。重写压缩率依旧有限：重写后均值 880.7 / 1377.3 token（仅缩 7.9% / 5.0%），**100% 的重写需截断兜底**（free v1/v2 为 98%）。截断丢弃合计 **82,817 token**（@5% 37,302 / @10% 45,515；free v1 85,307、free v2 48,813），单份截断平均丢弃 396.8 / 523.2 token。
- **prompt 版本与指纹**：200/200 记忆 `prompt_version=d2-summary-v1`、`summary_format=structured_summary`；冻结模板渲染指纹 initial `2ddc80cd…` / rewrite `e4189e9f…` 与 methods_overview §3 一致；抽验 8 份记忆（每预算 3 份含重写 + 1 份无重写）共 14 个 prompt，用冻结代码按 goal/context/limit（重写另加 initial draft）重渲染的 digest 与实际调用 `prompt_sha256` **14/14 匹配** ✓。
- **预算内核验**：200/200 记忆 status=ok、**within_budget=true**；cl100k 对全部记忆文本重新计数，retained_tokens 逐份一致且 ≤ limit_tokens（0 份不匹配）✓。摘要为生成文本，按冻结规则不做 verbatim 要求。
- 预算占用（budget_utilization）：@5% 均值 **98.57%**（min 36.79% / max 100%，100% 共 94 份）；@10% 均值 **96.09%**（min 17.55% / max 100%，100% 共 87 份）。高于 free v1（96.77%/94.27%）与 free v2（95.91%/93.62%）——结构化输出更长、截断后恰满预算的份数更多。retained 均值 **705.81 / 1135.84** token（budget 均值 822.10 / 1644.62）。大 context 侧仍天然填不满（端点 8192 输出上限 + 模型自发凝练），与 free 组同因。
- **四标题结构观察（抽验 + 全量扫描）**：截断前的最终 compressor 输出 **194/200（97%）四标题齐全**（含 `**Facts and relationships:**` 等 Markdown 加粗变体，v1 模板未禁 Markdown，模型普遍用加粗标题 + bullet）；仅 6 份缺标题，**全部是 completion=8192 被端点截停**的超大 Loong context（输出停在 Facts 节中途，属端点输出上限而非模型不遵守格式）。落到最终记忆：四标题齐全仅 **25/200**（@5% 9、@10% 16），**169 份因前缀截断丢掉尾部标题**（截断前四标题齐全，Facts 在前、Exceptions 在后的固定顺序使截断总是先削尾部节），6 份因 8192 截停缺失。「空节保留标题」在截断前输出中基本被遵守，但最终记忆中仅观察到 2 处空节（均为 Rules）——模型倾向填满全部节，超长后由截断兜底，**结构完整性与预算约束在 5%/10% 小预算下存在系统性冲突**。
- **compressor 输入规模**：全文输入，prompt_tokens 均值 13,378.8 / 最大 **212,656**，**>100k 共 8 次全部 ok**；延迟均值 9.91s / 最大 82.17s；completion 均值 1,268.4 / 最大 8,192（**8 次达端点 8192 输出上限** = 7 次 initial + 1 次重写，全部 Loong 大 context，冻结重写/截断兜住，无调用失败）。
- reader 输入 prompt_tokens 最大 **8,422**（8192 截停记忆 + reader 模板开销），无 >100k 输入，completion 最大 402（无截停）；judge 输入含完整原文（官方 judge prompt 口径），prompt_tokens 最大 228,231、>100k 共 44 次，全部 ok。

### 与 free v1/v2 / relevant v3 / random / no_context / full_context 对照

| 条件 | micro@5% | micro@10% | macro@5% | macro@10% | 预算占用@5% / @10% | 压缩 LLM 调用 |
|---|---|---|---|---|---|---|
| no_context（baseline） | 0.19% | 0.19% | 0.00% | 0.00% | 0 / 0 | 0 |
| random_chunks | 1.93% | 5.21% | 0.00% | 0.00% | 71.29% / 84.66% | 0 |
| relevant_chunks v1 | 5.02% | 9.85% | 0.00% | 1.00% | 72.73% / 84.79% | 0 |
| relevant_chunks v2 | 5.21% | 10.81% | 0.00% | 0.00% | 99.95% / 99.97% | 0 |
| relevant_chunks v3 | 10.62% | 19.69% | 0.00% | 1.00% | 99.96% / 99.98% | 100 |
| free_summary v1 | 19.69% | 32.05% | 1.00% | 8.00% | 96.77% / 94.27% | 365 |
| free_summary v2 | 23.75% | 39.38% | 2.00% | 6.00% | 95.91% / 93.62% | 364 |
| **structured_summary v1** | **24.13%** | **34.36%** | **4.00%** | **6.00%** | **98.57% / 96.09%** | **381** |
| full_context（topline） | 85.71% | 85.71% | 47.00% | 47.00% | — | 0 |

- **结构化 vs 自由摘要（同外层模板，唯一变量 = 格式段）**：structured v1 全面高于 free v1——micro@5% +4.44pp（125 vs 102，+23 题，53↑/30↓）、@10% +2.31pp（178 vs 166，+12 题，58↑/46↓），macro@5% 4.00% vs 1.00%。**四标题的证据分区在 5% 小预算下收益最大**：固定骨架迫使模型优先保留规则/条件/例外类低频关键信息，而非自由 prose 的叙事性铺陈。
- **与增强版 free v2 互有胜负**：@5% 24.13% vs 23.75%（+0.38pp，51↑/49↓，统计上接近持平但为**本轮全部方法 @5% 最好成绩**）；@10% 34.36% vs 39.38%（**−5.02pp**，47↑/73↓，明显落后）。10% 预算下 free v2 的「结论前置 + 对比事实并排 + 85% 软目标」组织方式优于固定四标题：结构化输出更长（completion 均值 1,268 vs 977）、超限更多（181 vs 164 份重写、截断丢弃 82,817 vs 48,813 token），截断对尾部节（Exceptions/Conditions）的系统性削尾在大预算侧代价更高。**结论：小预算选结构化骨架，大预算选证据优先级组织**；structured v2（draft.md 规则布局 + Facts key=value）能否修复大预算侧短板待第 8 组验证。
- 相对 chunks 类最强 v3：@5% 约 2.27 倍、@10% 约 1.75 倍；相对 random @5% 约 12.5 倍、@10% 约 6.6 倍。仍低于 full_context（34.36% vs 85.71%，约至 40% topline），落在预期区间。10%/5% micro 比约 **1.42 倍**（free v1 1.63、free v2 1.66、v3 1.85），为已完成各组最平缓——结构化骨架在 5% 预算下已能保住关键证据，预算敏感性最低。
- 成本侧：381 次全文输入调用（三组摘要中最多），prompt 均值 13,379 token、8 次 >100k、8192 上限触达 8 次（free v1 9 / free v2 5）；压缩阶段约 8 分钟，与 free 组（7–7.5 分钟）同量级。
- 本组与前 6 组中 5 组同为 failed=0，对照 random（两预算各 17 题失败计 0 入分母）的横向结论不受失败口径影响。

### 失败题与端点异常记录

本 run **0 题失败**（compressor 381 + reader/judge 2072 次调用全 ok，含 compressor 8 次 >100k 全文输入与 judge 44 次 >100k 大输入），全程无端点挂起、无读超时、无连接重置、无重试后失败记录，无需 resume。端点 8192 输出上限触达 **8 次（全部 compressor，7 initial + 1 重写，全部 Loong 大 context）**，冻结重写/截断全部兜住，产物均预算内；其中 5 份记忆因截停在 Facts 节中途而缺尾部标题（另 1 份截停后经重写+截断仍缺标题），属端点输出上限的结构性副作用而非调用失败。reader 无截停（completion 最大 402）。最长单次调用 82.17s（compressor，ok）。未复现首组的间歇性挂起。

## 第 8 组 run：structured_summary v2

- **命令**：`uv run --locked gacc-d2-official --input GACC-Bench/data/test_new.jsonl --strategies structured_summary --summary-version v2 --budgets 5,10 --repeats 1 --output runs/structured_v2_testnew_ds --compressor-model deepseek-v4.1-flash --reader-model deepseek-v4.1-flash --judge-model deepseek-v4.1-flash`
- **输出目录**：`runs/structured_v2_testnew_ds`（全新目录，与命名表一致；`prompt_version=d2-structured-summary-v2` 已入记忆产物 200/200，manifest config 记 `d2-free-summary-v2`（CLI 映射值，路由后实际生效版本为 structured v2）已入 `run_fingerprint`）。
- **机制**：draft.md 四节规则布局（Rules → Applicability conditions → Exceptions → Facts and relationships），前三节各至多 1 条紧凑条目、只定义 R1；Facts 用 key=value 字段与 METRIC 跨实体对比行保留原值/零值/双期。与 free/structured v1 共用冻结外层模板 `render_initial_prompt`/`render_rewrite_prompt`，**唯一差异是格式段**（v1 四标题 → v2 draft 布局）。compressor 输入为**全文 context**，每 goal×预算一次 initial；超预算重写 1 次（length_rewrite）；仍超限则 cl100k token 前缀截断（与 free/structured v1 同一冻结兜底链）。
- **dry-run 核对**：518 题 / 100 goals / 50 contexts；`structured_summary_version=v2`；`initial_summary_llm_calls=200` = `compressor_calls_estimate`（$100\ \text{goals}\times 2$ 预算，预估不含重写增量）、`selection_llm_calls_estimate=0`；reader_calls = judge_calls = 1036 = $518\times 2$ 预算；`enable_thinking=false`；三角色 URL 均为百炼 compatible-mode；键来源 `OPENCODE_API_KEY`/`OPENCODE_BASE_URL`/`OPENCODE_MODEL`/`GACC_ENABLE_THINKING` 均为 `.env`，shell 无 `OPENCODE_*` 残留 export。
- **状态**：已完成（`{"status": "ok", "completed_repeats": 1}`）。实际 compressor 调用 **328（全 ok）**= 200 initial + 128 重写（@5% 79 + @10% 49），reader 调用 1036（**ok 1036 / failed 0**，平均延迟 1.28s / 最大 4.54s），judge 调用 1036（全 ok，平均 1.16s / 最大 6.20s）。answers/judgments 产物 @5% 与 @10% 各 518 份、全部 status=ok。运行历时约 **21 分钟**（2026-12-09T09:07:00Z 首次 compressor 完成 → 09:10:40Z 末次 compressor（压缩阶段约 3.7 分钟）→ 09:19:19Z 末次 reader（约 8.6 分钟）→ 09:27:59Z 末次 judge（约 8.7 分钟）），端点全程顺畅，无挂起/超时/连接重置，无需 resume。

### 总体结果（repeats=1，失败题 0，分母 518）

| 条件 | micro | macro | 正确题 | 失败题 | 全对 goal / 总 goal |
|---|---|---|---|---|---|
| structured_summary v2@5% | **22.20%**（115/518） | **2.00%** | 115 | 0 | 2/100 |
| structured_summary v2@10% | **35.33%**（183/518） | **3.00%** | 183 | 0 | 3/100 |

指标直接取自 `reports/summary.json` 与 `repeat_000/structured_summary/reports/metrics.json`（官方口径，$\mathrm{micro}=\frac{\text{正确题数}}{\text{planned 题数}}$，$\mathrm{macro}=\frac{\text{全对 goal 数}}{\text{planned goal 数}}$）。@5% 2 个全对 goal：SWE-agent `9184fa35386f0460_g01`/`g03`；@10% 3 个全对 goal：SWE-agent `4cde7960bf08540a_g02`、`9184fa35386f0460_g01`/`g03`——全部来自 SWE-agent，其它数据集 macro 均为 0。

### 逐数据集 micro（macro 除 SWE-agent 外均为 0）

| 数据集（题数） | sv2@5% | sv2@10% | sv1@5%（对照） | sv1@10%（对照） |
|---|---|---|---|---|
| HELMET（61） | 19.67% | 36.07% | 22.95% | 34.43% |
| LEval（148） | 12.16% | 31.08% | 15.54% | 20.95% |
| LongBench-v2（8） | 37.50% | 50.00% | 25.00% | 25.00% |
| LongCodeBench（95） | 23.16% | 31.58% | 22.11% | 38.95% |
| Loong（53） | 37.74% | 33.96% | 39.62% | 33.96% |
| MeetingBank（102） | 6.86% | 28.43% | 12.75% | 28.43% |
| SWE-agent（51） | 64.71% | 66.67% | 60.78% | 78.43% |

逐数据集 macro：@5% SWE-agent 20.0%；@10% SWE-agent 30.0%，其余 0。逐数据集观察（v2−v1 逐题翻转账本）：

- **@5% 整体 −10 题（40↑/50↓）**：SWE-agent +3.93pp（64.71% vs 60.78%，8↑/6↓，**刷新全部压缩方法在该数据集 @5% 最好成绩**）、LongCodeBench +1.05pp（8↑/7↓）、LongBench-v2 +12.50pp（2↑/1↓，仅 8 题样本过小）上涨；HELMET −3.28pp（4↑/6↓）、LEval −3.38pp（9↑/14↓）、Loong −1.88pp（6↑/7↓）、**MeetingBank −5.89pp**（3↑/9↓，6.86% 为四个摘要方法 @5% 最低，但仍高于 chunks 类的 0–1.96%）。@5% 小预算下 draft 布局的「前三节各至多 1 条紧凑条目」约束使初始输出更短（mean 521 vs v1 956 token），但也限制了 Facts 节的证据量——MeetingBank 类分散证据题目受损最大。
- **@10% 整体 +5 题（67↑/62↓）**：**LEval +10.13pp**（27↑/12↓，31.08% 刷新全部压缩方法在该数据集最好成绩）、LongBench-v2 +25.00pp（2↑/0↓，仅 8 题）、HELMET +1.64pp（12↑/11↓）上涨；**SWE-agent −11.76pp**（1↑/7↓，66.67% vs 78.43%）、**LongCodeBench −7.37pp**（6↑/13↓，31.58% vs 38.95%）明显回落；Loong 持平（6↑/6↓）、MeetingBank 持平（13↑/13↓）。SWE-agent @10% 的回落可能与 v2 布局把 Facts 放最后、前缀截断先削 Facts 有关（v1 Facts 在前，截断削尾部 Rules/Conditions/Exceptions，对 SWE 类「事实—规则」结构反而保留了更多关键事实）。
- **Loong 预算倒挂延续**：@10% 33.96% **低于** @5% 37.74%（与 v1 的 33.96% < 39.62% 同向），超大 context 侧 @10% 利用率仅 ~37%（4 次 8192 截停全在 Loong），更长预算并未兑换成更多有效证据。
- 所有数据集仍低于 full_context 对应值（73.68%–100%）。

### 调用计数、重写/截断统计与预算占用

- **compressor 调用 328 次全 ok**（`api_calls/compressor.jsonl` 328 行，328 个唯一 `prompt_sha256`，与 200 份记忆 `llm_calls` 总数及 sha 多重集逐一对账一致）：每 goal×预算 initial 恰 1 次（200/200）；初始超预算触发重写 **128 份**（@5% 79/100、@10% 49/100；v1 为 181 = 94+87），每份至多 1 次 length_rewrite。`rewrite_count` 分布：1×128、0×72。**v2 初始输出显著更短**：被重写记忆的初始输出均值 @5% **521.0** / @10% **761.2** token（v1 956.3 / 1449.8），@10% 侧尤为明显——draft 布局的「前三节各至多 1 条紧凑条目」+ 「只定义 R1」有效压缩了输出长度。
- **重写与截断流水**：初始超预算 128 份 → 重写后达标 **3 份**（@5% 1、@10% 2）→ 仍超限 **125 份前缀截断**（@5% 78、@10% 47，`reason` 全部 `rewrite_still_over_limit`）。重写压缩率有限：重写后均值 511.1 / 740.7 token（仅缩 1.9% / 2.7%），97.7% 的重写（125/128）仍需截断兜底。截断丢弃合计 **25,446 token**（@5% 15,166 / @10% 10,280；v1 82,817、free v2 48,813），**较 v1 减少 69.3%**；单份截断平均丢弃 194.4 / 218.7 token（v1 396.8 / 523.2）。
- **prompt 版本与指纹**：200/200 记忆 `prompt_version=d2-structured-summary-v2`、`summary_format=structured_summary`；冻结模板渲染指纹 initial `354c5188…` / rewrite `f59ca105…` 与 methods_overview §3 一致；抽验 8 份记忆（每预算 3 份含重写 + 1 份无重写）共 14 个 prompt，用冻结代码按 goal/context/limit（重写另加 initial draft）重渲染的 digest 与实际调用 `prompt_sha256` **14/14 匹配** ✓。
- **预算内核验**：200/200 记忆 status=ok、**within_budget=true**；cl100k 对全部记忆文本重新计数，retained_tokens 逐份一致且 ≤ limit_tokens（0 份不匹配）✓。摘要为生成文本，按冻结规则不做 verbatim 要求。
- 预算占用（budget_utilization）：@5% 均值 **95.59%**（min 22.34% / max 100%，100% 共 78 份）；@10% 均值 **84.42%**（min 10.40% / max 100%，100% 共 47 份）。**@10% 利用率显著低于 v1（96.09%）与 free v2（93.62%）**：retained 均值 **640.10 / 813.56** token（v1 705.81 / 1135.84；budget 均值 822.10 / 1644.62）。v2 布局的紧凑约束使模型输出更短，@10% 侧仅 49% 的记忆超预算（v1 87%），大量记忆在预算远未用尽时即已完成——大 context 侧尤为明显（Loong 超大 context @10% 利用率低至 10.4%–38.0%）。
- **draft 布局与截断交互（核心观察）**：
  - **截断前最终 compressor 输出 200/200（100%）四标题齐全且顺序正确**（Rules → Applicability conditions → Exceptions → Facts and relationships），远优于 v1 的 194/200（97%）。4 次 8192 截停（全在 Loong 214k context）的输出中四标题仍齐全——因为 v2 把 Facts 放最后，截停在 Facts 节中途时前三节标题已完整输出。
  - **最终记忆四标题齐全 196/200（98%）**（@5% 96、@10% 100），远高于 v1 的 25/200（12.5%）。仅 4 份 @5% 记忆缺标题（LEval 2 份缺 Facts、MeetingBank 2 份缺 Facts+Exceptions），均因前缀截断削掉 Facts 节标题。
  - **截断总是先削 Facts 节**：@5% 78 份截断中 74 份（94.9%）截断点落在 Facts 节内；@10% 47 份截断中 47 份（100%）截断点落在 Facts 节内。@10% 无任何标题被削（Facts 节内容被截但标题保留），@5% 仅 5 份丢失标题（4 Facts + 1 Exceptions）。**v2 的「Facts 放最后」布局与截断的交互显著优于 v1**：v1 Facts 在前、Exceptions 在后，截断总是先削尾部节（169/200 份丢标题）；v2 反转后前三节（Rules/Conditions/Exceptions）被截断保护，Facts 作为「可缩减」节承担截断代价，结构完整性大幅提升。
  - R1 出现率 200/200，R2 违规 0；key=value 格式 @5% 75/100、@10% 81/100；METRIC 对比行 @5% 2/100、@10% 6/100（仅出现在含对比数据的 goal 中，属预期）；Markdown 加粗违规 @10% 4 份（v2 模板明确禁止 Markdown，模型偶有违规）；bullet 违规 0。
- **compressor 输入规模**：全文输入，prompt_tokens 均值 12,904.6 / 最大 **212,990**，**>100k 共 8 次全部 ok**；延迟均值 5.02s / 最大 41.64s；completion 均值 776.0 / 最大 8,192（**4 次达端点 8192 输出上限**，全部 Loong 214k context 的 initial，冻结重写/截断兜住，无调用失败）。
- reader 输入 prompt_tokens 最大 **8,422**，无 >100k 输入，completion 最大 512（无截停）；judge 输入含完整原文（官方 judge prompt 口径），prompt_tokens 最大 228,298、>100k 共 44 次，全部 ok。

### 与 structured v1 / free v1/v2 / relevant v3 / random / no_context / full_context 对照

| 条件 | micro@5% | micro@10% | macro@5% | macro@10% | 预算占用@5% / @10% | 压缩 LLM 调用 |
|---|---|---|---|---|---|---|
| no_context（baseline） | 0.19% | 0.19% | 0.00% | 0.00% | 0 / 0 | 0 |
| random_chunks | 1.93% | 5.21% | 0.00% | 0.00% | 71.29% / 84.66% | 0 |
| relevant_chunks v1 | 5.02% | 9.85% | 0.00% | 1.00% | 72.73% / 84.79% | 0 |
| relevant_chunks v2 | 5.21% | 10.81% | 0.00% | 0.00% | 99.95% / 99.97% | 0 |
| relevant_chunks v3 | 10.62% | 19.69% | 0.00% | 1.00% | 99.96% / 99.98% | 100 |
| free_summary v1 | 19.69% | 32.05% | 1.00% | 8.00% | 96.77% / 94.27% | 365 |
| free_summary v2 | 23.75% | 39.38% | 2.00% | 6.00% | 95.91% / 93.62% | 364 |
| structured_summary v1 | 24.13% | 34.36% | 4.00% | 6.00% | 98.57% / 96.09% | 381 |
| **structured_summary v2** | **22.20%** | **35.33%** | **2.00%** | **3.00%** | **95.59% / 84.42%** | **328** |
| full_context（topline） | 85.71% | 85.71% | 47.00% | 47.00% | — | 0 |

- **v2 vs v1（同外层模板，唯一变量 = 格式段：v1 四标题 → v2 draft 布局）**：micro@5% **−1.93pp**（115 vs 125，40↑/50↓）、@10% **+0.97pp**（183 vs 178，67↑/62↓）。**v2 增强提示词在 @10% 有微弱净收益，@5% 反而略低于 v1**。macro 两预算均低于 v1（2.00%/3.00% vs 4.00%/6.00%），全对 goal 从 v1 的多数据集分布收缩到仅 SWE-agent。
- **v2 vs free v2**：micro@5% −1.55pp（115 vs 123，55↑/63↓）、@10% **−4.05pp**（183 vs 204，48↑/69↓）。**free v2 在两预算均优于 structured v2**，与 v1 时代的结论（「小预算选结构化骨架，大预算选证据优先级组织」）一致且差距扩大：v2 的 draft 布局虽然修复了结构完整性（196/200 vs 25/200 四标题齐全），但「前三节各至多 1 条紧凑条目」的硬约束限制了证据总量，@10% 利用率仅 84.42%（free v2 93.62%），大量预算空间未被有效利用。
- **结构完整性 vs 信息量的权衡**：v2 的核心设计目标——修复 v1 截断后结构崩塌（25/200 四标题齐全）——**完全达成**（196/200，98%）。但结构完整性的提升并未转化为 micro 的显著提升：@5% 反而下降，@10% 仅 +0.97pp。机制解读：v2 把 Facts 放最后使截断只削 Facts 节（保护了 Rules/Conditions/Exceptions），但「前三节各至多 1 条」的约束使这三节内容极简（R1 单规则），Facts 节虽承载主要证据却首先被截断——**结构保护与信息保留存在内在张力**。v1 虽然结构崩塌严重，但 Facts 在前意味着截断前 Facts 内容已被保留，实际信息量反而更高（retained 均值 705.81/1135.84 vs v2 640.10/813.56）。
- **成本侧显著改善**：328 vs 381 次调用（−14%），completion 均值 776 vs 1268 token（−39%），8192 上限触达 4 vs 8 次，截断丢弃 25,446 vs 82,817 token（−69%），压缩阶段 3.7 vs 8 分钟。v2 的紧凑布局在成本侧是净改善，但代价是信息量不足。
- 相对 chunks 类最强 v3：@5% 约 2.09 倍、@10% 约 1.79 倍；相对 random @5% 约 11.5 倍、@10% 约 6.8 倍。仍低于 full_context（35.33% vs 85.71%，约至 41% topline），落在预期区间。10%/5% micro 比约 **1.59 倍**（v1 1.42、free v1 1.63、free v2 1.66），预算敏感性介于 v1 与 free 之间。
- 本组与前 7 组中 6 组同为 failed=0，对照 random（两预算各 17 题失败计 0 入分母）的横向结论不受失败口径影响。

### 失败题与端点异常记录

本 run **0 题失败**（compressor 328 + reader/judge 2072 次调用全 ok，含 compressor 8 次 >100k 全文输入与 judge 44 次 >100k 大输入），全程无端点挂起、无读超时、无连接重置、无重试后失败记录，无需 resume。端点 8192 输出上限触达 **4 次（全部 compressor initial，全部 Loong 214k context）**，冻结重写/截断全部兜住，产物均预算内；4 次截停输出中四标题仍齐全（Facts 放最后的布局优势），经重写+截断后最终记忆亦四标题齐全。reader 无截停（completion 最大 512）。最长单次调用 41.64s（compressor，ok）。未复现首组的间歇性挂起。

## 汇总

（8 个 run 全部完成，repeats=1。以下全部数字直读各 run 的 `reports/summary.json`、`repeat_000/<strategy>/reports/metrics.json`、`api_calls/*.jsonl` 与 `memories/**/*.json`，与任务交叉核对参考表逐项一致，**无不符项、无产物缺失**。）

### 口径与可比性 caveat

- $\mathrm{micro}=\frac{\text{正确题数}}{\text{planned 题数}}$（518，reader 失败题计 0 分留在分母）；$\mathrm{macro}=\frac{\text{全对 goal 数}}{\text{planned goal 数}}$（100）。
- **caveat（仅 random 组）**：首组 run 有 34 题 reader 端点瞬时失败（random@5% 与 @10% 各 17 题，计 0 入分母；no_context / full_context 均 0 失败），其余 7 个 run 全部 0 失败。若失败题与已评测题正确率同分布，random 两预算 micro 可能被低估约 **0.06–0.17pp**，不改变任何排名与结论；跨组比较 random 时须注意此口径差异。
- 参照条件 no_context（baseline）/ full_context（topline）不随预算重复，micro/macro 各一值。

### 10 组总表（压缩条件按 micro@10% 降序；参照条件置顶/置底）

| 排名 | 组 | 类别 | micro@5% | micro@10% | macro@5% | macro@10% | 压缩 LLM 调用 | 预算占用@5% | 预算占用@10% | 失败题@5%/@10% |
|---|---|---|---|---|---|---|---|---|---|---|
| 置顶 | full_context | topline | 85.71% | 85.71% | 47.00% | 47.00% | 0 | — | — | 0/0 |
| 1 | free_summary v2 | 压缩·自由摘要 | 23.75% | **39.38%** | 2.00% | 6.00% | 364 | 95.91% | 93.62% | 0/0 |
| 2 | structured_summary v2 | 压缩·结构化 | 22.20% | 35.33% | 2.00% | 3.00% | 328 | 95.59% | 84.42% | 0/0 |
| 3 | structured_summary v1 | 压缩·结构化 | **24.13%** | 34.36% | 4.00% | 6.00% | 381 | 98.57% | 96.09% | 0/0 |
| 4 | free_summary v1 | 压缩·自由摘要 | 19.69% | 32.05% | 1.00% | 8.00% | 365 | 96.77% | 94.27% | 0/0 |
| 5 | relevant_chunks v3 | 压缩·选择式 | 10.62% | 19.69% | 0.00% | 1.00% | 100 | 99.96% | 99.98% | 0/0 |
| 6 | relevant_chunks v2 | 压缩·选择式 | 5.21% | 10.81% | 0.00% | 0.00% | 0 | 99.95% | 99.97% | 0/0 |
| 7 | relevant_chunks v1 | 压缩·选择式 | 5.02% | 9.85% | 0.00% | 1.00% | 0 | 72.73% | 84.79% | 0/0 |
| 8 | random_chunks | 压缩·随机基线 | 1.93% | 5.21% | 0.00% | 0.00% | 0 | 71.29% | 84.66% | **17/17** |
| 置底 | no_context | baseline | 0.19% | 0.19% | 0.00% | 0.00% | 0 | — | — | 0/0 |

- 正确题数（/518）：random 10/27；relevant v1 26/51、v2 27/56、v3 55/102；free v1 102/166、v2 123/204；structured v1 125/178、v2 115/183；no_context 1；full_context 444。全对 goal 数（/100）：free v1 1/8、free v2 2/6、structured v1 4/6、structured v2 2/3、relevant v1 0/1、v3 0/1，其余 0；full_context 47。
- 调用计数（`api_calls/*.jsonl` 直数）：首组 reader 2072（ok 2038 / failed 34）、judge 2038（全 ok，reader 失败题不触发 judge）、compressor 0；其余 7 组各 reader 1036 / judge 1036 全 ok；compressor：relevant v3 100（run 级精排缓存）、free v1 365、free v2 364、structured v1 381、structured v2 328，全 ok。压缩 LLM 调用 = initial 200（100 goals × 2 预算）+ 重写次数（v3 为 100 次精排、无重写）。
- 排名对 micro@5% 略有不同：structured v1（24.13%）> free v2（23.75%）> structured v2（22.20%）> free v1（19.69%），第 5–8 名顺序不变。

### 压缩方法排名与差距（相对 baseline 增益 / 相对 topline 达成率）

定义：$\mathrm{gain}=\mathrm{micro}_{\text{方法}}-\mathrm{micro}_{\text{no\_context}}$（0.19%）；$\mathrm{attainment}=\frac{\mathrm{micro}_{\text{方法}}}{\mathrm{micro}_{\text{full\_context}}}$（85.71%）。按 micro@10% 降序：

| 排名 | 方法 | gain@5% | gain@10% | 达成率@5% | 达成率@10% | 10%/5% micro 比 |
|---|---|---|---|---|---|---|
| 1 | free v2 | +23.55pp | +39.19pp | 27.70% | **45.95%** | 1.66 |
| 2 | structured v2 | +22.01pp | +35.14pp | 25.90% | 41.22% | 1.59 |
| 3 | structured v1 | +23.94pp | +34.17pp | **28.15%** | 40.09% | 1.42 |
| 4 | free v1 | +19.50pp | +31.85pp | 22.97% | 37.39% | 1.63 |
| 5 | relevant v3 | +10.42pp | +19.50pp | 12.39% | 22.97% | 1.85 |
| 6 | relevant v2 | +5.02pp | +10.62pp | 6.08% | 12.61% | 2.07 |
| 7 | relevant v1 | +4.83pp | +9.65pp | 5.86% | 11.49% | 1.96 |
| 8 | random | +1.74pp | +5.02pp | 2.25% | 6.08% | 2.70 |

全部压缩条件落在 (no_context, full_context) 区间内，结果有效。最强条件 free v2 @10% 也不足 topline 的一半（45.95%），5%→10% 预算翻倍带来的 micro 提升普遍不足 2 倍（摘要族 1.42–1.66），说明瓶颈在压缩阶段的信息损失而非 reader 端预算。

### 方法族结论

**选择式原文片段（relevant v1→v2→v3）**：v1→v2 是三级部分填充的**装入修复**——预算占用从 72.73%/84.79% 拉满到 99.95%/99.97%，但 micro 仅 +0.19pp/+0.97pp，说明「装得更满」本身增益很小；v2→v3 引入 **LLM 语义精排**（100 次 compressor 调用，占用不变），micro +5.41pp（×2.04）/+8.88pp（×1.82）——**增益主要来自选得准，而非装得满**。即便最强的 v3，@10% 达成率也只有 22.97%：逐字 chunk 拼接在低预算下的信息密度天花板明显低于生成式摘要。

**自由摘要（free v1→v2）**：v2（证据优先级组织）较 v1 +4.05pp/+7.34pp，**free v2 @10% 39.38% 为全场最佳压缩条件**（达成率 45.95%），@5% 23.75% 也仅次于 structured v1。free v1 @10% 的 macro 8.00% 为全场压缩条件最高（8 个全对 goal），说明 v1 在部分 goal 上能完整覆盖全部题目，但 v2 的 micro 优势更稳定。

**结构化（structured v1→v2）**：**structured v1 @5% 24.13% 为 @5% 最佳**（四标题骨架在小预算下证据组织效率高）。v2（draft 四节布局）完全修复了 v1 的截断后结构崩塌（最终记忆四标题齐全 196/200 vs 25/200），但 **micro 未获实质提升**：@5% −1.93pp（22.20%）、@10% 仅 +0.97pp（35.33%），macro 两预算均降（2%/3% vs 4%/6%）。机制：「前三节各至多 1 条紧凑条目」约束使初始输出更短、@10% 预算占用降至 84.42%（v1 96.09%），且 Facts 放最后使前缀截断先削证据节——**结构保护与信息保留存在内在张力，证据不足/预算利用率低抵消了结构完整性收益**。

**族间排序**：@10% 自由摘要族最强（free v2 39.38%），结构化族次之且两版接近（35.33%/34.36%）；@5% 结构化 v1 与 free v2 基本打平（24.13% vs 23.75%）。选择式族全面弱于摘要族（最强 v3 不足 free v1 的 2/3），随机基线远低于所有定向方法。

**逐数据集强弱观察**（micro，摘要族 + relevant v3 内比较；题数见测评设定）：

| 数据集 | @5% 最佳 | @10% 最佳 | 观察 |
|---|---|---|---|
| HELMET（61） | free v2 31.15% | free v2 50.82% | 自由摘要族明显占优，structured 两版 19.67–36.07% |
| Loong（53） | free v1 / sv1 39.62%（并列） | free v1 50.94% | 两 structured 版均现预算倒挂（@10% 33.96% < @5%），超大 context 侧 @10% 利用率低 |
| LongBench-v2（8） | sv2 37.50% | free v2 62.50% | 仅 8 题，样本过小，波动不作结论依据 |
| LEval（148） | free v2 18.24% | sv2 31.08% | sv2 @10% 刷新压缩方法最佳；整体达成率低（topline 89.86%），长文档多跳题最难压缩 |
| MeetingBank（102） | free v2 14.71% | free v2 31.37% | 分散证据题，sv2 紧凑约束受损最大（@5% 仅 6.86%） |
| SWE-agent（51） | sv2 64.71% | sv1 78.43% | **结构化族强势数据集**（事实—规则结构契合），sv1 @10% 78.43% 逼近 topline 96.08%；sv2 @10% 回落至 66.67%（Facts 被截） |
| LongCodeBench（95） | sv2 23.16% | sv1 38.95% | 结构化族占优；free v2 35.79% 次之；topline 仅 73.68%，本底最难 |

压缩方法 macro 的全对 goal 高度集中在 SWE-agent（structured 两版全部、free 族部分），其余数据集 macro 基本为 0——低预算下「整 goal 全对」仍非常困难。

### 成本侧对比（compressor 调用 / 重写 / 截断 / 丢弃 token）

| 方法 | compressor 调用 | 其中重写 | 截断份数 | 截断丢弃 token（@5% + @10%） |
|---|---|---|---|---|
| relevant v3 | 100（精排，run 级缓存） | 0 | 0 | 0 |
| free v1 | 365 = 200 + 165 | 165（87+78） | 162（85+77） | 85,307（42,400 + 42,907） |
| free v2 | 364 = 200 + 164 | 164（86+78） | 161（85+76） | 48,813（22,624 + 26,189），**较 v1 −42.8%** |
| structured v1 | 381 = 200 + 181 | 181（94+87） | 181（94+87） | 82,817（37,302 + 45,515） |
| structured v2 | 328 = 200 + 128 | 128（79+49） | 125（78+47） | 25,446（15,166 + 10,280），**较 v1 −69.3%** |

- random / relevant v1 / relevant v2 压缩 LLM 调用为 0（纯检索/装入，无生成）；其 chunk 前缀截断份数：random 8+2、relevant v1 10+2、v2/v3 0。
- **structured v2 成本侧净改善最大**：调用 −13.9%（328 vs 381）、截断丢弃 −69.3%，与其「紧凑条目」设计一致——但这正是 micro 未升的同一机制（输出短 → 证据少）。free v2 调用数几乎持平（364 vs 365）而丢弃 −42.8%，即 v2 提示词让初始输出更接近预算，重写/截断兜底压力更小，是「无代价」的成本改善。

### 核验与清理结论

- **产物齐全**：8 棵正式产物树均含 `run_manifest.json` / `api_calls/` / `repeat_000/<strategy>/{answers,judgments,memories,reports}` / `reports/summary.json`；8/8 run `completed_repeats=1`、无 `.run.lock` 残留。所有记忆产物 status=ok 且 within_budget=true（各组分节已核验）。
- **清理复核**：`runs/` 下无 `smoke_*`、无临时目录/文件（长上下文冒烟 `runs/smoke_longctx_testnew` 及临时 jsonl 已在冒烟通过后删除；`_tmp_verify_sv2_out.json` 已在 sv2 核验后删除，本次复核确认不存在）；本次汇总使用的临时聚合脚本与中间 JSON 已删除。`runs/` 现存：8 棵本批产物树（random_refs / selection_v1/v2/v3 / free_v1/v2 / structured_v1/v2 均 `_testnew_ds`）+ 6 个历史实验目录（selection_v1/v2/v3_val_hy4、selection_v1/v2/v3_valnew_ds，保留不动）+ 11 个本批 run 日志（`*.log`，保留）。
- **安全检查**：本报告不含任何 token/API key/端点密钥（URL 与密钥仅由 `.env` 持有）；公式定界符统一 `$...$` / `$$...$$`；10 组方法（8 压缩条件 + 2 参照条件）全部覆盖。
- 冻结代码（`src/`、`GACC-Bench/` 官方源码、prompts、summary_versions、methods_overview.md、draft.md）未做任何修改；未做 git 提交。