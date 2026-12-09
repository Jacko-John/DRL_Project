# GACC-Bench 记忆选择策略跨模型迁移实验报告（deepseek-v4.1-flash · 百炼兼容模式）

## 背景与实验口径

本报告是 [selection_iteration_report.md](selection_iteration_report.md)（《GACC-Bench 记忆选择策略迭代实验日志》，下称"旧报告"）的后续实验。旧报告在 **hy4-flash**（OpenCode Go 端点）+ **旧 validation.jsonl**（11 contexts / 12 goals / 66 题）上完成了 relevant_chunks 选择策略 v1→v2→v3 的迭代；本实验将同一套策略基建迁移到 **deepseek-v4.1-flash**（阿里云百炼兼容模式端点），并换用重新划分的数据集：

- **模型**：三角色（Compressor / Reader / Judge）统一 `deepseek-v4.1-flash`，端点 `https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`（OpenAI 兼容模式；API key 仅存于 `code/.env`，该文件已被 `.gitignore` 覆盖，本报告以 `sk-sp-H.DHXRYX` 前缀指代，绝不落盘完整 token）。
- **数据**：`GACC-Bench/data/validation_new.jsonl`（24 goals / 12 contexts / 133 题）用于**调参**；`GACC-Bench/data/test_new.jsonl`（100 goals / 50 contexts / 518 题）用于**最终测评**。两者零泄漏（见"数据集统计"节）。
- **不可比口径说明**：本实验与旧报告的结果**不可直接比较**——模型不同（deepseek-v4.1-flash vs hy4-flash）、推理端点不同（百炼兼容模式 vs OpenCode Go）、数据划分不同（validation_new/test_new vs 旧 validation/test，题目与 goal 集合均不同）。旧报告的 hy4-flash 得分仅作历史参考；本实验内部 v1/v2/v3 的相对比较在同一模型、同一数据、同一预算口径下进行，仍然有效。与官方论文表格（固定 DeepSeek-V4-Pro）同样不可直接比较。
- **沿用旧报告的冻结口径**：预算为原文 cl100k_base token 数的 5% 与 10%，$\text{budget\_tokens} = \lfloor \text{source\_tokens} \times \text{ratio} \rfloor$；`base_seed=2026`、`temperature=0.0`、`max_chunk_tokens=256`；指标 $\text{micro\_accuracy} = \frac{\text{答对题数}}{\text{总题数}}$（分母为全部计划题目，失败题计为不对）、$\text{macro\_accuracy} = \frac{\text{全部题目均答对的 goal 数}}{\text{goal 总数}}$；官方 `GACC-Bench/` 源码与 prompts 零修改（sha256 见各 run 的 `metrics.json`）。

---

## API 切换记录

### 三键变更（code/.env，其余键不动）

| 键 | 旧值 | 新值 |
| --- | --- | --- |
| `OPENCODE_BASE_URL` | `https://opencode.ai/inference/go/openai/v1/chat/completions` | `https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1` |
| `OPENCODE_API_KEY` | `oc_sk_4751b71da17c_…`（OpenCode Go key） | `sk-sp-H.DHXRYX…`（百炼兼容模式 token，仅存 .env） |
| `OPENCODE_MODEL` | `hy4-flash` | `deepseek-v4.1-flash` |

`llm.py` 的 URL 拼接逻辑（`_normalize_url` 自动补 `/chat/completions`）无需改动即可适配新端点；重试、审计、脱敏逻辑一律不动。reader/judge 的 CLI 字面默认模型本就是 `deepseek-v4.1-flash`，无需修改。

### 思考模式问题与 enable_thinking:false 解决

`deepseek-v4.1-flash` 在该端点**默认开启思考模式**：小 `max_tokens` 下预算先被 reasoning 消耗，`content` 为空、`finish_reason=length`，触发客户端"模型返回空内容"空响应重试。解决方式：`src/gacc_memory/llm.py` 的 `complete()` payload 增加 `"enable_thinking": False`（端点接受且生效），其余逻辑不动。

探测证据（`max_tokens=16`、prompt "Reply with exactly one word: ok"，关键数字已录于下表，不含 key；原始临时文件 `runs/thinking_probe_evidence.json` 已在核验后清理）：

| 请求 | HTTP | content | reasoning | finish_reason | usage 要点 | 时延 |
| --- | --- | --- | --- | --- | --- | --- |
| 默认（不带 enable_thinking） | 200 | `""`（空） | `reasoning_content` 非空 | `length` | completion 16 = reasoning 15 + text 0 | 0.73s |
| `enable_thinking: false` | 200 | `"ok"` | 无 | `stop` | completion 2（纯文本） | 0.84s |

即：默认思考模式在小预算下必然产出空 content（旧客户端会重试 4 次后失败）；关闭思考后同一请求正常返回。后续真实冒烟（见"基建与冒烟"节）41 + 14 次调用全部一次成功、零空响应重试，交叉验证了该修复。

### 模型别名与快照说明

端点 `GET /compatible-mode/v1/models` 实测同时列出 `deepseek-v4.1-flash`（别名）与 `deepseek-v4.1-flash-1017`（快照），另有 deepseek-v4-pro / deepseek-v4-flash-0731 / deepseek-v4-pro-0813 等共 25 个模型。本实验统一请求**别名** `deepseek-v4.1-flash`，由平台路由到当前快照（1017）；响应体 `model` 字段回显别名本身（冒烟审计日志中全部为 `deepseek-v4.1-flash`）。若平台日后更新别名指向，run_manifest 中记录的请求模型名不变，需以本报告与审计时间戳界定口径。

---

## 数据集统计

以下数字全部由 tiktoken `cl100k_base` 对**去重后的唯一 context** 逐一编码复核（与任务给定数字完全一致）；token 统计按 context 计，goals/questions 按行计。

### 总量与 token 统计

| 数据集 | goals | contexts | questions | context token 均值 | 最大 | 合计 |
| --- | --- | --- | --- | --- | --- | --- |
| validation_new（调参） | 24 | 12 | 133 | 9,741.7 | 40,878 | 116,900 |
| test_new（测评） | 100 | 50 | 518 | 16,449.7 | 214,415 | 822,487 |

- validation_new 最长 context：`Loong_2df1bccca9b87260`（40,878 token）。
- test_new 最长 context：`Loong_d555c2dbf54f066c`（214,415 token / 1,109,533 字符），对应 goal `Loong_d555c2dbf54f066c_g01`（7 题），已提取为超长冒烟输入（见下节）。

### dataset 分布

| dataset | validation_new goals / 题数 | test_new goals / 题数 |
| --- | --- | --- |
| Loong | 2 / 16 | 10 / 53 |
| HELMET | 2 / 12 | 12 / 61 |
| LEval | 6 / 34 | 26 / 148 |
| MeetingBank | 6 / 32 | 22 / 102 |
| SWE-agent | 2 / 9 | 10 / 51 |
| LongBench-v2 | 2 / 8 | 2 / 8 |
| LongCodeBench | 4 / 22 | 18 / 95 |
| **合计** | **24 / 133** | **100 / 518** |

### 零泄漏核验

- `validation_new ∩ test_new`：context_id 交集 **∅**，goal_id 交集 **∅** —— 调参集与测评集零泄漏。
- 与旧划分（validation.jsonl / test.jsonl）存在 context 重叠（新划分是对同一原始池的重新切分，属预期）：validation_new 与旧 validation 重叠 4 个 context、与旧 test 重叠 12 个；test_new 与旧 validation 重叠 7 个、与旧 test 重叠 49 个。由于模型与题目集合均已更换，旧 run 产物不会被复用（run_fingerprint 含输入 sha256 与模型名，异配置同目录自动拒绝），不构成调参→测评泄漏。

---

## 基建与冒烟

### 版本开关与调参键设计（禁改 GACC-Bench/ 官方源码，已遵守）

改动文件：`src/gacc_memory/runner.py`、`src/gacc_memory/strategies.py`、`src/gacc_memory/official_cli.py`、`src/gacc_memory/llm.py`、`code/.env`。

- **ExperimentConfig 新增三字段**：`selection_version: str = "v3"`、`bm25_b: float = 0.5`、`shortlist_token_limit: int = 24000`（含合法性校验：v1/v2/v3、$b \in [0,1]$、限额 ≥ 1）。三字段经 `to_dict()` 进入 `manifest.config` → `run_fingerprint`，异配置复用同一输出目录会被自动拒绝。
- **strategies.py 按 selection_version 路由**（注册名 `relevant_chunks` 不变）：
  - **v1**：`chunk_context(max_chunk_tokens)` + 冻结 `_relevance_scores`（词项重叠/IDF）+ 有正分时丢弃零分块（`candidates = positive if positive else ranked`）+ `_fit_selection` 整块贪心 + 单块 token 前缀截断退化，规则名 `goal_term_idf_greedy_fit_v1`；逐行对照 `git show HEAD:src/gacc_memory/strategies.py` 的 `_fragments` 重接，语义与 HEAD 完全一致（注意 v1 零分块**丢弃**，与 v2 的零分尾部兜底不同）。确定性 0 次 LLM 调用。
  - **v2**：`_relevant_fine` 强制 `llm_client=None`（即使传入客户端也忽略），即细粒度候选 + BM25 排序 + 零分尾部兜底 + 句/词边界部分填充，规则名回显 `goal_term_bm25_partial_fit_v2`。确定性 0 次 LLM 调用。
  - **v3**：现有路径不变（BM25 粗筛 + LLM 编号精排 + run 级缓存 + 失败回退 BM25）。
- **调参键**：`bm25_b` 传入 `_relevance_scores_v2` 的长度归一项（替换原硬编码 `b=0.5`）：

$$\text{score}(q, c) = \sum_{t \in q} \text{IDF}(t) \cdot \frac{f(t,c) \cdot (k_1 + 1)}{f(t,c) + k_1 \cdot \left(1 - b + b \cdot \frac{|c|}{\text{avgdl}}\right)}, \quad \text{IDF}(t) = \ln\left(1 + \frac{N - df(t) + 0.5}{df(t) + 0.5}\right)$$

  其中 $k_1 = 1.2$ 冻结，$b$ 默认 0.5 与历史产物一致；`shortlist_token_limit` 替换 `_SELECTION_SHORTLIST_TOKEN_LIMIT` 的全部使用点（粗筛装入与尾部剔除）。元数据回显实际生效值（`selection.scoring.b`、`selection.shortlist.token_limit`、`selection.selection_version`）。
- **official_cli.py**：新增 `--selection-version {v1,v2,v3}`（默认 v3）、`--bm25-b`（默认 0.5）、`--shortlist-token-limit`（默认 24000）；compressor 客户端仅当（含摘要策略 **或** `selection_version==v3` 且含 relevant_chunks）时创建；dry-run 预估 compressor 调用数 = goals ×（v3 且含 relevant_chunks），v1/v2 预估为 0（实测 dry-run：v1→0、v3→1，--limit 1）。
- **不破坏其他策略**：random_chunks / free_summary / structured_summary / full_context 路径未动（回归见下）。

### 回归（纯内存/假客户端，0 次真实 LLM 调用；临时脚本测完已删除）

在旧 `validation.jsonl` 全部 12 条 × 两预算（5%/10%）上，将新路由产物与旧 hy4 run 的 memories 逐一比对 `memory_sha256`（并逐字比对 memory 正文）：

| 路由 | 对照产物 | 结果 |
| --- | --- | --- |
| v1（传入"调用即断言失败"的假客户端，证明 0 LLM） | `runs/selection_v1_val_hy4` | **24/24 sha 一致** |
| v2（同样传入假客户端，证明强制忽略 LLM） | `runs/selection_v2_val_hy4` | **24/24 sha 一致** |
| v3（假客户端按旧产物元数据注入精排 ranking） | `runs/selection_v3_val_hy4` | **24/24 sha 一致** |

附加断言全部通过：v3 假客户端恰好被调 12 次（每 goal 1 次，跨预算缓存命中）；random_chunks 24/24 确定性一致且不受版本开关影响；`bm25_b=0.9` / `shortlist_token_limit=12000` 元数据回显正确；三新键进 `to_dict` 且异值产生不同 config 字典；`python -m compileall src/gacc_memory` 通过。

### 冒烟 a：validation_new 端到端（真实调用，deepseek-v4.1-flash）

命令：`uv run --locked gacc-d2-official --input GACC-Bench/data/validation_new.jsonl --strategies relevant_chunks --selection-version v3 --budgets 5,10 --repeats 1 --limit 1 --output runs/smoke_valnew_ds`

- 首 goal（context `Loong_2df1bccca9b87260`，40,878 token，10 题）：compression 2/2、reader 20/20、judge 20/20 全部 ok，`status: ok`。
- 审计：compressor 1 条 ok（精排 prompt 15,183 token，时延 4.1s，`selection_mode=llm`、无回退）；reader 20 条 ok（最大 prompt 3,205 token，0.9–2.7s）；judge 20 条 ok（最大 prompt 28,895 token，0.8–1.5s）。**41/41 一次成功，零失败、零空响应重试**。
- 预算利用率 100%（2,043/2,043 与 4,087/4,087）；micro 10%/20% 仅为 --limit 1 冒烟口径，不作得分结论。

### 冒烟 b：超长 context 探测（test_new 最长 214,415 token）

输入：`Loong_d555c2dbf54f066c_g01` 单行提取至 `runs/tmp_longctx_input.jsonl`（未放入 GACC-Bench/data）。命令：`uv run --locked gacc-d2-official --input runs/tmp_longctx_input.jsonl --strategies relevant_chunks --selection-version v1 --budgets 5 --repeats 1 --limit 1 --output runs/smoke_longctx_ds`

- **v1 确定性压缩**：0 次压缩调用（`api_calls/compressor.jsonl` 不存在）；845 个 256-token 块，预算 10,720、保留 10,680（99.63%），verbatim=True。
- **reader 7/7 ok**：prompt 约 10.8k token，时延 1.0–1.8s。
- **judge 7/7 ok —— 214k 原文全量入 judge 成功**：单次 prompt_tokens 实测 **228,028–228,198**（约 22.8 万，含原文 + 题目 + 答案 + judge 模板），completion 7–8 token，时延 **1.9–2.2s**，无任何 400 类上下文超限错误。结论：该端点 + deepseek-v4.1-flash 可接受约 228k token 的单次输入，test_new 全量测评（含最长 context）无需截断原文或换模型。
- 冒烟目录 `runs/smoke_valnew_ds`、`runs/smoke_longctx_ds` 与临时输入 `runs/tmp_longctx_input.jsonl`、探测证据 `runs/thinking_probe_evidence.json` 已在结论写定后统一清理（runs/ 已被 .gitignore 覆盖，清理记录见"汇总与结论"节）。

---

## 调参（validation_new）——经用户决策跳过

**经用户决策，跳过超参数调参**，v1/v2/v3 三版均直接使用默认参数在 validation_new 上测评（见下节），不做 $b$ / shortlist 限额扫描。三版公共参数：`--chunk-size 256`（`max_chunk_tokens=256`）、`--budgets 5,10`、`--repeats 1`、`base_seed=2026`、`temperature=0.0`；版本专属参数取 CLI 默认：v1 无额外键；v2 `--bm25-b 0.5`；v3 `--bm25-b 0.5 --shortlist-token-limit 24000`（$k_1=1.2$ 冻结）。**test_new 暂不测评**。

此前一个调参执行被用户取消，`runs/` 下曾遗留其产物：`tune_v2_c1_valnew_ds/`、`tune_v2_c2_valnew_ds/`（两者日志末尾均为 `status: ok`，实际已跑完而非半成品）及 `tune_v2_c1_valnew_ds.log`、`tune_v2_c2_valnew_ds.log`、`_tune_check.py`、`_tune_v2_c1_check.json`。三版测评运行未复用其中任何产物；清理前曾用已跑完的 `tune_v2_c1_valnew_ds` 与正式 `selection_v2_valnew_ds` 逐条比对，得到运行间方差的实测证据（见"validation_new 三版测评"节分析第 5 点），随后全部统一清理。

---

## validation_new 三版测评（deepseek-v4.1-flash，默认参数）

输入 `GACC-Bench/data/validation_new.jsonl`（24 goals / 12 contexts / 133 题，`input_sha256=42c7f98a63a4eac49f1335266ce35bb58f6e71212cd63ec097af7f48fada4535`，与独立 `shasum -a 256` 复核一致）；三角色统一 `deepseek-v4.1-flash`（每条命令显式传 `--compressor-model/--reader-model/--judge-model deepseek-v4.1-flash`）；官方源码与 prompts sha256 与冒烟节完全一致（零修改）。三版串行、每版全新输出目录，均一次跑完、无断点续跑。

### 运行命令

```bash
# v1（冻结词法基线）
uv run --locked gacc-d2-official --input GACC-Bench/data/validation_new.jsonl \
  --strategies relevant_chunks --budgets 5,10 --repeats 1 \
  --selection-version v1 --chunk-size 256 \
  --compressor-model deepseek-v4.1-flash --reader-model deepseek-v4.1-flash --judge-model deepseek-v4.1-flash \
  --output runs/selection_v1_valnew_ds
# v2（确定性 BM25 + 部分填充）：同上去掉 --selection-version v1，改
#   --selection-version v2 --chunk-size 256 --bm25-b 0.5 --output runs/selection_v2_valnew_ds
# v3（BM25 粗筛 + LLM 编号精排）：同上，改
#   --selection-version v3 --chunk-size 256 --bm25-b 0.5 --shortlist-token-limit 24000 --output runs/selection_v3_valnew_ds
```

### 各版方法与调用统计

- **v1**：256-token 顺序分块 + 冻结词项重叠/IDF 打分 + 零分块丢弃 + 整块贪心装入（规则 `goal_term_idf_greedy_fit_v1`），确定性 0 压缩调用。
- **v2**：细粒度候选 + BM25（$k_1=1.2, b=0.5$）+ 零分尾部兜底 + 句/词边界部分填充（规则 `goal_term_bm25_partial_fit_v2`），强制忽略 LLM、0 压缩调用。memories 中 `selection_mode=bm25_fallback`、`fallback_reason=no_llm_client` 为该确定性路由的**预期元数据回显**（48/48 条均如此），不是运行失败。
- **v3**：BM25 粗筛（shortlist 24,000 token）+ LLM 编号精排 + run 级缓存跨预算共享 + 失败回退 BM25（规则 `llm_rerank_bm25_shortlist_partial_fit_v3`）。

| 版本 | compressor | reader | judge | 失败/重试 | 运行时长（约） |
| --- | --- | --- | --- | --- | --- |
| v1 | 0（无审计文件，符合预期） | **266/266 ok** | **266/266 ok** | 0 | 4.5 min |
| v2 | 0（无审计文件，符合预期） | **266/266 ok** | **266/266 ok** | 0 | 5 min |
| v3 | **24/24 ok**（每 goal 1 次；缓存 24 miss + 24 hit，跨预算共享生效） | **266/266 ok** | **266/266 ok** | 0 | 6 min |

v3 精排质量：48/48 条件 `selection_mode=llm`，**fallback 0 次**；抽读条目（`Loong_2df1bccca9b87260_g06`）ranking 解析统计 `returned=valid=260、invalid/duplicated/missing=0、repaired=false`——**该抽读不代表全部**：穷举 48 条 memories 的解析统计，24 goal 中有 **5 个 goal（10/48 条记录，每 goal 两预算各 1 条）`repaired=true`**（`HELMET_93a6` g01 重复 1 / g03 缺失 1、`LEval_8048` g03 缺失 1、`LEval_07d5` g01 缺失 2、`Loong_2df1` g01 重复 1 + 缺失 5），均被编号修复机制兜住、未触发 fallback；compressor 平均时延 3.74s、最大 prompt 18,234 token。三版 memories 均 `verbatim=True` 48/48、`truncations` 全空（v2 部分填充累计 596 块、v3 457 块，v1 为 0）。三版 `run_manifest.json` 的 `selection_version/bm25_b/shortlist_token_limit/max_chunk_tokens/budgets/repeats/base_seed`、三模型名、`input_sha256` 逐项核验正确。

### 得分表（reports/summary.json 与 repeat_000/relevant_chunks/reports/metrics.json）

$\text{micro} = \frac{\text{答对题数}}{133}$，$\text{macro} = \frac{\text{全对 goal 数}}{24}$；失败题 0（三版 questions.failed 均为 0）。

| 版本 | 5% micro | 5% macro | 10% micro | 10% macro | 平均利用率 5% / 10% |
| --- | --- | --- | --- | --- | --- |
| v1 | 1.50%（2/133） | 0.00%（0/24） | 9.77%（13/133） | 0.00%（0/24） | 74.05% / 79.89% |
| v2 | 4.51%（6/133） | 0.00%（0/24） | 13.53%（18/133） | 0.00%（0/24） | 99.93% / 99.98% |
| v3 | **14.29%**（19/133） | 0.00%（0/24） | **29.32%**（39/133） | **4.17%**（1/24） | 99.98% / 99.97% |

差值：**v1→v2** +3.01 pp（5%）/ +3.76 pp（10%）；**v2→v3** +9.77 pp（5%）/ +15.79 pp（10%）；**v1→v3** +12.78 pp / +19.55 pp。利用率为逐 goal `usage_ratio` 的算术平均（compression_usage 24/24 ok）；v1 最低利用率 19.7%（`MeetingBank_e1f67_g05/g06`@10%，与旧验证集"预算翻倍保留量不变"现象同源），v2/v3 修复至 ≈100%。

### 逐数据集 micro（对/总，metrics.json benchmarks 分桶）

| 数据集 | 题数 | v1 5% | v2 5% | v3 5% | v1 10% | v2 10% | v3 10% |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Loong | 16 | 0 | 1 | **4** | 2 | 2 | **6** |
| HELMET | 12 | 0 | 0 | **1** | 0 | 2 | 1 |
| LEval（新） | 34 | 0 | 2 | **4** | 4 | 4 | **7** |
| MeetingBank | 32 | 0 | 0 | **2** | 1 | 0 | **4** |
| SWE-agent | 9 | 2 | 0 | 1 | 2 | 3 | 3 |
| LongBench-v2 | 8 | 0 | 0 | **2** | 1 | 1 | **7** |
| LongCodeBench（新） | 22 | 0 | 3 | **5** | 3 | 6 | **11** |
| **合计** | **133** | **2** | **6** | **19** | **13** | **18** | **39** |

注：LEval 与 LongCodeBench 为旧 validation.jsonl 没有的数据集，合计 56 题（占 42.1%）。

### 分析

1. **增益模式与旧验证集定性一致**：装入修复（v1→v2）收益小（+3.01/+3.76 pp；旧集 0/+1.52 pp），LLM 精排（v2→v3）收益大（+9.77/+15.79 pp；旧集 +7.58/+6.06 pp）。"把预算装满 ≠ 装进正确证据、排序信号从词法升级为语义才是主要杠杆"的结论在换模型 + 换数据后复现，且本次 v1→v2 的增益略大于旧集（新集 LEval/LCB 的词法可匹配证据更多）。
2. **跨语言破零复现并放大**：Loong（英文 goal × 中文季报/公告）v3 4/16（5%）、6/16（10%），两预算均显著高于 v1/v2。抽读 `Loong_2df1bccca9b87260_g01`@10% 的 memories：精排选中 top-6 块的 BM25 得分**全部为 0**（中文财务数据块），LLM 直接把英文 goal 映射到中文证据，机制与旧报告"精排 top-5 中 4 块零分"一致。
3. **macro 首次破零（新现象）**：v3@10% `LongBench-v2_c0429e20126d1e29_g05`（北京市政府工作报告，教育/交通/公共服务 capacity 目标）4 题全对，macro 4.17%——旧验证集三版两预算 macro 全 0，本次是该系列实验首个全对 goal。且 **v3@5% 七个数据集全部非零**（旧集 5% 下 HELMET/MeetingBank 仍零）。
4. **新数据集表现分化**：LongCodeBench 是 v3 最大受益者之一（10% 达 11/22 = 50%，v1 仅 3/22）；LEval 题量最大（34 题）但得分率低（v3@10% 仅 7/34 ≈ 20.6%），其中 `LEval_07d53`/`LEval_8048` 两个 context 的多数 goal 接近零分，与 MeetingBank（v3@10% 4/32）共同构成剩余瓶颈——小预算下证据覆盖不足与精排器能力，而非装入。
5. **SWE-agent 词法强项局部回吐复现**：@5% v1 2/9 → v2 0/9 → v3 1/9（v1 的 q050/q074 在 v2/v3 丢失，v3 新增 q072）；@10% v3 3/9 与 v2 持平。与旧报告"细粒度/精排挤掉整块顺带证据"的回吐模式一致，幅度在 ±1–2 题的运行间方差量级边缘，不宜过度解读。**运行间方差实测证据**：被取消调参前已跑完的 `runs/tune_v2_c1_valnew_ds` 与正式 `selection_v2_valnew_ds` 完全同配置（v2 默认参数、同输入、同模型），memories **48/48 `memory_sha256` 相同**（选择环节确定性成立），但 judgments 逐题比对：@5% **4 题翻转**（两方向各 2，净 0，两次均 6/133）、@10% **6 题翻转**（净 −2 题，16/133 vs 18/133）——即 `temperature=0` 下 reader/judge API 的运行间方差实测可达 **±2 题（$2/133 \approx 1.5$ pp）**。tune 产物已在数字录入本报告后清理，以上以清理前的逐条比对为准。
6. **口径提醒（不可比）**：本节数字与旧报告（hy4-flash × 旧 validation.jsonl，66 题/12 goals）**不可直接比较**——模型、端点、题目与 goal 集合均不同（见"背景与实验口径"节）；上文所有"模式一致"均指定性增益结构，非数值对齐。与官方论文表格（DeepSeek-V4-Pro）同样不可比。本节内部 v1/v2/v3 对比在同一模型、同一数据、同一冻结口径下有效。

产物目录：`runs/selection_v1_valnew_ds`、`runs/selection_v2_valnew_ds`、`runs/selection_v3_valnew_ds`（各含 `run_manifest.json`、`api_calls/`、`repeat_000/relevant_chunks/{memories,answers,judgments,reports}`、`reports/summary.json`）；运行日志 `runs/selection_v{1,2,3}_valnew_ds.log`；核验脚本 `runs/_valnew_check.py`（临时，已统一清理）。

---

## test_new 三版测评

（预留：v1/v2/v3 在 test_new 上的正式测评得分表与分析。）

## 汇总与结论

### 三版总对比（validation_new，deepseek-v4.1-flash，默认参数，repeats=1）

$\text{micro} = \frac{\text{答对题数}}{133}$，$\text{macro} = \frac{\text{全对 goal 数}}{24}$；数字以各 run 的 `reports/summary.json` 与 `repeat_000/relevant_chunks/reports/metrics.json` 为准（已逐项复核）。

| 版本 | 5% micro | 5% macro | 10% micro | 10% macro | 平均利用率 5% / 10% | compressor 调用 | verbatim |
| --- | --- | --- | --- | --- | --- | --- | --- |
| v1（词法基线） | 1.50%（2/133） | 0/24 | 9.77%（13/133） | 0/24 | 74.05% / 79.89% | 0（确定性） | 48/48 |
| v2（BM25 + 部分填充） | 4.51%（6/133） | 0/24 | 13.53%（18/133） | 0/24 | 99.93% / 99.98% | 0（强制忽略 LLM） | 48/48 |
| v3（BM25 粗筛 + LLM 精排） | **14.29%**（19/133） | 0/24 | **29.32%**（39/133） | **4.17%（1/24）** | 99.98% / 99.97% | **24/24 ok**（24 miss + 24 hit 缓存，fallback 0） | 48/48 |

三版 reader/judge 均 266/266 ok、失败题 0、`truncations` 全空。

### 迭代逻辑链（与旧验证集定性一致）

1. **装入修复（v1→v2）**：+3.01 pp（5%）/ +3.76 pp（10%），利用率从 74.05%/79.89% 修复至 ≈100%——收益小，"把预算装满 ≠ 装进正确证据"。
2. **LLM 精排（v2→v3）**：+9.77 pp（5%）/ +15.79 pp（10%）——排序信号从词法升级为语义才是主要杠杆；v1→v3 累计 +12.78 / +19.55 pp。增益结构与旧报告（hy4-flash × 旧 validation）定性一致。
3. **跨语言破零复现**：Loong（英文 goal × 中文文档）v3 达 4/16（5%）、6/16（10%）；抽读 `Loong_2df1bccca9b87260_g01`@10%，精排 top-6 块 BM25 得分**全部为 0**，被 LLM 直接提前——词法零分证据靠语义精排召回，机制与旧报告一致。
4. **macro 首次破零（新现象）**：v3@10% `LongBench-v2_c0429e20126d1e29_g05` 4 题全对（已按 answers/judgments 逐题复核），为该系列实验首个全对 goal；且 **v3@5% 七个数据集全部非零**（旧集 5% 下 HELMET/MeetingBank 仍零）。

### 剩余瓶颈

- **LEval**：题量最大（34 题）但 v3@10% 仅 7/34 ≈ 20.6%，`LEval_07d53`/`LEval_8048` 多数 goal 接近零分；**MeetingBank** v3@10% 仅 4/32。瓶颈在小预算下的证据覆盖与精排器能力，而非装入。
- **SWE-agent 词法强项局部回吐**：@5% v1 2/9 → v3 1/9，精排挤掉整块顺带证据，幅度在运行间方差量级边缘。
- **运行间方差**：`temperature=0` 下 reader/judge API 实测 ±1–2 题（≈1.5 pp）——同配置两次 v2 run memories 48/48 sha 相同，judgments @5% 4 题翻转（净 0）、@10% 6 题翻转（净 −2，16/133 vs 18/133），证据详见"validation_new 三版测评"节分析第 5 点。单次 repeat 的 ±1–2 题差异不宜过度解读。

### 口径说明

- 与旧报告（hy4-flash × 旧 validation.jsonl，66 题/12 goals）**不可比**：模型、端点、题目与 goal 集合均不同；所有"一致"均指定性增益结构。与官方论文表格（DeepSeek-V4-Pro）同样不可比。
- **test_new 暂未测评**（用户决策）；**调参已跳过**（用户决策），三版均默认参数（$b=0.5$、shortlist 24,000、$k_1=1.2$ 冻结）。
- `deepseek-v4.1-flash` 为**滚动别名**（当前路由快照 -1017，端点同时列出 `deepseek-v4.1-flash-1017` 可作固定快照备选）；若平台更新别名指向，需以审计时间戳界定口径。
- v3 精排解析修复：5/24 goal（10/48 条）`repaired=true`，编号修复机制全部兜住、fallback 0（详见三版测评节）。

### 后续方向

1. **test_new 正式测评**（100 goals / 518 题，超长 context 已冒烟验证 228k token 输入可行）；
2. **混合排序**：词法 + 语义融合，缓解 SWE 类词法强项回吐；
3. **LEval / MeetingBank 证据覆盖**：提升小预算下的证据召回（如 shortlist 限额与粗筛信号改进），针对剩余瓶颈数据集。

### 产物清理记录

结论写定后已清理全部临时产物：冒烟 `runs/smoke_valnew_ds`、`runs/smoke_longctx_ds`、`runs/tmp_longctx_input.jsonl`、`runs/thinking_probe_evidence.json`；被取消调参遗留 `runs/tune_v2_c1_valnew_ds`、`runs/tune_v2_c2_valnew_ds` 及同名 `.log`、`runs/_tune_check.py`、`runs/_tune_v2_c1_check.json`、`runs/_valnew_check.py`（tune 方差证据数字已先录入本报告）。`runs/` 仅保留 6 个正式目录：`selection_v{1,2,3}_val_hy4`（旧）与 `selection_v{1,2,3}_valnew_ds`（本次）及后者运行日志。

## 阶段0基建评审与修复记录

### 评审结论摘要

对阶段0基建（客户端 / 策略 / 配置 / CLI 适配层）的代码评审结论：**无 Critical；1 Major + 2 Minor，均已修复；3 Info，知悉并接受**。修复为小范围加固，硬约束是当前 `.env` 组合（百炼兼容端点 + `deepseek-v4.1-flash`）下运行行为与记忆输出字节完全不变，不改 manifest 既有字段结构（避免 fingerprint 变化），不改 `GACC-Bench/` 官方源码。

### 修复点

1. **Major#1 — `enable_thinking` 硬编码参数化**（`src/gacc_memory/llm.py`、`official_cli.py`、`.env`）：`OpenCodeClient.__init__` 新增 `enable_thinking: Optional[bool] = None`；`complete()` 仅当显式设置时向 payload 注入 `enable_thinking`，未设（None）不注入该键（适用于不支持该参数的端点）。CLI 从环境变量 `GACC_ENABLE_THINKING` 读取（`false`/`0`→False，`true`/`1`→True，未设→None，非法值报错），统一传入 compressor/reader/judge 三个客户端。`.env` 新增 `GACC_ENABLE_THINKING=false`，与旧硬编码行为一致；注入位置保持 payload 键序（model → messages → enable_thinking → temperature）不变，请求字节与旧实现相同。
2. **Minor#2 — 默认值单一来源**（`strategies.py`、`runner.py`、`official_cli.py`）：`_SELECTION_SHORTLIST_TOKEN_LIMIT` 提升为公开常量 `DEFAULT_SHORTLIST_TOKEN_LIMIT = 24000`（保留旧名别名兼容），新增 `DEFAULT_BM25_B = 0.5`；`ExperimentConfig`、CLI argparse、`MemoryStrategies` 与 `_relevance_scores_v2` 的默认值均改为 import 引用这两个常量，数值不变（$b=0.5$、shortlist 24,000）。
3. **Minor#3 — dry-run plan 回显增强**（`official_cli.py`）：plan 新增 `compressor_url`/`reader_url`/`judge_url`（不含任何 key）、`enable_thinking` 生效值，以及 `config_sources` 逐键来源标注（进程环境变量覆盖 / .env / 默认），用于发现 shell 残留 export 覆盖 `.env` 的情况（`_load_env` 为 setdefault 语义）。仅加回显，`_load_env` 语义与 manifest 均未改动。

### 回放回归证据（纯内存/假客户端，零真实 LLM 调用）

- **v1/v2**：旧 validation 12 goals × 两预算（5%/10%）内存重建，`memory_sha256` 与记忆正文与 `runs/selection_v1_val_hy4`、`selection_v2_val_hy4` 正式产物逐一相同，各 **24/24**。
- **v3**：假客户端按 `prompt_sha256` 注入 `selection_v3_val_hy4` 历史精排输出（prompt 构造与历史完全一致，否则直接报错），重建 ranking（`candidate_order` + `ranking` 修复统计）与 `memory_sha256` 均与正式产物相同，**24/24**；每 goal 仅 1 次精排（12 次，run 级缓存生效）。合计 **72/72**。
- **enable_thinking payload**（假 transport 捕获）：`GACC_ENABLE_THINKING=false` 时 payload 含 `false` 且键序与旧硬编码一致；未设时不含该键；`true` 时含 `true`；环境变量解析（含大小写/空白/非法值）全部断言通过。
- **dry-run**：真实 CLI 入口两次 dry-run，默认参数仍为 24000/0.5/v3；URL 回显正确且 plan 全文不含 key；模拟 shell 残留 export（`GACC_READER_URL`/`GACC_ENABLE_THINKING`）时 `config_sources` 正确标注“进程环境变量覆盖”。dry-run 不产生任何 `runs/` 写入。
- `compileall` 通过；全仓 grep 确认完整 API token 仍仅存 `code/.env`（本报告以 `sk-sp-H.DHXRYX` 前缀指代）。临时自测脚本已删除，`runs/` 产物与本报告既有章节未动，代码未 git 提交。

### 行为与产物不变声明

在当前 `.env` 组合（百炼兼容端点 + `deepseek-v4.1-flash` + `GACC_ENABLE_THINKING=false`）下，修复后的请求 payload 字节、策略路由、记忆输出字节与既有正式产物完全一致（72/72 回放证据如上）；`ExperimentConfig` 字段集合与默认值未变，manifest 结构与 `run_fingerprint` 不变，三版 valnew 产物继续有效、同目录续跑不会被拒。

### Info 项说明（知悉，不修改）

1. **思考开关不进 manifest**：`GACC_ENABLE_THINKING` 不加入 `ExperimentConfig`/manifest，以免改变既有 fingerprint。已知局限：**思考开关状态以本报告与 `.env` 为准，manifest 不留痕**；若未来切换开关重跑，需在新输出目录并在报告中另行记录口径。
2. **极小 shortlist 降级可观测**：`shortlist_token_limit` 小到装不下任何候选时，v3 回退 BM25 序并在产物 `selection.fallback_reason="empty_shortlist"` 中留痕，不会静默失败；现有默认 24,000 下未触发。
3. **惰性参数进 fingerprint 属安全方向**：`bm25_b`/`shortlist_token_limit` 虽在 v1 路由下不影响输出，但进 `manifest.config → run_fingerprint` 会使异参数同目录被拒——宁可误拒不可误复用，属安全方向，接受该保守性。
