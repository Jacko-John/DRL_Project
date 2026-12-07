"""d.2 四种记忆策略及未压缩完整上下文参考条件。"""

import math
import random
import re
import time
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .chunking import Chunk, chunk_context, join_in_source_order
from .models import BuildResult, LLMResult, MemoryRequest, TokenBudget
from .prompts import PROMPT_VERSION, SYSTEM_PROMPT, initial_prompt, prompt_digest, rewrite_prompt
from .tokenizer import TokenCounter

STRATEGIES = (
    "random_chunks",
    "relevant_chunks",
    "free_summary",
    "structured_summary",
)
SUMMARY_STRATEGIES = ("free_summary", "structured_summary")
_TERM = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]")


def _terms(text: str) -> List[str]:
    return _TERM.findall(text.lower())


def _relevance_scores(chunks: Sequence[Chunk], goal: str) -> Tuple[List[float], List[str]]:
    """冻结的词项重叠/IDF 选择规则，不使用测试问题或隐藏标注。"""

    chunk_terms = [_terms(chunk.text) for chunk in chunks]
    goal_terms = sorted(set(_terms(goal)))
    document_frequency = Counter()
    for terms in chunk_terms:
        document_frequency.update(set(terms))
    total = max(1, len(chunks))
    inverse_frequency = {
        term: math.log(1 + (total - document_frequency[term] + 0.5) / (document_frequency[term] + 0.5))
        for term in goal_terms
    }
    scores = []
    for terms in chunk_terms:
        frequencies = Counter(terms)
        numerator = sum(frequencies[term] * inverse_frequency[term] for term in goal_terms)
        scores.append(numerator / math.sqrt(max(1, len(terms))))
    return scores, goal_terms


def _fit_selection(
    candidates: Sequence[int],
    chunks: Sequence[Chunk],
    budget_tokens: int,
    counter: TokenCounter,
) -> Tuple[List[int], Optional[Dict[str, Any]]]:
    """按候选顺序贪心装入；无完整片段可放入时明确记录部分片段回退。"""

    selected = []
    for index in candidates:
        trial = selected + [index]
        text = join_in_source_order([chunks[item] for item in trial])
        if counter.count(text) <= budget_tokens:
            selected.append(index)
    if selected:
        return selected, None
    if not candidates:
        raise RuntimeError("没有可供选择的原文片段")
    index = candidates[0]
    chunk = chunks[index]
    kept, event = counter.truncate_prefix(
        chunk.text, budget_tokens, "no_complete_chunk_fits"
    )
    if event is None:
        raise RuntimeError("片段选择回退状态不一致")
    event["chunk_id"] = chunk.chunk_id
    return [index], event


class MemoryStrategies:
    """所有策略共享 tokenizer、切分配置和同一个摘要客户端。"""

    def __init__(
        self,
        counter: TokenCounter,
        llm_client: Optional[Any] = None,
        max_chunk_tokens: int = 256,
    ) -> None:
        if max_chunk_tokens < 1:
            raise ValueError("max_chunk_tokens 必须至少为 1")
        self.counter = counter
        self.llm_client = llm_client
        self.max_chunk_tokens = max_chunk_tokens

    def build(
        self, request: MemoryRequest, budget: TokenBudget, strategy: str, seed: int
    ) -> BuildResult:
        started = time.monotonic()
        if strategy in ("random_chunks", "relevant_chunks"):
            result = self._fragments(request, budget, strategy, seed)
        elif strategy in SUMMARY_STRATEGIES:
            result = self._summary(request, budget, strategy)
        elif strategy == "full_context":
            result = BuildResult(
                memory=request.context,
                metadata={"reference_condition": True, "llm_calls": []},
            )
        else:
            raise ValueError("未知记忆策略: {}".format(strategy))
        result.metadata["build_latency_seconds"] = time.monotonic() - started
        return result

    def _fragments(
        self, request: MemoryRequest, budget: TokenBudget, strategy: str, seed: int
    ) -> BuildResult:
        chunks = chunk_context(request.context, self.counter, self.max_chunk_tokens)
        metadata: Dict[str, Any] = {
            "chunking": {
                "rule": "sequential_paragraph_sentence_whitespace_v1",
                "max_chunk_tokens": self.max_chunk_tokens,
                "chunk_count": len(chunks),
            },
            "truncations": [],
        }
        if strategy == "random_chunks":
            candidates = list(range(len(chunks)))
            random.Random(seed).shuffle(candidates)
            metadata["selection"] = {
                "rule": "seeded_permutation_greedy_fit_v1",
                "seed": seed,
                "candidate_order": candidates,
            }
        else:
            scores, goal_terms = _relevance_scores(chunks, request.goal)
            ranked = sorted(range(len(chunks)), key=lambda i: (-scores[i], i))
            positive = [i for i in ranked if scores[i] > 0]
            candidates = positive if positive else ranked
            metadata["selection"] = {
                "rule": "goal_term_idf_greedy_fit_v1",
                "goal_terms": goal_terms,
                "zero_score_fallback": not positive,
                "candidate_order": candidates,
                "scores": [
                    {
                        "chunk_id": chunks[i].chunk_id,
                        "score": scores[i],
                        "char_start": chunks[i].char_start,
                        "char_end": chunks[i].char_end,
                    }
                    for i in ranked
                ],
            }
        selected, partial_event = _fit_selection(
            candidates, chunks, budget.limit_tokens, self.counter
        )
        selected_chunks = sorted(
            (chunks[i] for i in selected), key=lambda chunk: chunk.char_start
        )
        memory = join_in_source_order(selected_chunks)
        selected_metadata = []
        if partial_event is not None:
            metadata["truncations"].append(partial_event)
            memory = memory[: partial_event["removed_char_start"]]
            selected_metadata.append(
                {
                    **selected_chunks[0].to_dict(),
                    "partial": True,
                    "retained_char_end": selected_chunks[0].char_start
                    + partial_event["removed_char_start"],
                }
            )
        else:
            selected_metadata = [chunk.to_dict() for chunk in selected_chunks]
        metadata["selected_chunks"] = selected_metadata
        metadata["verbatim"] = partial_event is None
        metadata["selection"]["selected_order"] = [
            chunk.chunk_id for chunk in selected_chunks
        ]
        return BuildResult(memory=memory, metadata=metadata)

    def _call_metadata(
        self, stage: str, system_prompt: str, user_prompt: str, result: LLMResult
    ) -> Dict[str, Any]:
        return {
            "stage": stage,
            "model": result.model,
            "response_id": result.response_id,
            "prompt_sha256": prompt_digest(system_prompt, user_prompt),
            "latency_seconds": result.latency_seconds,
            "api_usage": result.usage,
            "cost_usd": result.cost_usd,
            "output_tokens_cl100k": self.counter.count(result.text),
            "output_text": result.text,
        }

    def _summary(
        self, request: MemoryRequest, budget: TokenBudget, strategy: str
    ) -> BuildResult:
        if self.llm_client is None:
            raise RuntimeError("摘要策略需要配置 LLM 客户端")
        prompt = initial_prompt(strategy, request.goal, request.context, budget.limit_tokens)
        initial = self.llm_client.complete(SYSTEM_PROMPT, prompt)
        calls = [self._call_metadata("initial", SYSTEM_PROMPT, prompt, initial)]
        memory = initial.text
        initial_tokens = self.counter.count(memory)
        rewrite_count = 0
        post_rewrite_tokens = None
        truncations = []
        if initial_tokens > budget.limit_tokens:
            rewrite_count = 1
            prompt = rewrite_prompt(
                strategy, request.goal, request.context, memory, budget.limit_tokens
            )
            rewritten = self.llm_client.complete(SYSTEM_PROMPT, prompt)
            calls.append(self._call_metadata("length_rewrite", SYSTEM_PROMPT, prompt, rewritten))
            memory = rewritten.text
            post_rewrite_tokens = self.counter.count(memory)
            if post_rewrite_tokens > budget.limit_tokens:
                memory, event = self.counter.truncate_prefix(
                    memory, budget.limit_tokens, "rewrite_still_over_limit"
                )
                if event is not None:
                    truncations.append(event)
        costs = [call["cost_usd"] for call in calls]
        metadata = {
            "prompt_version": PROMPT_VERSION,
            "summary_format": strategy,
            "rewrite_count": rewrite_count,
            "initial_over_limit": initial_tokens > budget.limit_tokens,
            "initial_output_tokens": initial_tokens,
            "post_rewrite_output_tokens": post_rewrite_tokens,
            "truncations": truncations,
            "llm_calls": calls,
            "llm_total_latency_seconds": sum(call["latency_seconds"] for call in calls),
            "llm_total_cost_usd": sum(costs) if all(cost is not None for cost in costs) else None,
        }
        return BuildResult(memory=memory, metadata=metadata)
