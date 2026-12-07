"""两种原文片段策略共享的确定性、无损切分规则。"""

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Sequence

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
