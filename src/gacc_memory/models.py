"""实验输入与输出的数据模型；输入模型刻意不包含测试问题或答案。"""

from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional


@dataclass(frozen=True)
class MemoryRequest:
    """压缩器可见的全部信息。"""

    context_id: str
    goal_id: str
    context: str
    goal: str

    def __post_init__(self) -> None:
        if not self.context_id or not self.goal_id:
            raise ValueError("context_id 和 goal_id 不能为空")
        if not self.context.strip():
            raise ValueError("context 不能为空")
        if not self.goal.strip():
            raise ValueError("goal 不能为空")

    @classmethod
    def from_gacc_record(cls, record: Mapping[str, Any]) -> "MemoryRequest":
        """只投影公开字段，禁止把 questions 等隐藏字段传入策略。"""

        required = ("context_id", "goal_id", "context", "goal")
        missing = [key for key in required if key not in record]
        if missing:
            raise ValueError("GACC 记录缺少字段: {}".format(", ".join(missing)))
        return cls(
            context_id=str(record["context_id"]),
            goal_id=str(record["goal_id"]),
            context=str(record["context"]),
            goal=str(record["goal"]),
        )


@dataclass(frozen=True)
class TokenBudget:
    """由同一原文和同一 tokenizer 派生的预算。"""

    ratio: float
    source_tokens: int
    limit_tokens: int
    tokenizer: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ratio": self.ratio,
            "source_tokens": self.source_tokens,
            "limit_tokens": self.limit_tokens,
            "tokenizer": self.tokenizer,
        }


@dataclass
class LLMResult:
    """一次模型调用的可审计结果，不包含认证信息。"""

    text: str
    model: str
    latency_seconds: float
    usage: Dict[str, int] = field(default_factory=dict)
    cost_usd: Optional[float] = None
    response_id: Optional[str] = None


@dataclass
class BuildResult:
    """单一策略、预算和重复次数下生成的记忆及审计元数据。"""

    memory: str
    metadata: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": "ok",
            "memory": self.memory,
            **self.metadata,
        }
