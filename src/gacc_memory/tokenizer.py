"""与 GACC-Bench 对齐的 cl100k_base 计数、预算和固定前缀截断。"""

import math
from typing import Any, Dict, Optional, Tuple

from .models import TokenBudget


class TokenCounter:
    """延迟加载 tokenizer，保证所有策略共享完全相同的计数实现。"""

    def __init__(self, name: str = "cl100k_base") -> None:
        self.name = name
        self._encoding = None

    @property
    def encoding(self) -> Any:
        if self._encoding is None:
            try:
                import tiktoken
            except ImportError as exc:
                raise RuntimeError("缺少 tiktoken，请先安装项目依赖") from exc
            self._encoding = tiktoken.get_encoding(self.name)
        return self._encoding

    def count(self, text: str) -> int:
        return len(self.encoding.encode(text or ""))

    def budget(self, text: str, ratio: float) -> TokenBudget:
        if not 0 < ratio <= 1:
            raise ValueError("预算比例必须位于 (0, 1] 区间")
        source_tokens = self.count(text)
        limit_tokens = max(1, math.floor(source_tokens * ratio))
        return TokenBudget(
            ratio=ratio,
            source_tokens=source_tokens,
            limit_tokens=limit_tokens,
            tokenizer=self.name,
        )

    def truncate_prefix(
        self, text: str, limit_tokens: int, reason: str
    ) -> Tuple[str, Optional[Dict[str, Any]]]:
        """按预注册的 token 前缀规则截断，并记录被删后缀及位置。"""

        if limit_tokens < 1:
            raise ValueError("截断预算必须至少为 1")
        tokens = self.encoding.encode(text)
        if len(tokens) <= limit_tokens:
            return text, None
        kept = self.encoding.decode(tokens[:limit_tokens], errors="ignore")
        if not text.startswith(kept):
            raise RuntimeError("tokenizer 前缀解码未形成原文前缀，无法安全记录截断")
        event = {
            "reason": reason,
            "rule": "{}_token_prefix".format(self.name),
            "removed_side": "suffix",
            "source_tokens": len(tokens),
            "kept_tokens": self.count(kept),
            "removed_token_start": limit_tokens,
            "removed_token_end": len(tokens),
            "removed_char_start": len(kept),
            "removed_char_end": len(text),
            "removed_text": text[len(kept) :],
        }
        return kept, event
