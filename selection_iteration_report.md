# GACC-Bench 记忆选择策略迭代实验日志

## 实验总设定

- **数据**：`GACC-Bench/data/validation.jsonl` 全量验证集，11 个上下文 / 12 个 goal / 66 题（`input_sha256 = c0eaa08a…fc5181f`，见各 run 的 `metrics.json`）。数据集构成（按题数）：HELMET 15、LongBench-v2 8、Loong 6、MeetingBank 25、SWE-agent 12。
- **预算**：原文 token 数的 5% 与 10%（cl100k_base 计数，`budget_tokens = floor(source_tokens × ratio)` 由官方 evaluate.py 决定）。
- **重复**：`repeats=1`（产物目录为 `repeat_000`，编号从 0 起始），`base_seed=2026`，`temperature=0.0`，`max_chunk_tokens=256`。
- **模型（重要偏离说明）**：原任务指定三角色（Compressor/Reader/Judge）统一使用 `deepseek-v4.1-flash`（via OpenCode Go 订阅专用 endpoint）。v1 首次冒烟运行期间该模型被 workspace 控制台禁用（judge 全部返回 HTTP 403 `permission_error: Model access is disabled`，`GET /models` 仅剩 `hy4-flash`），**经用户批准，三角色全部改用 `hy4-flash`**，并显式传参 `--compressor-model hy4-flash --reader-model hy4-flash --judge-model hy4-flash`。因此本日志所有结果的模型口径为 hy4-flash；此外 flash 级模型本身就偏离官方论文固定的 DeepSeek-V4-Pro，**结果不可与官方表格直接比较**，仅用于本仓库内 v1/v2/v3 的相对比较。
- **评测流程**：压缩（策略产出 memory）→ Reader 仅凭 memory 答题 → Judge 对照完整原文判分。指标：
  - $\text{micro\_accuracy} = \dfrac{\text{答对题数}}{\text{总题数}}$（分母为全部计划题目，`denominator=all_planned_cases`，失败题计为不对）；
  - $\text{macro\_accuracy} = \dfrac{\text{全部题目均答对的 goal 数}}{\text{goal 总数}}$。
- **运行入口**：`uv run --locked gacc-d2-official`（`src/gacc_memory/official_cli.py`），适配层 `official.py` 动态 import 官方 `GACC-Bench/evaluate.py`，官方源码与 prompts 不做任何修改（sha256 见 `metrics.json` 的 `official_source_sha256`）。
- **每版独立输出目录的原因**：官方 evaluate.py 的产物路径只由预算比例与输入清单推导、不含策略/版本名，多版本共用目录会互相覆盖 memories/answers/judgments/reports；且 run_manifest 一旦落盘即用于断点续跑判定，换模型后复用旧目录会静默复用异模型产物。故每版（及每次模型变更）使用全新目录：v1 正式目录 `runs/selection_v1_val_hy4`，冒烟 `runs/smoke_v1_val_hy4`；后续 v2/v3 沿用 `*_hy4` 命名。旧目录 `runs/smoke_v1_val`（含 deepseek reader + 403 judge 的混合产物）与 `runs/selection_v1_val`（仅 dry-run，无产物）保留待统一清理，不复用。
- **API 卫生**：key 仅从 `.env` 读取，不写入任何代码/文档/日志；调用日志中的错误信息已脱敏。

---

## v1：现状基线（词法打分 + 整块贪心装入）

### 方法描述

策略 `relevant_chunks`（`src/gacc_memory/strategies.py`，本阶段未做任何修改），纯词法、0 次压缩 LLM 调用：

1. **分块**：`sequential_paragraph_sentence_whitespace_v1` 规则，按段落/句子/空白顺序切分，每块至多 256 token（块大小可变，常小于 256）。
2. **打分**：goal 文本小写后经正则 `[a-z0-9_]+|[\u4e00-\u9fff]` 提取词项（英文按词、中文按单字），对每块计算
   $$\text{score}(c) = \frac{\sum_{t \in G} \text{tf}(t, c) \cdot \text{idf}(t)}{\sqrt{\max(1, |c|)}}, \qquad \text{idf}(t) = \log\!\left(1 + \frac{N - \text{df}(t) + 0.5}{\text{df}(t) + 0.5}\right)$$
   其中 $G$ 为 goal 词项集合、$N$ 为块总数、$\text{df}(t)$ 为含 $t$ 的块数。**无停用词过滤**（"the/and/of/s/its/understand" 等全部参与打分），**无跨语言能力**（英文 goal 词项无法匹配中文正文）。
3. **候选集**：按分数降序（同分按块序）取**正分块**为候选；若全零则回退为按原序的全体块（本次运行 12 个 goal 均未触发全零回退，`zero_score_fallback=False`）。
4. **装入**：按候选顺序贪心装入**整块**，以"已选块按原文顺序拼接后的实际 token 数 ≤ 预算"为准；**不做部分填充**——剩余预算装不下下一个完整块时直接跳过该块继续尝试更小的块。
5. **退化路径**：若没有任何完整块能装入预算（预算 < 最小候选块），取第一候选块做**前缀截断**（`no_complete_chunk_fits`，`cl100k_base_token_prefix`），此时输出非逐字（`verbatim=False`）。
6. **输出**：选中块按原文顺序拼接，除上述截断退化外逐字保留原文。

### 运行配置与命令

```bash
# dry-run 核对（12 goals / 66 题 / reader 132 / judge 132 / compressor 0）
uv run --locked gacc-d2-official --input GACC-Bench/data/validation.jsonl \
  --strategies relevant_chunks --budgets 5,10 --repeats 1 \
  --compressor-model hy4-flash --reader-model hy4-flash --judge-model hy4-flash \
  --output runs/selection_v1_val_hy4 --dry-run

# 冒烟（--limit 1，runs/smoke_v1_val_hy4）：compression 2/2、reader 12/12、judge 12/12 全部 ok

# 全量正式运行（同命令去掉 --dry-run，输出 runs/selection_v1_val_hy4）
uv run --locked gacc-d2-official --input GACC-Bench/data/validation.jsonl \
  --strategies relevant_chunks --budgets 5,10 --repeats 1 \
  --compressor-model hy4-flash --reader-model hy4-flash --judge-model hy4-flash \
  --output runs/selection_v1_val_hy4
```

默认 `qps=2`、`workers=8`、`max_attempts=4`。调用与失败统计（来自 `runs/selection_v1_val_hy4/api_calls/*.jsonl` 与 `repeat_000/relevant_chunks/reports/results.jsonl`）：

| 项目 | 数值 |
|---|---|
| compressor LLM 调用 | 0 |
| reader 调用 | 132（ok 132 / failed 0），平均时延 15.9 s |
| judge 调用 | 132（ok 132 / failed 0），平均时延 5.9 s |
| 题目判定覆盖 | 66 题 × 2 预算 = 132，全部 status=ok，failure=0 |
| reader+judge 墙钟跨度 | 约 6.7 分钟（14:05:21Z–14:12:04Z，2026-12-07） |
| 实际模型 | 三角色均 hy4-flash（api_calls 逐条 model 字段核验） |

### 得分表（来自 metrics.json / summary.json）

| 预算 | micro（对/总） | macro（全对 goal/总） | 平均预算 token | 平均保留 token | 平均预算利用率 |
|---|---|---|---|---|---|
| 5% | **4.55%**（3/66） | **0.00%**（0/12） | 548.50 | 476.00 | **74.29%** |
| 10% | **9.09%**（6/66） | **0.00%**（0/12） | 1097.58 | 967.25 | **79.56%** |

按数据集的 micro 正确率（对/总，来自 results.jsonl 逐题 grade 汇总，与 metrics.json 分桶一致）：

| 数据集 | 题数 | 5% | 10% |
|---|---|---|---|
| HELMET | 15 | 0/15（0.0%） | 0/15（0.0%） |
| LongBench-v2 | 8 | 1/8（12.5%） | 1/8（12.5%） |
| Loong | 6 | 0/6（0.0%） | 0/6（0.0%） |
| MeetingBank | 25 | 0/25（0.0%） | 0/25（0.0%） |
| SWE-agent | 12 | 2/12（16.7%） | 5/12（41.7%） |

仅有的得分点：LongBench-v2_94a2d3c2e6a28c9a_q010（两预算均对，Nemotron-4-340B 技术报告）；SWE-agent_4cde7960bf08540a 的 q017/q102（两预算均对）与 q158（仅 10%）；SWE-agent_9184fa35386f0460 的 q117/q151（仅 10%）。即全部得分集中在英文代码/技术报告类上下文，占 66 题 69.7%（46/66）的 MeetingBank+HELMET+Loong 三个数据集在两预算下**全部零分**，macro 因此为 0。

### 逐 goal 预算利用率与得分明细（results.jsonl + memories/*.json）

| goal_id | 数据集 | 题数 | 源 token | 利用率 5% | 利用率 10% | 对题 5% | 对题 10% |
|---|---|---|---|---|---|---|---|
| HELMET_2633407ab0db0559_g07 | HELMET | 7 | 4690 | **44.9%** | 76.8% | 0 | 0 |
| HELMET_93a6b9620b1a3603_g01 | HELMET | 8 | 4014 | 98.5% | **63.8%** | 0 | 0 |
| LongBench-v2_94a2d3c2e6a28c9a_g01 | LBv2 | 4 | 22439 | 98.5% | 94.2% | 1 | 1 |
| LongBench-v2_c0429e20126d1e29_g04 | LBv2 | 4 | 17291 | 88.7% | 88.4% | 0 | 0 |
| Loong_2df1bccca9b87260_g06 | Loong | 6 | 40878 | 98.5% | 94.4% | 0 | 0 |
| MeetingBank_3390f19717e2c1c5_g03 | MB | 5 | 2600 | **41.5%** | 98.5% | 0 | 0 |
| MeetingBank_3390f19717e2c1c5_g04 | MB | 5 | 2600 | **41.5%** | 98.5% | 0 | 0 |
| MeetingBank_5ed3f9d5f25bb338_g05 | MB | 4 | 6404 | 90.0% | 84.7% | 0 | 0 |
| MeetingBank_e1f671009464c2d9_g06 | MB | 5 | 2335 | **39.7%** | **19.7%** | 0 | 0 |
| MeetingBank_f2084e2682e0869a_g04 | MB | 6 | 2182 | 100.0%（截断） | **65.1%** | 0 | 0 |
| SWE-agent_4cde7960bf08540a_g02 | SWE | 5 | 12163 | 82.6% | 83.0% | 2 | 3 |
| SWE-agent_9184fa35386f0460_g01 | SWE | 7 | 14158 | **67.2%** | 87.5% | 0 | 2 |

### 问题分析（引用具体产物证据）

**问题 1：整块装入不做部分填充，预算利用率低至 20%–45%。**
- `MeetingBank_e1f671009464c2d9_g06`：10% 预算 233 token，仅保留 46 token（利用率 19.7%），5% 也只有 39.7%。memories 元数据显示正分候选块有 10 个，但首选块只有 46 token，其余候选块均大于剩余预算（233−46=187 < 下一块尺寸），整块贪心直接全部跳过——**预算翻倍（116→233）保留量却一个 token 都没增加**。
- `MeetingBank_3390f19717e2c1c5_g03/g04`：5% 预算 130 token 只装入 54 token 的首块（41.5%）；10% 预算 260 恰好装下一整块 256（98.5%），但 25 token 零头仍浪费。
- `HELMET_2633407ab0db0559_g07`：5% 预算 234 只保留 105（44.9%）；`HELMET_93a6b9620b1a3603_g01`：10% 预算 401 只保留一块 256（63.8%）；`MeetingBank_f2084e2682e0869a_g04` 10% 为 142/218（65.1%）、`SWE-agent_9184fa35386f0460_g01` 5% 为 475/707（67.2%）。这些条目全部是"剩余预算 < 下一完整块"即止的模式。

**问题 2：小预算退化为单块前缀截断。**
- `MeetingBank_f2084e2682e0869a_g04` @5%：源文 2182 token，预算仅 109 token，小于任何完整候选块（首选块 256 token），触发 `no_complete_chunk_fits` 前缀截断（`kept_tokens=109, removed_token_start=109`），`verbatim=False`。利用率名义 100%，实际只留下文档开头一段。Reader 对 q037 的回答明确为："Cannot be determined from the provided SOURCE_CONTEXT. It does not state the dates of the first and third requests…"（answers/5_ 对应文件），即所需证据根本不在保留内容里。小源文（MeetingBank 多为 2.2k–2.6k token）× 5% 预算（109–130 token）< 256 token 块粒度，是该数据集 5% 全灭的结构性原因之一。

**问题 3：跨语言词法失效（英文 goal × 中文上下文）。**
- `Loong_2df1bccca9b87260_g06`：goal 为英文（"Understand Shandong Lianke Technology Co., Ltd.'s 2024 first-quarter financial statements…"），上下文为中文季报（40878 token / 173 块）。goal 词项 24 个几乎全是英文词，能匹配中文正文的只有数字 "2024" 等极少数符号。memories 打分显示：173 块中仅 22 块得正分，**top-3 块（score 0.796/0.775/0.563）的匹配词项全部只有 "2024"**，排名第一的块内容是"广联航空…可转债 2024 年付息"公告——与目标公司的利润表毫无关系。结果是利用率高达 98.5%/94.4% 但 6 题全错：Reader 对 q010 回答"Combined amount: Not determinable from the provided SOURCE_CONTEXT… does not include the current-period operating profit or the four profit-table change amounts"。预算花在了错误证据上。本验证集中英文 goal × 中文上下文的仅 Loong 这一条（`LongBench-v2_c0429e20126d1e29_g04` 的北京市政府工作报告为英文正文，其 4 题全错属下述区分度问题，非跨语言问题）。

**问题 4：区分度不足——停用词与泛化词稀释 IDF，块级粒度太粗。**
- goal_terms 中充满 "the/and/of/its/s/understand/including" 等停用词（见各 memories 的 `selection.goal_terms`），它们 df 高、idf 低但仍参与打分与归一；真正的实体词（公司名、专有名词）在中文正文中匹配不到，导致排序被 "2024" 这类高频数字主导。
- 256-token 整块粒度使"块内相关句占比"无法体现：一个块只要蹭到一个 goal 词就整块入选，挤占预算；而含关键证据的块若不含 goal 字面词则完全落选（正分候选集限制，Loong 仅 22/173 块可选）。HELMET 两 goal（气候/货币事实核查类）两预算 15 题全错、`LongBench-v2_c0429e20126d1e29_g04`（英文政府工作报告，利用率 88.7%/88.4% 仍 4 题全错），即词法信号与"事实一致性核查/细粒度数据 lookup"所需证据几乎无字面重叠，预算用满也选不中证据。

### v2 改进方向

1. **细粒度候选**：把候选粒度从 256-token 整块降到句子级（或 64–128 token 滑窗），提高证据密度与装入灵活性。
2. **部分填充**：预算尾部允许对下一候选做句边界内的部分截取，把利用率从 20%–45% 拉满至接近 100%，消除 `no_complete_chunk_fits` 整段前缀截断退化。
3. **停用词过滤**：剔除英文停用词与泛化动词（understand/including/report 等），让 IDF 质量集中在实体词与数字上。
4. **归一修正**：现行 $1/\sqrt{|c|}$ 长度归一偏好短块（46-token 小块排前导致大预算浪费），改为 BM25 式长度归一或按证据密度排序；跨语言场景可加 goal 实体翻译/双语词表映射（仍 0 压缩 LLM 调用的词法方案优先）。

---

## v2：细粒度候选 + 部分填充 + 停用词过滤 + BM25 归一（仍 0 次压缩 LLM 调用）

### 改动动机（引用 v1 证据）

1. **整块装入不部分填充**（v1 问题 1）：`MeetingBank_e1f671009464c2d9_g06` 10% 预算 233 token 只保留 46（19.7%），预算翻倍（116→233）保留量一个 token 不增；多条利用率 41%–67%，两预算平均仅 74.29%/79.56%。
2. **小预算退化**（v1 问题 2）：`MeetingBank_f2084e2682e0869a_g04`@5% 预算 109 < 256-token 块粒度，触发 `no_complete_chunk_fits` 前缀截断（`verbatim=False`），只留下文档开头一段。
3. **停用词稀释 IDF 与短块偏置**（v1 问题 4）：goal_terms 充满 the/and/of/s/understand 等停用词；$1/\sqrt{|c|}$ 归一偏好短块，46-token 小块排前导致大预算浪费。

跨语言语义盲（v1 问题 3，Loong 英文 goal × 中文正文 6 题全错）留给 v3 的 LLM 选块；v2 只做确定性的粒度/装入/打分修复。

### 方法描述（改动文件：`src/gacc_memory/chunking.py`、`src/gacc_memory/strategies.py`）

**1. 细粒度切分 `sentence_merge_fine_v2`（chunking.py 新增 `sentence_spans` / `chunk_context_fine`，原 `chunk_context` 保留供 random_chunks 使用）**：

- 句界规则（确定性正则）：中文句末标点 `。！？；`（含后随闭引号/括号）立即切；英文 `.!?;` 需后接空白或结尾才切（避免小数/缩写误切）；连续换行也作边界。切分无损：全部句段拼接逐字等于原文（代码内置校验）。
- 超长句（> 128 token）按 token 二分硬切至 ≤128，切点优先段落/句子/空白边界（复用 `_preferred_cut`）。
- 相邻短句贪心合并：当前块 < 64 token 且合并后 ≤128 token 则继续并入，否则开新块。候选粒度约 64–128 token（上限 = `max_chunk_tokens//2` = 128，下限 = 64，随 CLI 参数缩放）。本验证集 12 个上下文的细粒度块数为 29–497（v1 为 9–173）。

**2. 打分：停用词过滤 + BM25 式归一（`_relevance_scores_v2`）**：

- goal 词项提取正则不变（`[a-z0-9_]+|[\u4e00-\u9fff]`），但过滤约 110 个英文停用词/泛化动词（a/an/the/and/or/of/to/in/is/are/it/its/this/that/what/which/how/why/understand/include/including/report/describe/summarize/provide/using/based 等，完整小表见 `strategies.py::_STOPWORDS`）及单字母英文词（s/t 等）；数字与中文单字不过滤。若全部被过滤则回退原始词项（本次 12 goal 均触发过滤，`stopwords_filtered=True`，过滤后 goal 词项 12–21 个）。
- 打分公式（tf 饱和 + 温和长度归一，替代 v1 的 $1/\sqrt{|c|}$）：
  $$\text{score}(c) = \sum_{t \in G} \text{idf}(t) \cdot \frac{\text{tf}(t, c) \cdot (k_1 + 1)}{\text{tf}(t, c) + k_1 \left(1 - b + b \cdot \frac{|c|}{\overline{L}}\right)}, \qquad k_1 = 1.2,\ b = 0.5$$
  其中 $G$ 为过滤后 goal 词项集，$|c|$ 为块内词项数，$\overline{L}$ 为全体块平均词项数，idf 沿用 v1 的 $\log(1 + (N - \text{df} + 0.5)/(\text{df} + 0.5))$（$N$ 为细粒度块数）。tf 饱和使重复命中（如 "2024"）不再线性主导排序；$b=0.5$ 的长度归一显著弱于 $1/\sqrt{|c|}$，消除短块偏置。全程无随机。
- 候选集：正分块按分降序（同分按块序）优先；**零分块按排名次序追加在尾部兜底**（v1 只取正分块，跨语言场景正分块总量 < 预算时浪费预算——自测发现 Loong@10% 正分块仅 2799 token < 4087 预算，利用率 68.5%，故新增此兜底）。`zero_score_fallback` 字段语义不变（全零才为 True，本次 12 goal 均 False）。

**3. 部分填充装入 `_fit_selection_fine`（三级填充，全部为原文连续子串）**：

1. **整块优先**：按候选序贪心，以“已选片段按原文顺序拼接后的实际 token 数 ≤ 预算”为准（与 v1 同一口径）。
2. **句边界部分填充**：整块放不下时，在该候选内部的句边界上二分搜索能装下的最大前缀装入（`partial_boundary="sentence"`），后续更小候选仍可继续装入。
3. **词边界填满**：主循环结束后若仍有剩余预算，按候选序对未整块入选的候选（含已部分入选者，从已保留位置继续）在词边界（`\S+\s*`）上二分搜索最大可装前缀，填满为止（`partial_boundary="word"` 或 `"sentence+word"`）。剩余预算通常 < 1 个词。
4. **极端回退**：仅当预算小到连任何候选的第一个词都放不下（pieces 为空）才回退 v1 式 token 前缀截断（记录 `no_complete_chunk_fits` 事件，`verbatim=False`）。本次 24 条件均未触发。

句/词边界前缀均为原文连续子串，逐字保留，`verbatim=True`；元数据新增 `partial_boundary`、`selection.partial_fill_count`、`selection.scoring`、`selection.stopwords_filtered`，原有字段（verbatim/truncations/selected_chunks/budget_utilization 等）全部兼容。输出仍按原文顺序无分隔符拼接。

**4. 接口与隔离**：注册名仍 `relevant_chunks`，CLI 参数不变；`_fragments` 中 random_chunks 走原 v1 路径（`chunk_context` 256 + `_fit_selection`，规则名/元数据不变，自测回归通过）；free_summary/structured_summary 未触碰；compressor 仍 0 次 LLM 调用。

### 快速自测（临时脚本，测完已删除）

全 12 goal × 两预算共 24 条件：**利用率全部 100.00%**（最差 100%，目标 ≥90%）；全部 `verbatim=True`、`truncations=[]`；retained ≤ budget；每个选中片段均校验为原文连续子串、按原文顺序无重叠拼接后逐字等于 memory；random_chunks 回归通过。首轮自测曾暴露 Loong@10% 利用率 68.49%（正分块总量不足），由此引入上述零分块尾部兜底后复测全部通过。

### 运行配置与命令

```bash
# dry-run 核对（12 goals / 66 题 / reader 132 / judge 132 / compressor 0）
uv run --locked gacc-d2-official --input GACC-Bench/data/validation.jsonl \
  --strategies relevant_chunks --budgets 5,10 --repeats 1 \
  --compressor-model hy4-flash --reader-model hy4-flash --judge-model hy4-flash \
  --output runs/selection_v2_val_hy4 --dry-run

# 冒烟（--limit 1，runs/smoke_v2_val_hy4）：compression 2/2、reader 12/12、judge 12/12 全部 ok

# 全量正式运行（同命令去掉 --dry-run，全新目录 runs/selection_v2_val_hy4，repeat_000）
uv run --locked gacc-d2-official --input GACC-Bench/data/validation.jsonl \
  --strategies relevant_chunks --budgets 5,10 --repeats 1 \
  --compressor-model hy4-flash --reader-model hy4-flash --judge-model hy4-flash \
  --output runs/selection_v2_val_hy4
```

配置与 v1 完全一致（repeats=1、base_seed=2026、temperature=0.0、max_chunk_tokens=256、qps=2、workers=8、max_attempts=4；`input_sha256` 与 `official_source_sha256` 与 v1 相同，官方源码零修改）。调用与失败统计（`runs/selection_v2_val_hy4/api_calls/*.jsonl`、`repeat_000/relevant_chunks/reports/results.jsonl`）：

| 项目 | 数值 |
|---|---|
| compressor LLM 调用 | 0 |
| reader 调用 | 132（ok 132 / failed 0），平均时延 16.3 s |
| judge 调用 | 132（ok 132 / failed 0），平均时延 6.0 s |
| 题目判定覆盖 | 66 题 × 2 预算 = 132，全部 status=ok，failure=0 |
| reader+judge 墙钟跨度 | 约 6.4 分钟（14:25:54Z–14:32:18Z，2026-12-07） |
| 实际模型 | 三角色均 hy4-flash（api_calls 逐条 model 字段核验） |

### 得分表（来自 summary.json / metrics.json，含与 v1 差值）

| 预算 | micro（对/总） | v1→v2 差值 | macro | 平均预算 token | 平均保留 token | 平均利用率 | v1→v2 差值 |
|---|---|---|---|---|---|---|---|
| 5% | **4.55%**（3/66） | ±0.00 pp（3→3） | **0.00%**（0/12） | 548.50 | 548.50 | **100.00%** | +25.71 pp（74.29%→100%） |
| 10% | **10.61%**（7/66） | **+1.52 pp**（6→7） | **0.00%**（0/12） | 1097.58 | 1097.58 | **100.00%** | +20.44 pp（79.56%→100%） |

按数据集的 micro 正确率（对/总，results.jsonl 逐题 grade 汇总，与 metrics.json 分桶一致）：

| 数据集 | 题数 | 5%（v1→v2） | 10%（v1→v2） |
|---|---|---|---|
| HELMET | 15 | 0/15 → 0/15 | 0/15 → 0/15 |
| LongBench-v2 | 8 | 1/8 → 0/8（−1） | 1/8 → 1/8（题目更换） |
| Loong | 6 | 0/6 → 0/6 | 0/6 → 0/6 |
| MeetingBank | 25 | 0/25 → 0/25 | 0/25 → 0/25 |
| SWE-agent | 12 | 2/12 → 3/12（+1） | 5/12 → 6/12（+1） |

逐题得失（v1 得分点见 v1 节）：

- **5%**：新增 SWE-agent_4cde7960bf08540a_q158、SWE-agent_9184fa35386f0460_q151；丢失 LongBench-v2_94a2d3c2e6a28c9a_q010、SWE-agent_4cde7960bf08540a_q102。净 ±0。
- **10%**：新增 LongBench-v2_c0429e20126d1e29_q028、SWE-agent_9184fa35386f0460_q089/q157；丢失 LongBench-v2_94a2d3c2e6a28c9a_q010、SWE-agent_9184fa35386f0460_q117。净 +1。

逐 goal 明细（memories/*.json + results.jsonl；v2 全部 24 条件利用率 100%、verbatim=True、无截断事件）：

| goal_id | 数据集 | 题数 | 细粒度块数 | 部分填充块数 5%/10% | 对题 5%（v1→v2） | 对题 10%（v1→v2） |
|---|---|---|---|---|---|---|
| HELMET_2633407ab0db0559_g07 | HELMET | 7 | 60 | 14/13 | 0→0 | 0→0 |
| HELMET_93a6b9620b1a3603_g01 | HELMET | 8 | 55 | 15/15 | 0→0 | 0→0 |
| LongBench-v2_94a2d3c2e6a28c9a_g01 | LBv2 | 4 | 316 | 37/37 | 1→0 | 1→0 |
| LongBench-v2_c0429e20126d1e29_g04 | LBv2 | 4 | 218 | 40/51 | 0→0 | 0→1 |
| Loong_2df1bccca9b87260_g06 | Loong | 6 | 497 | 13/12 | 0→0 | 0→0 |
| MeetingBank_3390f19717e2c1c5_g03 | MB | 5 | 37 | 2/2 | 0→0 | 0→0 |
| MeetingBank_3390f19717e2c1c5_g04 | MB | 5 | 37 | 4/1 | 0→0 | 0→0 |
| MeetingBank_5ed3f9d5f25bb338_g05 | MB | 4 | 82 | 3/5 | 0→0 | 0→0 |
| MeetingBank_e1f671009464c2d9_g06 | MB | 5 | 33 | 3/1 | 0→0 | 0→0 |
| MeetingBank_f2084e2682e0869a_g04 | MB | 6 | 29 | 3/3 | 0→0 | 0→0 |
| SWE-agent_4cde7960bf08540a_g02 | SWE | 5 | 131 | 2/5 | 2→2 | 3→3 |
| SWE-agent_9184fa35386f0460_g01 | SWE | 7 | 139 | 1/2 | 0→1 | 2→3 |

### 结果解读与残余问题

**工程目标全部达成，但得分收益有限——瓶颈已从“装入”转移到“排序”。**

1. **装入修复彻底生效**：24/24 条件利用率 100%（v1 最低 19.7%）；`MeetingBank_e1f67_g06`@10% 从 46/233 变为 233/233，“预算翻倍保留量不变”现象消失；`MeetingBank_869a_g04`@5% 不再触发前缀截断（verbatim 全部 True）。但 MeetingBank 25 题仍两预算全零：**把预算装满并未装进正确证据**，会议记录的口语化表述与 goal 书面语词项重叠低，词法排序仍选不中关键发言。
2. **细粒度排序有得有失**：SWE-agent 两预算各 +1（代码/日志上下文与英文 goal 词项重叠好，细粒度提高了证据密度）；但 v1 唯一稳定得分点 LongBench-v2_94a2d3c2e6a28c9a_q010（Nemotron 技术报告）两预算均丢失——细粒度 BM25 把预算集中到 goal 词项高密度句，反而挤掉了 v1 中 256-token 大块“顺带”包含的证据段落。词法信号与“题目所需证据”非同一目标，粒度变细放大了这一错位。
3. **跨语言语义盲仍在（预期内）**：Loong 英文 goal × 中文季报，停用词过滤后 goal 词项仍几乎全英文，正分块仅靠 "2024" 等数字匹配；零分兜底把利用率从 v1 的 98.5%/94.4% 拉到 100%，但 6 题仍全错。HELMET（事实核查）与 LongBench-v2_c0429（政府工作报告细粒度 lookup）同理：词法重叠 ≠ 证据相关。
4. **评测方差观察**：冒烟与全量的 Loong@10% memory 完全相同（memory_sha256 一致），但冒烟对 q048、全量判错——temperature=0 下 reader/judge API 仍存在运行间非确定性，±1 题（≈1.5 pp micro）的差异不宜过度解读；v2 的 10% +1.52 pp 在此方差量级边缘，结论应以“装入修复确定有效、得分收益不确定”为准。
5. **macro 仍为 0**：没有任何 goal 全部题答对，MeetingBank/HELMET/Loong 占 69.7% 题量仍全零。

**v3 方向**：词法排序的天花板已现（装满预算 ≠ 选中证据），下一步引入 LLM 选块（用 hy4-flash 对候选块做 goal 相关性判断/排序，允许压缩阶段 LLM 调用），重点解决跨语言语义匹配与“证据相关性 ≠ 词项重叠”问题；输出仍逐字保留原文，预算装入复用 v2 的部分填充机制。输出目录预留 `runs/selection_v3_val_hy4`。

## v3：LLM 编号精排选块（BM25 粗筛 + hy4-flash 相关性排序，原文逐字不改写）

### 改动动机（引用 v2 残余问题）

v2 已把装入修到 24/24 条件利用率 100%、verbatim 全 True，但得分仅 4.55%/10.61%——**瓶颈已从“装入”转移到“词法排序的语义盲”**：

1. **跨语言失效**（v2 解读 3）：Loong 英文 goal × 中文季报，正分块几乎全靠 "2024" 等数字共现，6 题两预算全错；预算花在了错误证据上。
2. **证据相关 ≠ 词项重叠**（v2 解读 1/3）：MeetingBank 25 题全零（会议口语 vs goal 书面语）、HELMET 15 题全零（事实核查所需证据与 goal 词面几乎无重叠）；LongBench-v2_c0429（政府工作报告细粒度 lookup）利用率 100% 仍几乎全错。
3. **macro 持续为 0**：占题量 69.7% 的 MeetingBank+HELMET+Loong 三个数据集两预算全零。

v3 用 LLM（hy4-flash）判断“片段是否包含回答 goal 相关问题所需证据”来排序候选，**LLM 只输出片段编号排序、绝不生成正文**，装入器复用 v2 的部分填充机制，输出仍逐字来自原文。

### 方法描述（改动文件：`prompts.py`、`strategies.py`、`official.py`、`official_cli.py`）

**1. 候选生成（与 v2 完全相同）**：`chunk_context_fine` 句级切分 + 合并至约 64–128 token，编号 = `chunk_id`，按原文顺序递增；本验证集 12 上下文候选数 29–497。BM25 打分（$k_1=1.2,\ b=0.5$，停用词过滤）沿用 `_relevance_scores_v2`。

**2. 粗筛（shortlist，控制精排输入规模）**：验证集最长 context 约 4.1 万 token（497 块），全部送入会超窗口/稀释注意力，故选 **BM25 粗筛 top-K + LLM 单次精排**（而非分批打分/锦标赛，后者调用数不可控）：

- 正分候选按 BM25 降序优先入选；零分候选按**确定性二分遍历序（bisect spread）**补充——依次取剩余区间中点，使零分块按位置均匀铺开。这专为跨语言场景设计：英文 goal × 中文正文时 BM25 几乎全零，若按块序 tie-break 只会送入文档开头，均匀铺开才能让 LLM 看到全文各处的证据。
- 双重限额：精排 prompt 总 token（含模板与 goal，cl100k 计数）$\le 24000$，片段数 $\le 260$；逐块累加实际计数，超限则跳过该块继续尝试更小块，拼接后复核精确计数。本次运行仅 2 个 goal 触发截断（Loong 497→260 块 / 22932 token；LongBench-v2_94a2 316→260 块 / 19534 token），其余 10 个 goal 全量候选送入（2461–18145 token）。

**3. LLM 精排（每 goal 1 次调用，temperature=0）**：新增 `SELECTION_SYSTEM_PROMPT` / `selection_prompt`（`prompts.py`，版本 `d2-selection-v3`），要点：

- 系统 prompt：你是相关性排序器；goal 可能英文而片段可能中文，**按语义判断、绝不按词面重叠**；只返回 `{"ranking": [片段编号,...]}`，每个编号恰好出现一次、相关性从高到低；禁止输出片段正文/摘要/解释。
- 用户 prompt：排序准则——含直接证据（goal 所问的实体/事件/数字/定义/关系）的片段最前，仅主题相关次之，无关最后；显式要求跨语言匹配（例：英文 goal 问公司财报 ↔ 中文片段含该公司数字）；片段以 `[编号]\n原文` 渲染，逐字不改。
- **调用共享**：排序与预算无关，同 goal 的 5%/10% 两预算通过线程安全缓存（per-key 锁）共享同一排序，每 goal 仅 1 次 compressor 调用；全量 12 goal 共 12 次，满足“每 goal×预算个位数、全量 24–100 次”的成本约束（实际低于下限）。

**4. 编号解析与稳健回退**（`_parse_ranking`）：剥离 ``` 围栏/前后噪声后 JSON 解析（兼容裸列表与数字字符串）；只接受合法编号，非法/越界/重复编号丢弃并计数，缺失编号按送入顺序补齐（`repaired=True`）。以下情况回退 **v2 BM25 排序**并在元数据记录 `fallback_reason`：JSON 无法解析/无合法编号（`ranking_parse_failed`）、重试后仍调用失败/超时（`llm_call_failed`）、未配置客户端（`no_llm_client`）。任何情况下记忆正文都只由装入器从原文拼接，token ≤ 预算由装入器 + runner 终检双重保证。

**5. 装入与输出（复用 v2）**：装入候选序 = LLM 排序（含补齐）→ 未入选 shortlist 的块按 BM25 序尾部兜底；`_fit_selection_fine` 三级部分填充（整块→句边界→词边界）不变，按原文顺序无分隔符拼接。

**6. 元数据**（memories/*.json）：`selection.selection_mode`（llm/bm25_fallback）、`fallback_reason`、`selection.shortlist`（token_limit/max_fragments/count/prompt_tokens/chunk_ids/zero_score_order）、`selection.llm`（cache hit/miss、new_call_count、ranking 解析统计 returned/valid/invalid/duplicated/missing/repaired）、`llm_calls`（含 prompt_sha256/usage/输出原文，cache hit 时标 `llm_calls_shared`）；规则名 `llm_rerank_bm25_shortlist_partial_fit_v3`，v2 字段（verbatim/truncations/scores/selected_chunks 等）全部兼容。

**7. 工程接线**：`official_cli.py` 的 compressor 创建分支扩为“含摘要策略 **或 relevant_chunks**”；dry-run 新增 `selection_llm_calls_estimate` / `compressor_calls_estimate`（每 goal×repeat 1 次）使计划反映真实调用数；`official.py` 的 `OfficialClient.complete` 增加与 `chat` 同格式的调用审计（成功/失败均写 `api_calls/compressor.jsonl`，reader/judge 审计路径不变不双写）；注册名 `relevant_chunks` 与 CLI 口径不变，random_chunks/free_summary/structured_summary 未触碰，官方源码零修改（sha256 与 v1/v2 一致）。因 run_fingerprint 不含自研代码哈希，v3 使用全新目录 `runs/selection_v3_val_hy4`，不复用旧产物。

### 快速自测（临时脚本，不调真实 LLM，测完已删除）

用 fake 客户端覆盖：编号解析（纯 JSON/围栏/噪声前缀/非法编号/重复/缺失补齐/裸列表，5 类非法输出全部拒绝）；全 12 goal × 两预算端到端（真实验证集上下文）：逆序排序下 LLM 序生效、verbatim 24/24、逐字子串校验、retained ≤ budget、利用率最差 99.08%（词边界粒度剩余 ≤1 token，与 v2 同语义）；垃圾输出/抛异常 → 回退且输出与无客户端（纯 v2）逐字一致；同 goal 两预算并发只 1 次调用；random_chunks 回归通过；`OfficialClient.complete` 审计 ok/failed 各 1 条。全部通过。

### 运行配置与命令

```bash
# dry-run 核对（12 goals / 66 题 / reader 132 / judge 132 / compressor 预估 12）
uv run --locked gacc-d2-official --input GACC-Bench/data/validation.jsonl \
  --strategies relevant_chunks --budgets 5,10 --repeats 1 \
  --compressor-model hy4-flash --reader-model hy4-flash --judge-model hy4-flash \
  --output runs/selection_v3_val_hy4 --dry-run

# 冒烟（--limit 1，runs/smoke_v3_val_hy4）：compression 2/2、reader 12/12、judge 12/12 全 ok；
# compressor.jsonl 1 条 status=ok、model=hy4-flash

# 全量正式运行（同命令去掉 --dry-run，全新目录 runs/selection_v3_val_hy4，repeat_000）
uv run --locked gacc-d2-official --input GACC-Bench/data/validation.jsonl \
  --strategies relevant_chunks --budgets 5,10 --repeats 1 \
  --compressor-model hy4-flash --reader-model hy4-flash --judge-model hy4-flash \
  --output runs/selection_v3_val_hy4
```

配置与 v1/v2 完全一致（repeats=1、base_seed=2026、temperature=0.0、max_chunk_tokens=256、qps=2、workers=8、max_attempts=4；`input_sha256` 与 `official_source_sha256` 与 v1/v2 相同）。调用与失败统计（`runs/selection_v3_val_hy4/api_calls/*.jsonl`、`repeat_000/relevant_chunks/reports/results.jsonl`）：

| 项目 | 数值 |
|---|---|
| compressor LLM 调用 | **12**（ok 12 / failed 0），平均时延 76.8 s，最长 190.4 s |
| compressor 输入 token（API 口径） | 合计 110,299，均值 9,192，最大 19,527 |
| compressor 输出 token（API 口径，含推理 token） | 合计 182,333，均值 15,194，最大 44,214 |
| selection_mode | **llm 24/24，bm25_fallback 0** |
| 排序补齐（repaired） | 仅 HELMET_93a6b9620b1a3603_g01（返回 52/55 编号，缺 3 个按送入序补齐；两预算共享同一次调用） |
| reader 调用 | 132（ok 132 / failed 0），平均时延 17.3 s |
| judge 调用 | 132（ok 132 / failed 0），平均时延 5.7 s |
| 题目判定覆盖 | 66 题 × 2 预算 = 132，全部 status=ok，failure=0 |
| 墙钟跨度 | 压缩完成 14:55:11Z–15:01:05Z，reader 15:01:13Z–15:06:33Z，judge 15:06:39Z–15:08:16Z（2026-12-07，全程约 15 分钟） |
| 实际模型 | 三角色均 hy4-flash（api_calls 逐条 model 字段核验） |

注：compressor 输出 token 远大于编号列表本身（数百个整数），系 hy4-flash 推理 token 计入 completion 所致；未配单价，`cost_usd` 均为 null，成本以调用数/token 数口径记录。

### 得分表（来自 summary.json / metrics.json，含与 v1/v2 差值）

| 预算 | micro（对/总） | v2→v3 差值 | v1→v3 差值 | macro | 平均预算 token | 平均保留 token | 平均利用率 |
|---|---|---|---|---|---|---|---|
| 5% | **12.12%**（8/66） | **+7.58 pp**（3→8） | **+7.58 pp**（3→8） | **0.00%**（0/12） | 548.50 | 548.25 | **99.83%** |
| 10% | **16.67%**（11/66） | **+6.06 pp**（7→11） | **+7.58 pp**（6→11） | **0.00%**（0/12） | 1097.58 | 1097.42 | **99.96%** |

利用率相对 v2 的 100% 微降（最差 99.08%，108/109）系词边界填充在个别剩余预算 <1 词时的粒度损失，非回退/截断：24/24 verbatim=True、truncations 全空。

按数据集的 micro 正确率（对/总，results.jsonl 逐题 grade 汇总，与 metrics.json 分桶一致）：

| 数据集 | 题数 | 5%（v2→v3） | 10%（v2→v3） |
|---|---|---|---|
| HELMET | 15 | 0/15 → 0/15 | 0/15 → 0/15 |
| LongBench-v2 | 8 | 0/8 → **4/8**（+4） | 1/8 → **4/8**（+3） |
| Loong | 6 | 0/6 → **1/6**（破零） | 0/6 → **3/6**（破零） |
| MeetingBank | 25 | 0/25 → 0/25 | 0/25 → **1/25**（破零） |
| SWE-agent | 12 | 3/12 → 3/12（题目更换） | 6/12 → 3/12（−3） |

逐题得失（对比 v2 全量）：

- **5%**：新增 LBv2_94a2_q017、LBv2_c0429_q017/q025/q028、Loong_q048、SWE_9184_q117；丢失 SWE_4cde_q017。净 +5。
- **10%**：新增 LBv2_94a2_q017、LBv2_c0429_q017/q025、Loong_q048/q087/q178、MeetingBank_5ed3_q176、SWE_9184_q117；丢失 SWE_4cde_q102、SWE_9184_q089/q151/q157。净 +4。

逐 goal 明细（memories/*.json + results.jsonl；利用率/部分填充块数/对题数）：

| goal_id | 数据集 | 利用率 5%/10% | 部分填充 5%/10% | 对题 5%（v2→v3） | 对题 10%（v2→v3） |
|---|---|---|---|---|---|
| HELMET_2633407ab0db0559_g07 | HELMET | 100/100 | 12/13 | 0→0 | 0→0 |
| HELMET_93a6b9620b1a3603_g01 | HELMET | 100/100 | 14/14 | 0→0 | 0→0 |
| LongBench-v2_94a2d3c2e6a28c9a_g01 | LBv2 | 100/100 | 27/33 | 0→1 | 0→1 |
| LongBench-v2_c0429e20126d1e29_g04 | LBv2 | 100/100 | 32/46 | 0→**3** | 1→**3** |
| Loong_2df1bccca9b87260_g06 | Loong | 100/100 | 8/9 | 0→**1** | 0→**3** |
| MeetingBank_3390f19717e2c1c5_g03 | MB | 99.2/100 | 2/2 | 0→0 | 0→0 |
| MeetingBank_3390f19717e2c1c5_g04 | MB | 100/99.6 | 3/2 | 0→0 | 0→0 |
| MeetingBank_5ed3f9d5f25bb338_g05 | MB | 99.7/100 | 1/1 | 0→0 | 0→**1** |
| MeetingBank_e1f671009464c2d9_g06 | MB | 100/100 | 4/4 | 0→0 | 0→0 |
| MeetingBank_f2084e2682e0869a_g04 | MB | 99.1/100 | 1/4 | 0→0 | 0→0 |
| SWE-agent_4cde7960bf08540a_g02 | SWE | 100/100 | 2/3 | 2→1 | 3→2 |
| SWE-agent_9184fa35386f0460_g01 | SWE | 100/99.9 | 2/3 | 1→2 | 3→1 |

### 结果解读（v3 视角）

1. **跨语言语义盲被直接验证修复**：Loong 精排 top-5 中 4 块 BM25 得分为 **0**（营业收入/扣非净利润/总资产/归母权益表格行，memories 的 candidate_order × scores 可逐块核验），LLM 把英文 goal 映射到了中文利润表证据；v1/v2 六题全零 → v3 1/6（5%）、3/6（10%）。二分铺开粗筛是前提：若零分块按块序入选，这些表格行根本进不了精排窗口。
2. **“证据相关 ≠ 词项重叠”同步缓解**：LBv2_c0429（政府工作报告细粒度 lookup）从 0/1 → 3/3，LBv2_94a2 两预算各 +1；MeetingBank 在 10% 破零（q176）。方向性结论：语义排序把预算花在了正确证据上，收益远超 v2 的装入修复（+7.58/+6.06 pp vs v2 的 ±0/+1.52 pp，且幅度超出 v2 节记录的 ±1 题运行间方差量级）。
3. **代价：SWE-agent 回吐**：10% 从 6/12 降到 3/12。代码/日志上下文是词法信号最强的场景，v2 的 BM25 序已接近最优；LLM 语义排序反而把部分“字面命中但语义被判为次要”的日志证据排后（丢失 q089/q151/q157 等）。提示后续可考虑按上下文类型/词法置信度混合两种排序，而非全局替换。
4. **HELMET 仍全零、MeetingBank 仅破 1 题、macro 仍 0**：事实核查类（HELMET）所需证据分散在大量弱相关片段中，5%/10% 预算（≈200–470 token）装不下足够证据链；会议记录口语化长上下文中关键发言稀疏，flash 级精排器对“哪句发言含答案证据”的判断仍不够准。瓶颈从“排序语义盲”进一步转移到**小预算下的证据覆盖与 flash 模型能力**。
5. **方差观察**：冒烟（limit=1，仅 Loong）@5% 对 2/6，全量同 goal 对 1/6（q048 均对，另 1 题漂动），与 v2 节记录的 reader/judge 运行间非确定性一致；但全量 vs v2 的 +5/+4 题净增益远大于该量级，方向结论稳健。
6. **工程约束全部保持**：24/24 verbatim、无截断事件、retained ≤ budget；回退机制经自测验证但全量未触发（fallback=0）；调用成本 12 次，低于任务约束下限。

### 三版对比小结（完整汇总表留待后续任务 7）

| 版本 | 机制 | compressor 调用 | 5% micro | 10% micro | 平均利用率 5%/10% | macro |
|---|---|---|---|---|---|---|
| v1 | 词法重叠 + 整块贪心 | 0 | 4.55%（3/66） | 9.09%（6/66） | 74.29%/79.56% | 0/12 |
| v2 | 细粒度 + BM25 + 部分填充 | 0 | 4.55%（3/66） | 10.61%（7/66） | 100%/100% | 0/12 |
| v3 | BM25 粗筛 + LLM 编号精排 + 同装入器 | 12 | **12.12%**（8/66） | **16.67%**（11/66） | 99.83%/99.96% | 0/12 |

v3 视角的结论：在装入问题已被 v2 解决的前提下，**排序信号从词法升级为语义是得分的主要杠杆**（两预算 micro 均创三版新高，Loong/MeetingBank 破零）；代价是每 goal 1 次 flash 调用与词法强项场景（SWE）的局部回吐；HELMET/MeetingBank 的剩余零分提示下一步瓶颈在小预算证据覆盖与精排器能力，而非装入或跨语言匹配。

---

## 三版汇总与结论

本节全部数字已逐一对三个正式产物目录（`runs/selection_v1_val_hy4`、`runs/selection_v2_val_hy4`、`runs/selection_v3_val_hy4` 的 `reports/summary.json`、`repeat_000/relevant_chunks/reports/metrics.json`、`memories/*.json`、`api_calls/*.jsonl`）重新核验，与 v1/v2/v3 各节一致，无出入。三 run 的 `input_sha256`、`official_source_sha256`、`run_fingerprint` 完全相同（同一输入、同一官方源码、同一配置指纹），差异仅在自研策略代码版本，构成严格受控的相对比较。

### 总对比表（版本 × 预算）

| 版本 | 机制 | 预算 | micro（对/66） | macro（全对 goal/12） | 平均预算利用率 | compressor 调用 | verbatim 比例 |
|---|---|---|---|---|---|---|---|
| v1 | 词法 IDF + 256-token 整块贪心 | 5% | 4.55%（3/66） | 0.00%（0/12） | 74.29% | 0 | 23/24（95.83%，1 例前缀截断） |
| v1 | 同上 | 10% | 9.09%（6/66） | 0.00%（0/12） | 79.56% | 0 | 同上（截断发生在 5%） |
| v2 | 句级细粒度 + BM25 + 停用词 + 部分填充 | 5% | 4.55%（3/66） | 0.00%（0/12） | 100.00% | 0 | 24/24（100%） |
| v2 | 同上 | 10% | 10.61%（7/66） | 0.00%（0/12） | 100.00% | 0 | 24/24（100%） |
| v3 | BM25 粗筛 + LLM 编号精排 + 复用 v2 装入器 | 5% | **12.12%**（8/66） | 0.00%（0/12） | 99.83% | 12（ok 12 / failed 0，fallback 0） | 24/24（100%） |
| v3 | 同上 | 10% | **16.67%**（11/66） | 0.00%（0/12） | 99.96% | 同上（两预算共享同 goal 排序） | 24/24（100%） |

口径说明：利用率为 12 个 goal 的 $\text{retained\_tokens}/\text{budget\_tokens}$ 平均值（`metrics.json.compression_usage.average_usage_ratio`）；verbatim 比例为 24 个 memory（12 goal × 2 预算）中 `verbatim=True` 的占比；v1 唯一非逐字条目为 `MeetingBank_f2084e2682e0869a_g04`@5% 的 `no_complete_chunk_fits` 前缀截断；v3 利用率相对 100% 的微降系词边界填充在剩余预算 <1 词时的粒度损失（最差单条 99.08%），非截断。三版所有 run 的 reader/judge 均 132/132 ok、66 题 × 2 预算全覆盖、failure=0。

### 分数据集对比表（对题数，5 数据集 × 3 版 × 2 预算）

| 数据集 | 题数 | v1@5% | v2@5% | v3@5% | v1@10% | v2@10% | v3@10% |
|---|---|---|---|---|---|---|---|
| HELMET | 15 | 0/15 | 0/15 | 0/15 | 0/15 | 0/15 | 0/15 |
| LongBench-v2 | 8 | 1/8 | 0/8 | **4/8** | 1/8 | 1/8 | **4/8** |
| Loong | 6 | 0/6 | 0/6 | **1/6** | 0/6 | 0/6 | **3/6** |
| MeetingBank | 25 | 0/25 | 0/25 | 0/25 | 0/25 | 0/25 | **1/25** |
| SWE-agent | 12 | 2/12 | 3/12 | 3/12 | 5/12 | **6/12** | 3/12 |
| **合计** | **66** | **3/66** | **3/66** | **8/66** | **6/66** | **7/66** | **11/66** |

（与 `metrics.json.conditions.*.benchmarks` 分桶逐项一致；LBv2 即 LongBench-v2。）

### 迭代逻辑链分析

**v1 → v2：装入修复有效，但证明瓶颈不在装入。** 部分填充 + 细粒度把平均利用率从 74.29%/79.56% 拉满至 100%/100%（+25.71/+20.44 pp），消除了全部截断退化与“预算翻倍保留量不变”现象；但 micro 仅 ±0.00/+1.52 pp（3→3、6→7），且 +1.52 pp 恰为 1 题，处于运行间方差量级边缘（见下）。结论：把预算装满不等于装进正确证据——词法排序与“题目所需证据”目标错位，装入不再是瓶颈。

**v2 → v3：排序信号从词法升级为语义，是得分的主要杠杆。** micro +7.58/+6.06 pp（3→8、7→11），净增 5/4 题，远超 ±1 题方差量级。两个关键证据：

1. **跨语言破零证明语义选择价值**：Loong（英文 goal × 中文季报）从三版前两版 6 题全零到 1/6、3/6；精排 top-5 中 4 块 BM25 得分为 0（中文利润表表格行），词法通道根本不可能选中它们，只有语义排序 + 零分块二分铺开粗筛才能覆盖。
2. **SWE 回吐暴露 LLM 排序的噪声面**：SWE-agent@10% 从 v2 的 6/12 回吐到 3/12。代码/日志是词法信号最强、BM25 序已接近最优的场景，flash 级 LLM 把部分“字面命中但语义被判次要”的日志证据排后。这提示语义排序不应全局替换词法排序，而应按上下文类型或词法置信度做**混合策略**。

综合三版：装入（v2 解决）→ 语义排序（v3 解决跨语言与证据错位）→ 剩余瓶颈为**小预算下的证据覆盖与精排器能力**（HELMET 全零、MeetingBank 仅破 1 题、macro 持续为 0）。

### 局限与口径说明

1. **样本量小**：66 题下 1 题 $= 1/66 \approx 1.52$ pp micro，任何 ±1 题级别的差异都不构成方向性证据；本日志的方向性结论均建立在 ≥4 题净增益或数据集破零之上。
2. **repeats=1 且 temperature=0 仍有 API 运行间方差**：v2 冒烟与全量的 Loong@10% memory 完全相同（memory_sha256 一致）但 q048 判定不同；v3 冒烟与全量的 Loong@5% 也有 1 题漂动。reader/judge 的服务端非确定性未被 temperature=0 消除，单次重复的得分应视为点估计而非期望。
3. **macro 全 0 的含义**：$\text{macro} = \frac{\text{全部题目均答对的 goal 数}}{12} = 0$ 说明三版没有任何一个 goal 的全部问题被答对——即便 v3 最好的 goal（Loong@10% 3/6、LBv2 3/4）也未全对；当前策略离“稳定服务单个 goal 的全部问题”仍有距离。
4. **模型口径偏离**：三角色统一 hy4-flash，系原指定 deepseek-v4.1-flash 运行期间被控制台禁用（403）后经用户批准的替代；flash 级本身更偏离官方论文固定的 DeepSeek-V4-Pro。**本日志所有绝对分数不可与官方表格比较**，仅用于本仓库内 v1/v2/v3 的相对比较；换模型需按“每版独立目录”原则全新运行。
5. **HELMET 全零是未解问题**：15 题（占 22.7%）三版两预算全零。事实核查类所需证据分散在大量弱相关片段，5%/10% 预算（约 200–470 token）装不下完整证据链；语义排序也未改善，说明该数据集的瓶颈可能超出“单轮片段选择”范式本身（见后续方向）。
6. **成本口径**：v3 compressor 12 次调用（每 goal 1 次、两预算共享），输入合计 110,299 token、输出合计 182,333 token（含 hy4-flash 推理 token）；未配单价，`cost_usd=null`，成本仅以调用数/token 数记录。

### 后续方向建议

1. **混合 BM25 + LLM 排序**：按词法置信度（如 BM25 top 块分数间隔、goal-上下文词项覆盖率）路由——词法强项场景（代码/日志）保留 BM25 序，弱重叠/跨语言场景走 LLM 精排，可望同时保住 SWE 的 6/12 与 Loong 的破零。
2. **goal 分解为子查询**：把复合 goal 拆成实体/事件级子查询分别检索再合并装入，缓解 HELMET 类“证据分散、单排序覆盖不足”的问题。
3. **多轮迭代选择**：先选一轮 → 用轻量判断识别已覆盖/未覆盖的子问题 → 对缺口做第二轮定向选择，把预算从“一次性排序截断”改为“按证据缺口分配”。
4. **更强的精排器**：在成本允许时对 HELMET/MeetingBank 类上下文改用 Pro 级模型精排，检验 flash 能力上限假设；同时按官方口径补 deepseek-v4.1-flash / Pro 的对照 run（全新目录）。
5. **方差控制**：正式对比结论前将 repeats 提至 ≥3 或固定 reader/judge 输出缓存，把 ±1 题运行间噪声与策略效应分离。

## 代码评审与修复记录

2026-12-07 对 `src/gacc_memory/` 做代码评审：无 Critical，1 Major + 3 Minor，另有 Info 级死代码标注。修复硬约束：不改变 repeats=1、chunk-size=256 下 relevant_chunks/random_chunks 的任何输出字节（三版实验产物保持有效）。

**已修复（4 项）**

1. **Major — 选块缓存跨 repeat 共享 vs CLI 预估矛盾**：`MemoryStrategies` 全 run 单实例，精排缓存键 $(context\_id, goal\_id)$ 为 run 级共享，但 `official_cli.py` 预估 `selection_calls` 乘了 `repeats`。按方案 (b) 修复：预估公式去掉 `*args.repeats`，note 与 `strategies.py` 相关注释/docstring 写明“精排结果跨 repeat 共享（run 级缓存），多 repeat 只测 reader/judge 方差”。仅影响 dry-run 预估文案，不影响产物。
2. **Minor — `_parse_ranking` 字符串编号判定**：`isdigit()` 改为 `strip().isdecimal()`（与 `int()` 可解析域一致），避免 "²"/"①" 等字符使整份合法排序被当作解析失败回退。
3. **Minor — `chunk_context_fine` 硬切防御**：二分前验证单字符 token 数 ≤ `max_chunk_tokens`，不满足抛带明确信息的 `ValueError`（配置错误；默认 fine_max=128 下不触发）；`largest_fit` 二分处加注释“单调性近似，结果经 trial_fits 实测校验”。
4. **Info — v1 `_relevance_scores` 已无调用点**：标注“frozen v1 实现，保留用于复现 v1 基线（runs/selection_v1_val_hy4）”，不删除。

**Minor#4（装入主循环预算满早停）经回归证伪，不予实施**

评审建议“预算已满即早停”的前提不成立：token 计数对拼接不可加，在已有片段之间插入零净增边界块（如单个换行符）可使总 token 不变，预算满后仍有候选可合法装入。反例：`Loong_2df1bccca9b87260_g06@5%`（预算 2043），正式 v3 产物在装满后仍插入 chunk 146/268（均为单个 `\n`，单独计 1 token），去掉这两块 join 计数仍为 2043；实施早停后该条 memory_sha256 由 `22f4ce49…` 变为 `685e8afd…`，违反硬约束。已回滚早停、保留原循环，并在 `_fit_selection_fine` 加注释说明不可早停的原因与实例，防止未来误改。

**回归证据（纯内存/假客户端，无真实 LLM 调用）**

- v3 回放：对 validation 全部 12 条 × 两预算，假客户端按 prompt_sha256 注入 v3 正式产物记录的精排输出，24/24 memory_sha256 与 `runs/selection_v3_val_hy4` 逐一相同（memory 正文逐字节相同，candidate_order 相同；假客户端恰 12 次调用，验证 run 级缓存）。
- BM25 回退：假客户端抛异常，24/24 memory_sha256 与 `runs/selection_v2_val_hy4` 逐一相同。
- random_chunks 一条样本两次独立构建 memory/sha256 相同（确定性不变）。
- 新行为：`_parse_ranking(["²","①","3"])` 只丢非法项保留 3；`--repeats 3 --strategies relevant_chunks` dry-run 的 compressor 预估 = 12（不乘 3）；装入循环与修复前参考实现 56 组对比逐一一致；极小配置防御按预期抛 ValueError；compileall 通过。

**声明**：本次修复不改变本报告 v1/v2/v3 任何实验结果；既有章节、runs/ 产物与 GACC-Bench/ 官方源码均未改动。