"""两类摘要共享信息保留要求，仅输出组织方式不同；v3 新增选块排序 prompt。"""

import hashlib

PROMPT_VERSION = "d2-summary-v1"
SELECTION_PROMPT_VERSION = "d2-selection-v3"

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
    return render_initial_prompt(_FORMATS[strategy], goal, context, budget)


def render_initial_prompt(output_format: str, goal: str, context: str, budget: int) -> str:
    """v1 外层模板的唯一实现；structured v2 仅替换格式段复用本模板。"""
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
        output_format=output_format,
        budget=budget,
        goal=goal,
        context=context,
    )


def rewrite_prompt(
    strategy: str, goal: str, context: str, draft: str, budget: int
) -> str:
    if strategy not in _FORMATS:
        raise ValueError("未知摘要策略: {}".format(strategy))
    return render_rewrite_prompt(_FORMATS[strategy], goal, context, draft, budget)


def render_rewrite_prompt(
    output_format: str, goal: str, context: str, draft: str, budget: int
) -> str:
    """v1 重写外层模板的唯一实现；structured v2 仅替换格式段复用本模板。"""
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
        output_format=output_format,
        budget=budget,
        goal=goal,
        context=context,
        draft=draft,
    )


# v3 选块精排：LLM 只输出片段编号排序，绝不生成正文文本。
SELECTION_SYSTEM_PROMPT = """You are a relevance ranker for a memory-selection system.
You receive a high-level information goal and numbered verbatim source fragments.
Judge each fragment by whether it contains evidence needed to answer questions
about the goal. The goal may be in English while fragments are in Chinese or
another language: judge by meaning, never by surface word overlap.
Return only a JSON object {"ranking": [fragment numbers]} listing every given
fragment number exactly once, most relevant first. Never output fragment text,
summaries, explanations, or any content other than that JSON object."""


def selection_prompt(goal: str, fragments: str) -> str:
    """fragments 为已编号的候选片段文本块（编号按原文顺序）。"""

    return """Rank the numbered source fragments below by how likely they contain the
evidence needed for the high-level goal. Put fragments with direct evidence
(the entities, events, numbers, definitions, or relations the goal asks about)
first; fragments only loosely related to the topic next; unrelated fragments
last. Cross-language matching is required: for example, an English goal about a
company's financial report matches Chinese fragments carrying that company's
figures, even without shared words.

Output format: a single JSON object {{"ranking": [n1, n2, ...]}} where each
given fragment number appears exactly once, ordered from most to least
relevant. Output no other text.

<high_level_goal>
{goal}
</high_level_goal>

<numbered_fragments>
{fragments}
</numbered_fragments>
""".format(goal=goal, fragments=fragments)


def selection_fragment(chunk_id: int, text: str) -> str:
    """单个候选片段的带编号渲染，逐字保留原文。"""

    return "[{id}]\n{text}\n\n".format(id=chunk_id, text=text)


def prompt_digest(system_prompt: str, user_prompt: str) -> str:
    payload = system_prompt + "\0" + user_prompt
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def template_digests(strategy: str) -> dict:
    """用固定输入渲染实际发送的模板，使指纹独立于样本。"""
    initial = initial_prompt(strategy, "{goal}", "{context}", 1)
    rewrite = rewrite_prompt(strategy, "{goal}", "{context}", "{draft}", 1)
    return {
        "initial": prompt_digest(SYSTEM_PROMPT, initial),
        "rewrite": prompt_digest(SYSTEM_PROMPT, rewrite),
    }
