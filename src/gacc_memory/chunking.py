"""两种原文片段策略共享的确定性、无损切分规则。"""

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Sequence, Tuple

from .tokenizer import TokenCounter

_BOUNDARY = re.compile(r"\n\s*\n|(?<=[.!?。！？])\s+|\s+")


@dataclass(frozen=True)
class Chunk:
    """通过字符位置引用原文的片段，不做任何改写。"""

    chunk_id: int
    text: str
    char_start: int
    char_end: int
    token_count: int

    def to_dict(self, include_text: bool = False) -> Dict[str, Any]:
        value = {
            "chunk_id": self.chunk_id,
            "char_start": self.char_start,
            "char_end": self.char_end,
            "token_count": self.token_count,
        }
        if include_text:
            value["text"] = self.text
        return value


def _preferred_cut(text: str, start: int, end: int) -> int:
    """在 token 上限内优先使用段落、句子或空白边界。"""

    window = text[start:end]
    minimum = max(1, int(len(window) * 0.6))
    boundaries = [
        match.end()
        for match in _BOUNDARY.finditer(window)
        if minimum <= match.end() < len(window)
    ]
    return start + (boundaries[-1] if boundaries else len(window))


def chunk_context(
    text: str, counter: TokenCounter, max_chunk_tokens: int = 256
) -> List[Chunk]:
    """顺序覆盖原文；全部片段直接拼接可逐字恢复原上下文。"""

    if max_chunk_tokens < 1:
        raise ValueError("max_chunk_tokens 必须至少为 1")
    chunks = []
    start = 0
    while start < len(text):
        if counter.count(text[start:]) <= max_chunk_tokens:
            end = len(text)
        else:
            low, high = start + 1, len(text)
            while low < high:
                middle = (low + high + 1) // 2
                if counter.count(text[start:middle]) <= max_chunk_tokens:
                    low = middle
                else:
                    high = middle - 1
            end = _preferred_cut(text, start, low)
        if end <= start:
            raise RuntimeError("切分位置未前进")
        piece = text[start:end]
        chunks.append(
            Chunk(
                chunk_id=len(chunks),
                text=piece,
                char_start=start,
                char_end=end,
                token_count=counter.count(piece),
            )
        )
        start = end
    if "".join(chunk.text for chunk in chunks) != text:
        raise RuntimeError("无损切分校验失败")
    return chunks


def join_in_source_order(chunks: Sequence[Chunk]) -> str:
    """无论选择顺序如何，最终均按原文位置拼接。"""

    return "".join(
        chunk.text for chunk in sorted(chunks, key=lambda item: item.char_start)
    )


# v2 细粒度切分：中文句末标点立即切；英文 .!?; 需后接空白/结尾（避免小数/缩写误切）；换行也作边界。
_SENTENCE_END = re.compile(
    r"[。！？；]+[”’』）)\]]*|[.!?;]+[\"'”』）)\]]*(?=\s|$)|\n+"
)


def sentence_spans(text: str) -> List[Tuple[int, int]]:
    """确定性的无损句子切分，返回覆盖全文的 (char_start, char_end) 序列。"""

    if not text:
        return []
    cuts = [0]
    for match in _SENTENCE_END.finditer(text):
        if match.end() > cuts[-1]:
            cuts.append(match.end())
    if cuts[-1] != len(text):
        cuts.append(len(text))
    spans = list(zip(cuts[:-1], cuts[1:]))
    if "".join(text[s:e] for s, e in spans) != text:
        raise RuntimeError("句子切分无损校验失败")
    return spans


def chunk_context_fine(
    text: str,
    counter: TokenCounter,
    target_min_tokens: int = 64,
    max_chunk_tokens: int = 128,
) -> List[Chunk]:
    """v2 细粒度候选：句级切分后合并短句至约 64–128 token；超长句按 token 硬切。

    与 chunk_context 一样顺序覆盖原文，全部片段拼接可逐字恢复原上下文。
    """

    if max_chunk_tokens < 1 or target_min_tokens < 1:
        raise ValueError("细粒度切分的 token 上限与目标下限必须至少为 1")
    units: List[Tuple[int, int]] = []
    for span_start, span_end in sentence_spans(text):
        if counter.count(text[span_start:span_end]) <= max_chunk_tokens:
            units.append((span_start, span_end))
            continue
        start = span_start
        while start < span_end:
            if counter.count(text[start:span_end]) <= max_chunk_tokens:
                end = span_end
            else:
                # 防御极小配置：单字符 token 数已超上限时二分必然无法前进，
                # 属配置错误（默认 fine_max=128 下不触发）。
                if counter.count(text[start:start + 1]) > max_chunk_tokens:
                    raise ValueError(
                        "细粒度切分配置错误：max_chunk_tokens={} 小于单个字符的 token 数，"
                        "无法硬切超长句，请增大 chunk 上限".format(max_chunk_tokens)
                    )
                low, high = start + 1, span_end
                while low < high:
                    middle = (low + high + 1) // 2
                    if counter.count(text[start:middle]) <= max_chunk_tokens:
                        low = middle
                    else:
                        high = middle - 1
                end = _preferred_cut(text, start, low)
            if end <= start:
                raise RuntimeError("细粒度切分位置未前进")
            units.append((start, end))
            start = end
    chunks: List[Chunk] = []
    buf_start: int = -1
    buf_end: int = -1

    def emit(start: int, end: int) -> None:
        piece = text[start:end]
        chunks.append(
            Chunk(
                chunk_id=len(chunks),
                text=piece,
                char_start=start,
                char_end=end,
                token_count=counter.count(piece),
            )
        )

    for unit_start, unit_end in units:
        if buf_start < 0:
            buf_start, buf_end = unit_start, unit_end
            continue
        current_tokens = counter.count(text[buf_start:buf_end])
        merged_tokens = counter.count(text[buf_start:unit_end])
        if current_tokens < target_min_tokens and merged_tokens <= max_chunk_tokens:
            buf_end = unit_end
        else:
            emit(buf_start, buf_end)
            buf_start, buf_end = unit_start, unit_end
    if buf_start >= 0:
        emit(buf_start, buf_end)
    if "".join(chunk.text for chunk in chunks) != text:
        raise RuntimeError("细粒度切分无损校验失败")
    return chunks
