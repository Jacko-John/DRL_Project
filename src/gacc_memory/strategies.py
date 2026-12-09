"""d.2 四种记忆策略及 full_context/no_context 两个参照条件。"""

import json
import math
import random
import re
import threading
import time
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import summary_versions
from .chunking import (
    Chunk,
    chunk_context,
    chunk_context_fine,
    join_in_source_order,
    sentence_spans,
)
from .models import BuildResult, LLMResult, MemoryRequest, TokenBudget
from .prompts import (
    PROMPT_VERSION,
    SELECTION_PROMPT_VERSION,
    SELECTION_SYSTEM_PROMPT,
    SYSTEM_PROMPT,
    initial_prompt,
    prompt_digest,
    rewrite_prompt,
    selection_fragment,
    selection_prompt,
)
from .tokenizer import TokenCounter

STRATEGIES = (
    "random_chunks",
    "relevant_chunks",
    "free_summary",
    "structured_summary",
)
SUMMARY_STRATEGIES = ("free_summary", "structured_summary")
_TERM = re.compile(r"[a-z0-9_]+|[\u4e00-\u9fff]")

# v2：英文停用词与泛化动词小表（仅过滤 goal 词项；数字与中文单字不过滤）。
_STOPWORDS = frozenset(
    """a an the and or but if then than so such as of to in on at for with by from
    into over under between during without within is are was were be been being am
    do does did done have has had having will would shall should can could may might
    must it its this that these those he she they them his her their we you your i me
    my not no nor s t don now also very just about above after again all any because
    before below both each few more most other own same some too while who whom what
    when where how why which understand understands understanding include includes
    including report reports describe description summarize summary provide provides
    provided given using use used based""".split()
)
_WORD_BOUNDARY = re.compile(r"\S+\s*")

# v3：送入 LLM 精排的候选总 token 上限（含 prompt 模板与 goal）与片段数上限。
# 默认值单一来源：ExperimentConfig / CLI argparse / MemoryStrategies 均引用此处。
DEFAULT_SHORTLIST_TOKEN_LIMIT = 24000
DEFAULT_BM25_B = 0.5
# 旧名别名，保留向后兼容。
_SELECTION_SHORTLIST_TOKEN_LIMIT = DEFAULT_SHORTLIST_TOKEN_LIMIT
_SELECTION_MAX_FRAGMENTS = 260


def _terms(text: str) -> List[str]:
    return _TERM.findall(text.lower())


def _relevance_scores(chunks: Sequence[Chunk], goal: str) -> Tuple[List[float], List[str]]:
    """冻结的词项重叠/IDF 选择规则，不使用测试问题或隐藏标注。

    frozen v1 实现，由 selection_version=v1 路由调用，用于复现 v1 基线
    （runs/selection_v1_val_hy4），勿删除。
    """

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
    """v1 整块贪心装入（random_chunks 与 selection_version=v1 使用，保持向后兼容）。"""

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


def _goal_terms_v2(goal: str) -> Tuple[List[str], bool]:
    """过滤英文停用词与单字母词；若全部被过滤则回退原始词项。"""

    terms = sorted(set(_terms(goal)))
    filtered = [
        term
        for term in terms
        if term not in _STOPWORDS
        and not (len(term) == 1 and term.isascii() and term.isalpha())
    ]
    if filtered:
        return filtered, True
    return terms, False


def _relevance_scores_v2(
    chunks: Sequence[Chunk], goal: str, b: float = DEFAULT_BM25_B
) -> Tuple[List[float], List[str], bool]:
    """v2 确定性 BM25 式打分：tf 饱和 + 温和长度归一，不使用测试问题或隐藏标注。

    b 为长度归一强度（调参键 bm25_b，默认 0.5 与历史产物一致）。
    """

    chunk_terms = [_terms(chunk.text) for chunk in chunks]
    goal_terms, stopwords_filtered = _goal_terms_v2(goal)
    document_frequency = Counter()
    for terms in chunk_terms:
        document_frequency.update(set(terms))
    total = max(1, len(chunks))
    inverse_frequency = {
        term: math.log(1 + (total - document_frequency[term] + 0.5) / (document_frequency[term] + 0.5))
        for term in goal_terms
    }
    lengths = [max(1, len(terms)) for terms in chunk_terms]
    average_length = sum(lengths) / total
    k1 = 1.2
    scores = []
    for terms, length in zip(chunk_terms, lengths):
        frequencies = Counter(terms)
        norm = k1 * (1 - b + b * length / average_length)
        scores.append(
            sum(
                inverse_frequency[term]
                * frequencies[term]
                * (k1 + 1)
                / (frequencies[term] + norm)
                for term in goal_terms
                if frequencies[term]
            )
        )
    return scores, goal_terms, stopwords_filtered


def _fit_selection_fine(
    candidates: Sequence[int],
    chunks: Sequence[Chunk],
    budget_tokens: int,
    counter: TokenCounter,
) -> Tuple[List[Chunk], Dict[int, Tuple[int, str]], Optional[Dict[str, Any]]]:
    """v2 贪心装入：整块优先，句边界部分填充，最后词边界填满剩余预算。

    返回（选中片段、每块保留长度与边界类型、极端 token 截断事件）。
    句/词边界前缀均为原文连续子串，逐字保留；仅当预算小到连一个词都放不下时
    才回退到 v1 式 token 前缀截断（记录事件，verbatim=False）。
    """

    pieces: List[Chunk] = []
    retained: Dict[int, Tuple[int, str]] = {}
    fully_used = set()

    def join_count(items: Sequence[Chunk]) -> int:
        return counter.count(join_in_source_order(items))

    def trial_fits(index: int, end: int) -> bool:
        chunk = chunks[index]
        piece = Chunk(chunk.chunk_id, chunk.text[:end], chunk.char_start, chunk.char_start + end, 0)
        trial = [item for item in pieces if item.chunk_id != chunk.chunk_id] + [piece]
        return join_count(trial) <= budget_tokens

    def largest_fit(index: int, ends: Sequence[int]) -> Optional[int]:
        # token 数对字符长度并非严格单调（单调性近似），二分结果经 trial_fits 实测校验。
        low, high, best = 0, len(ends) - 1, -1
        while low <= high:
            middle = (low + high) // 2
            if trial_fits(index, ends[middle]):
                best, low = middle, middle + 1
            else:
                high = middle - 1
        return ends[best] if best >= 0 else None

    def apply(index: int, end: int, boundary: str) -> None:
        chunk = chunks[index]
        text = chunk.text[:end]
        piece = Chunk(
            chunk.chunk_id, text, chunk.char_start, chunk.char_start + end, counter.count(text)
        )
        pieces[:] = [item for item in pieces if item.chunk_id != chunk.chunk_id] + [piece]
        retained[index] = (end, boundary)

    # 注意：主循环不可在“预算已满”时早停——token 计数对拼接不可加，
    # 在已有片段之间插入新片段（如单个换行符）可能因边界合并不增加总 token，
    # 预算满后仍有候选可装入（实例：Loong_g06@5%，chunk 146/268）。
    for index in candidates:
        chunk = chunks[index]
        if trial_fits(index, len(chunk.text)):
            apply(index, len(chunk.text), "whole")
            fully_used.add(index)
            continue
        sentence_ends = [
            end for _, end in sentence_spans(chunk.text) if end < len(chunk.text)
        ]
        if sentence_ends:
            end = largest_fit(index, sentence_ends)
            if end is not None:
                apply(index, end, "sentence")
    if join_count(pieces) < budget_tokens:
        for index in candidates:
            if index in fully_used:
                continue
            chunk = chunks[index]
            start_rel = retained.get(index, (0, ""))[0]
            suffix = chunk.text[start_rel:]
            word_ends = [
                start_rel + match.end() for match in _WORD_BOUNDARY.finditer(suffix)
            ]
            if not word_ends:
                continue
            end = largest_fit(index, word_ends)
            if end is not None:
                previous = retained.get(index, (0, ""))[1]
                apply(index, end, "sentence+word" if previous == "sentence" else "word")
                break
    if pieces:
        return pieces, retained, None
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
    piece = Chunk(
        chunk.chunk_id, kept, chunk.char_start, chunk.char_start + len(kept), counter.count(kept)
    )
    return [piece], {index: (len(kept), "token_prefix")}, event


def _spread_order(count: int) -> List[int]:
    """确定性二分遍历序：让零分候选按位置均匀铺开，避免跨语言场景只送文档开头。"""

    order: List[int] = []
    stack = [(0, count)]
    while stack:
        low, high = stack.pop()
        if low >= high:
            continue
        middle = (low + high) // 2
        order.append(middle)
        stack.append((middle + 1, high))
        stack.append((low, middle))
    return order


def _parse_ranking(text: str, allowed: Sequence[int]) -> Tuple[List[int], Dict[str, Any]]:
    """解析 LLM 输出的编号排序；只接受编号，缺失编号按送入顺序补齐。

    完全无法解析/无合法编号时抛 ValueError，由调用方回退 BM25。
    """

    payload = text.strip()
    if payload.startswith("```"):
        payload = re.sub(r"^```[a-zA-Z]*\s*", "", payload)
        payload = re.sub(r"\s*```$", "", payload.strip())
    starts = [pos for pos in (payload.find("{"), payload.find("[")) if pos >= 0]
    if not starts:
        raise ValueError("no_json_payload")
    try:
        value, _ = json.JSONDecoder().raw_decode(payload[min(starts):])
    except json.JSONDecodeError as exc:
        raise ValueError("json_decode_error") from exc
    if isinstance(value, dict):
        value = value.get("ranking")
    if not isinstance(value, list) or not value:
        raise ValueError("ranking_not_a_nonempty_list")
    allowed_set = set(allowed)
    valid: List[int] = []
    seen = set()
    invalid = 0
    duplicated = 0
    for item in value:
        if isinstance(item, bool):
            invalid += 1
            continue
        if isinstance(item, int):
            number = item
        elif isinstance(item, str) and item.strip().isdecimal():
            number = int(item.strip())
        else:
            invalid += 1
            continue
        if number not in allowed_set:
            invalid += 1
            continue
        if number in seen:
            duplicated += 1
            continue
        seen.add(number)
        valid.append(number)
    if not valid:
        raise ValueError("no_valid_fragment_ids")
    missing = [index for index in allowed if index not in seen]
    info = {
        "returned_count": len(value),
        "valid_count": len(valid),
        "invalid_or_unknown_count": invalid,
        "duplicated_count": duplicated,
        "missing_count": len(missing),
        "repaired": bool(missing or invalid or duplicated),
    }
    return valid + missing, info


class MemoryStrategies:
    """所有策略共享 tokenizer、切分配置和同一个摘要客户端。"""

    def __init__(
        self,
        counter: TokenCounter,
        llm_client: Optional[Any] = None,
        max_chunk_tokens: int = 256,
        selection_version: str = "v3",
        bm25_b: float = DEFAULT_BM25_B,
        shortlist_token_limit: int = DEFAULT_SHORTLIST_TOKEN_LIMIT,
        prompt_version: str = PROMPT_VERSION,
    ) -> None:
        if max_chunk_tokens < 1:
            raise ValueError("max_chunk_tokens 必须至少为 1")
        if selection_version not in ("v1", "v2", "v3"):
            raise ValueError("selection_version 必须为 v1/v2/v3")
        if not 0 <= bm25_b <= 1:
            raise ValueError("bm25_b 必须位于 [0, 1]")
        if shortlist_token_limit < 1:
            raise ValueError("shortlist_token_limit 必须至少为 1")
        self.counter = counter
        self.llm_client = llm_client
        self.max_chunk_tokens = max_chunk_tokens
        self.selection_version = selection_version
        self.bm25_b = bm25_b
        self.shortlist_token_limit = shortlist_token_limit
        # free_summary 与 structured_summary 提示词版本（默认 v1，与既有产物一致）；
        # v2 时 free/structured 各用自己的 v2 模板（effective_version 路由）。
        self.prompt_version = prompt_version
        # v3：同一 goal 的精排结果跨预算、跨 repeat 共享（run 级缓存，
        # MemoryStrategies 全 run 单实例），每 goal 仅 1 次 LLM 调用；
        # 多 repeat 只测 reader/judge 方差。
        self._selection_cache: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self._selection_lock = threading.Lock()
        self._selection_key_locks: Dict[Tuple[str, str], threading.Lock] = {}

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
        elif strategy == "no_context":
            # baseline 参照条件：空记忆，0 次压缩调用，不读取任何上下文。
            result = BuildResult(
                memory="",
                metadata={"reference_condition": True, "llm_calls": []},
            )
        else:
            raise ValueError("未知记忆策略: {}".format(strategy))
        result.metadata["build_latency_seconds"] = time.monotonic() - started
        return result

    def _fragments(
        self, request: MemoryRequest, budget: TokenBudget, strategy: str, seed: int
    ) -> BuildResult:
        if strategy == "relevant_chunks" and self.selection_version in ("v2", "v3"):
            # v2：强制无 LLM（BM25 序 + 零分尾部兜底 + 部分填充）；
            # v3：BM25 粗筛 + LLM 精排 + 缓存 + 回退。
            return self._relevant_fine(request, budget)
        # v1 relevant_chunks 与 random_chunks：HEAD 冻结路径，逐行保持语义一致。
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

    def _selection_shortlist(
        self, goal: str, chunks: Sequence[Chunk], positive: Sequence[int], ranked: Sequence[int], scores: Sequence[float]
    ) -> Tuple[List[int], str, int]:
        """BM25 粗筛：正分候选优先，零分候选按均匀铺开序补充，总 token 控制在限额内。"""

        zero = [i for i in ranked if scores[i] <= 0]
        zero_spread = [zero[k] for k in _spread_order(len(zero))]
        overhead = self.counter.count(selection_prompt(goal, ""))
        used = overhead
        shortlist: List[int] = []
        parts: List[str] = []
        for index in list(positive) + zero_spread:
            if len(shortlist) >= _SELECTION_MAX_FRAGMENTS:
                break
            fragment = selection_fragment(chunks[index].chunk_id, chunks[index].text)
            cost = self.counter.count(fragment)
            if used + cost > self.shortlist_token_limit:
                continue
            shortlist.append(index)
            parts.append(fragment)
            used += cost
        prompt = selection_prompt(goal, "".join(parts))
        prompt_tokens = self.counter.count(prompt)
        # 拼接边界可能使实际计数略超估算，从尾部剔除直至满足限额。
        while prompt_tokens > self.shortlist_token_limit and shortlist:
            shortlist.pop()
            parts.pop()
            prompt = selection_prompt(goal, "".join(parts))
            prompt_tokens = self.counter.count(prompt)
        return shortlist, prompt, prompt_tokens

    def _compute_llm_selection(
        self,
        request: MemoryRequest,
        chunks: Sequence[Chunk],
        scores: Sequence[float],
        ranked: Sequence[int],
        positive: Sequence[int],
        bm25_order: Sequence[int],
    ) -> Dict[str, Any]:
        shortlist, prompt, prompt_tokens = self._selection_shortlist(
            request.goal, chunks, positive, ranked, scores
        )
        base: Dict[str, Any] = {
            "shortlist": shortlist,
            "prompt_tokens": prompt_tokens,
            "calls": [],
            "ranking_info": None,
        }
        if not shortlist:
            return {
                **base, "selection_mode": "bm25_fallback",
                "fallback_reason": "empty_shortlist", "order": list(bm25_order),
            }
        try:
            result = self.llm_client.complete(SELECTION_SYSTEM_PROMPT, prompt)
        except Exception as exc:
            return {
                **base, "selection_mode": "bm25_fallback",
                "fallback_reason": "llm_call_failed: {}".format(exc), "order": list(bm25_order),
            }
        call = self._call_metadata("selection", SELECTION_SYSTEM_PROMPT, prompt, result)
        try:
            order, info = _parse_ranking(result.text, shortlist)
        except ValueError as exc:
            return {
                **base, "calls": [call], "selection_mode": "bm25_fallback",
                "fallback_reason": "ranking_parse_failed: {}".format(exc),
                "order": list(bm25_order),
            }
        shortlisted = set(shortlist)
        tail = [i for i in bm25_order if i not in shortlisted]
        return {
            **base, "calls": [call], "selection_mode": "llm",
            "fallback_reason": None, "ranking_info": info, "order": order + tail,
        }

    def _llm_selection(
        self,
        request: MemoryRequest,
        chunks: Sequence[Chunk],
        scores: Sequence[float],
        ranked: Sequence[int],
        positive: Sequence[int],
        bm25_order: Sequence[int],
    ) -> Dict[str, Any]:
        """每 goal 只算一次精排（线程安全 run 级缓存）。

        精排结果跨预算、跨 repeat 共享（排序与预算/repeat 无关），
        多 repeat 只测 reader/judge 方差。
        """

        key = (request.context_id, request.goal_id)
        with self._selection_lock:
            cached = self._selection_cache.get(key)
            key_lock = self._selection_key_locks.setdefault(key, threading.Lock())
        if cached is not None:
            return {**cached, "cache": "hit"}
        with key_lock:
            with self._selection_lock:
                cached = self._selection_cache.get(key)
            if cached is not None:
                return {**cached, "cache": "hit"}
            entry = self._compute_llm_selection(
                request, chunks, scores, ranked, positive, bm25_order
            )
            with self._selection_lock:
                self._selection_cache[key] = entry
            return {**entry, "cache": "miss"}

    def _relevant_fine(self, request: MemoryRequest, budget: TokenBudget) -> BuildResult:
        """v2/v3 relevant_chunks：细粒度候选 + BM25 打分 + v2 部分填充。

        v2 强制 llm_client=None（确定性 0 次 LLM 调用）；v3 额外做 BM25 粗筛 +
        LLM 编号精排，LLM 只输出片段编号排序，记忆正文始终逐字来自原文；
        失败回退 v2 BM25 序。
        """

        fine_max = max(1, self.max_chunk_tokens // 2)
        fine_min = max(1, fine_max // 2)
        chunks = chunk_context_fine(
            request.context, self.counter, fine_min, fine_max
        )
        scores, goal_terms, stopwords_filtered = _relevance_scores_v2(
            chunks, request.goal, b=self.bm25_b
        )
        ranked = sorted(range(len(chunks)), key=lambda i: (-scores[i], i))
        positive = [i for i in ranked if scores[i] > 0]
        # v2 序：正分候选优先，零分块按排名次序尾部兜底，保证预算总能装满。
        bm25_order = positive + [i for i in ranked if scores[i] <= 0]
        if self.llm_client is None or self.selection_version == "v2":
            selection: Dict[str, Any] = {
                "selection_mode": "bm25_fallback",
                "fallback_reason": (
                    "no_llm_client" if self.llm_client is None
                    else "selection_version_v2_no_llm"
                ),
                "order": list(bm25_order),
                "shortlist": [], "prompt_tokens": None,
                "calls": [], "ranking_info": None, "cache": "not_applicable",
            }
        else:
            selection = self._llm_selection(
                request, chunks, scores, ranked, positive, bm25_order
            )
        candidates = selection["order"]
        pieces, retained, truncation_event = _fit_selection_fine(
            candidates, chunks, budget.limit_tokens, self.counter
        )
        selected_pieces = sorted(pieces, key=lambda piece: piece.char_start)
        memory = join_in_source_order(selected_pieces)
        selected_metadata = []
        partial_fill_count = 0
        for piece in selected_pieces:
            entry = piece.to_dict()
            kept_end, boundary = retained[piece.chunk_id]
            if kept_end < len(chunks[piece.chunk_id].text):
                partial_fill_count += 1
                entry["partial"] = True
                entry["retained_char_end"] = piece.char_end
                entry["partial_boundary"] = boundary
            selected_metadata.append(entry)
        calls = selection["calls"]
        new_call_count = len(calls) if selection["cache"] == "miss" else 0
        costs = [call["cost_usd"] for call in calls]
        metadata: Dict[str, Any] = {
            "chunking": {
                "rule": "sentence_merge_fine_v2",
                "target_min_tokens": fine_min,
                "max_chunk_tokens": fine_max,
                "chunk_count": len(chunks),
            },
            "truncations": [truncation_event] if truncation_event is not None else [],
            "selection": {
                "rule": (
                    "goal_term_bm25_partial_fit_v2"
                    if self.selection_version == "v2"
                    else "llm_rerank_bm25_shortlist_partial_fit_v3"
                ),
                "selection_version": self.selection_version,
                "prompt_version": SELECTION_PROMPT_VERSION,
                "selection_mode": selection["selection_mode"],
                "fallback_reason": selection["fallback_reason"],
                "goal_terms": goal_terms,
                "stopwords_filtered": stopwords_filtered,
                "scoring": {"formula": "bm25", "k1": 1.2, "b": self.bm25_b},
                "zero_score_fallback": not positive,
                "shortlist": {
                    "token_limit": self.shortlist_token_limit,
                    "max_fragments": _SELECTION_MAX_FRAGMENTS,
                    "count": len(selection["shortlist"]),
                    "prompt_tokens": selection["prompt_tokens"],
                    "chunk_ids": selection["shortlist"],
                    "zero_score_order": "bisect_spread",
                },
                "llm": {
                    "cache": selection["cache"],
                    "new_call_count": new_call_count,
                    "ranking": selection["ranking_info"],
                },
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
                "selected_order": [piece.chunk_id for piece in selected_pieces],
                "partial_fill_count": partial_fill_count,
            },
            "selected_chunks": selected_metadata,
            "verbatim": truncation_event is None,
            "llm_calls": calls,
            "llm_calls_shared": selection["cache"] == "hit",
            "llm_total_latency_seconds": sum(call["latency_seconds"] for call in calls),
            "llm_total_cost_usd": sum(costs) if costs and all(cost is not None for cost in costs) else None,
        }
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
        prompt = summary_versions.initial_prompt(
            strategy, request.goal, request.context, budget.limit_tokens, self.prompt_version
        )
        initial = self.llm_client.complete(SYSTEM_PROMPT, prompt)
        calls = [self._call_metadata("initial", SYSTEM_PROMPT, prompt, initial)]
        memory = initial.text
        initial_tokens = self.counter.count(memory)
        rewrite_count = 0
        post_rewrite_tokens = None
        truncations = []
        if initial_tokens > budget.limit_tokens:
            rewrite_count = 1
            prompt = summary_versions.rewrite_prompt(
                strategy, request.goal, request.context, memory, budget.limit_tokens,
                self.prompt_version,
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
            "prompt_version": summary_versions.effective_version(strategy, self.prompt_version),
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
