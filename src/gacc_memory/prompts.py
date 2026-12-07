"""两类摘要共享信息保留要求，仅输出组织方式不同。"""

import hashlib

PROMPT_VERSION = "d2-summary-v1"

SYSTEM_PROMPT = """You are a careful memory compressor for a downstream task.
Use only the supplied source context and high-level goal. Never invent facts,
rules, conditions, exceptions, or details. Do not ask for downstream questions.
Return only the memory, without commentary about these instructions."""

_SHARED_REQUIREMENTS = """Preserve information needed for the high-level goal, including important
facts and relationships, general rules, applicability conditions, exceptions,
and rare but consequential details. Preserve key conditions and low-frequency
information whenever supported by the source. Do not generalize beyond the
source and do not add unsupported content."""

_FORMATS = {
    "free_summary": """Write a coherent free-form natural-language memory.
Integrate related information where useful; no fixed schema is required.""",
    "structured_summary": """Organize the memory under exactly these four headings:
Facts and relationships:
Rules:
Applicability conditions:
Exceptions:
Keep the headings even when a section is empty, but leave that section empty.
Do not create facts merely to fill a section.""",
}


def initial_prompt(strategy: str, goal: str, context: str, budget: int) -> str:
    if strategy not in _FORMATS:
        raise ValueError("未知摘要策略: {}".format(strategy))
    return """{shared}

Output organization:
{output_format}

Hard length limit: the returned memory must contain at most {budget} tokens
when measured with the cl100k_base tokenizer. Stay within this limit.

<high_level_goal>
{goal}
</high_level_goal>

<source_context>
{context}
</source_context>
""".format(
        shared=_SHARED_REQUIREMENTS,
        output_format=_FORMATS[strategy],
        budget=budget,
        goal=goal,
        context=context,
    )


def rewrite_prompt(
    strategy: str, goal: str, context: str, draft: str, budget: int
) -> str:
    if strategy not in _FORMATS:
        raise ValueError("未知摘要策略: {}".format(strategy))
    return """{shared}

Output organization:
{output_format}

The previous draft exceeded the hard limit. Rewrite it once to at most
{budget} cl100k_base tokens. Shorten aggressively while retaining supported
rules, applicability conditions, exceptions, and rare consequential details.
Return only the rewritten memory.

<high_level_goal>
{goal}
</high_level_goal>

<source_context>
{context}
</source_context>

<previous_over_limit_draft>
{draft}
</previous_over_limit_draft>
""".format(
        shared=_SHARED_REQUIREMENTS,
        output_format=_FORMATS[strategy],
        budget=budget,
        goal=goal,
        context=context,
        draft=draft,
    )


def prompt_digest(system_prompt: str, user_prompt: str) -> str:
    payload = system_prompt + "\0" + user_prompt
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
