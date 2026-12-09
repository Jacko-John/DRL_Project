"""Versioned summary prompts. The original templates live in prompts.py.

相对 DRL 冻结版（sha 559b9833）的本地扩展：structured v2。
- free_summary 的 v1/v2 模板与 effective_version 语义逐字节不变；
- structured_summary 不再在 v2 下回落 v1，而是路由到 d2-structured-summary-v2
  （格式段取自 draft.md 提示词本体，外层模板与 v1 完全一致）。
"""

from . import prompts


V2 = "d2-free-summary-v2"
VERSIONS = {"v1": prompts.PROMPT_VERSION, "v2": V2}
STRUCTURED_V2 = "d2-structured-summary-v2"
STRUCTURED_VERSIONS = {"v1": prompts.PROMPT_VERSION, "v2": STRUCTURED_V2}

_PRIORITIES = """Read the whole source before selecting evidence for the high-level goal.
Start the memory with the most consequential, directly supported information,
even when it appears near the end of the source. Make the opening useful on
its own. Cover the goal's distinct entities, stages or viewpoints before
expanding any one of them. For comparisons, put corresponding facts side by
side and retain their labels, exact values, units, periods and comparison bases.
For processes or rules, retain the decisive steps, conditions and exceptions.
Keep qualifications that change an interpretation. Distinguish a stated absence
from a detail the source does not establish. Use any remaining space for
supporting details in decreasing order of relevance. Omit repeated background
and boilerplate. Use compact free-form prose and finish the last thought."""


def _v2_prompt(goal, context, budget, draft=None):
    target = max(1, budget * 85 // 100)
    if draft is None:
        task = "Write the memory for the goal."
    else:
        task = ("The previous draft exceeded its limit. Build a much shorter memory "
                "from the highest-priority evidence across the whole source. "
                "Drop lower-priority material before shortening essential facts.")
    prompt = f"""{task}

{_PRIORITIES}

The hard limit is at most {budget} cl100k_base tokens. Aim for about {target}
tokens to allow for counting error. Return only the memory.

<high_level_goal>
{goal}
</high_level_goal>

<source_context>
{context}
</source_context>
"""
    if draft is not None:
        prompt += f"""
<previous_over_limit_draft>
{draft}
</previous_over_limit_draft>
"""
    return prompt


def effective_version(strategy, version):
    if strategy == "free_summary":
        return version
    if strategy == "structured_summary":
        return STRUCTURED_V2 if version == V2 else prompts.PROMPT_VERSION
    return prompts.PROMPT_VERSION


# structured v2 格式段：draft.md 中 "structured_summary" 三引号内的提示词本体，
# 逐字使用（不含 Python 字典包装）；替换 v1 的四标题格式段，其余模板不变。
_STRUCTURED_V2_FORMAT = """Return four plain-text sections in this order:
Rules:
[R1] <subject>: <one core procedure, its trigger and ordered steps>
Applicability conditions:
[R1] <named action/subject>: <scope or prerequisite>
Exceptions:
[R1] <exceptional case> -> <changed result>
Facts and relationships:
[F1] <labelled fact or comparison record>
[F2] <next record, if space permits>

The first three sections have at most ONE compact entry each.
Define only R1, never R2; use named fields for related steps and qualifiers.
Facts may have F1,F2,... . Conditions/exceptions cite existing IDs and
name precisely what they qualify. Leave unsupported sections blank,
without None/N/A. Goals, statistics and reported totals are not rules;
do not invent a rule/formula to fill a section. Keep literal -> in exceptions.

Facts use compact key=value fields. Keep exact values, units, periods,
source labels, defaults and versions attached to their subject.
For comparisons, use METRIC rows across ALL entities:
metric(unit; original_column1|original_column2):
entityA=value1|value2; entityB=value1|value2; ...
Complete the metric for every entity before adding another metric.
Retain both current/prior or start/end raw values, including zeros/dashes.
Do not substitute growth rates; drop whole metrics, never one side.
For financial reports, cover balance-sheet, income and cash-flow tables
before narrative detail.

Fit ALL four headings and complete entries inside the hard limit.
Reserve the first three sections' space; shorten Facts first.
Larger limits allow additional complete facts and comparison rows.
Rebuild this layout on rewrite. Preserve negation and exception direction.
Use source language; no inference, repetition, bullets, Markdown or extra text."""


def initial_prompt(strategy, goal, context, budget, version):
    effective = effective_version(strategy, version)
    if effective == V2:
        return _v2_prompt(goal, context, budget)
    if effective == STRUCTURED_V2:
        return prompts.render_initial_prompt(_STRUCTURED_V2_FORMAT, goal, context, budget)
    return prompts.initial_prompt(strategy, goal, context, budget)


def rewrite_prompt(strategy, goal, context, draft, budget, version):
    effective = effective_version(strategy, version)
    if effective == V2:
        return _v2_prompt(goal, context, budget, draft)
    if effective == STRUCTURED_V2:
        return prompts.render_rewrite_prompt(_STRUCTURED_V2_FORMAT, goal, context, draft, budget)
    return prompts.rewrite_prompt(strategy, goal, context, draft, budget)


def template_digests(strategy, version):
    initial = initial_prompt(strategy, "{goal}", "{context}", 1, version)
    rewrite = rewrite_prompt(strategy, "{goal}", "{context}", "{draft}", 1, version)
    return {"initial": prompts.prompt_digest(prompts.SYSTEM_PROMPT, initial),
            "rewrite": prompts.prompt_digest(prompts.SYSTEM_PROMPT, rewrite)}
