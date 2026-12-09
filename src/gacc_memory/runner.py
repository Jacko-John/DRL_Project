"""统一实验计划、稳定随机种子和最终预算校验。"""

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterator, List, Optional, Tuple

from .models import MemoryRequest, TokenBudget
from .prompts import PROMPT_VERSION
from . import summary_versions
from .strategies import (
    DEFAULT_BM25_B,
    DEFAULT_SHORTLIST_TOKEN_LIMIT,
    STRATEGIES,
    MemoryStrategies,
)
from .tokenizer import TokenCounter


@dataclass(frozen=True)
class ExperimentConfig:
    """正式实验可将 budgets 保持为 5%/10%，repeats 设为 3。"""

    budgets: Tuple[float, ...] = (0.05, 0.10)
    strategies: Tuple[str, ...] = STRATEGIES
    repeats: int = 1
    base_seed: int = 2026
    max_chunk_tokens: int = 256
    include_full_context: bool = False
    include_no_context: bool = False
    prompt_version: str = PROMPT_VERSION
    sampling: Dict[str, Any] = field(default_factory=lambda: {"temperature": 0.0})
    # relevant_chunks 选择策略版本与调参键（进 manifest.config → run_fingerprint，
    # 异配置同目录自动拒绝）。
    selection_version: str = "v3"
    bm25_b: float = DEFAULT_BM25_B
    shortlist_token_limit: int = DEFAULT_SHORTLIST_TOKEN_LIMIT

    def __post_init__(self) -> None:
        if not self.budgets or any(not 0 < ratio <= 1 for ratio in self.budgets):
            raise ValueError("至少提供一个位于 (0, 1] 的预算")
        if len(set(self.budgets)) != len(self.budgets):
            raise ValueError("预算不能重复")
        unknown = set(self.strategies) - set(STRATEGIES)
        if not self.strategies or unknown:
            raise ValueError("策略列表无效: {}".format(sorted(unknown)))
        if self.repeats < 1 or self.max_chunk_tokens < 1:
            raise ValueError("repeats 和 max_chunk_tokens 必须至少为 1")
        if self.selection_version not in ("v1", "v2", "v3"):
            raise ValueError("selection_version 必须为 v1/v2/v3")
        if not 0 <= self.bm25_b <= 1:
            raise ValueError("bm25_b 必须位于 [0, 1]")
        if self.shortlist_token_limit < 1:
            raise ValueError("shortlist_token_limit 必须至少为 1")
        if self.prompt_version not in summary_versions.VERSIONS.values():
            raise ValueError("未知的自由摘要提示词版本: {}".format(self.prompt_version))

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class MemoryExperiment:
    """同一请求上的所有条件共享同一个 TokenBudget 计算路径。"""

    def __init__(
        self,
        counter: Optional[TokenCounter] = None,
        llm_client: Optional[Any] = None,
        config: Optional[ExperimentConfig] = None,
    ) -> None:
        self.counter = counter or TokenCounter()
        self.config = config or ExperimentConfig()
        self.strategies = MemoryStrategies(
            counter=self.counter,
            llm_client=llm_client,
            max_chunk_tokens=self.config.max_chunk_tokens,
            selection_version=self.config.selection_version,
            bm25_b=self.config.bm25_b,
            shortlist_token_limit=self.config.shortlist_token_limit,
            prompt_version=self.config.prompt_version,
        )

    def seed(self, request: MemoryRequest, ratio: float, strategy: str, repeat: int) -> int:
        payload = json.dumps(
            [self.config.base_seed, request.context_id, request.goal_id, ratio, strategy, repeat],
            ensure_ascii=False,
        )
        digest = hashlib.sha256(payload.encode("utf-8")).digest()
        return int.from_bytes(digest[:8], "big")

    def plan(self, request: MemoryRequest) -> Iterator[Tuple[float, str, int]]:
        del request  # 计划仅由冻结配置决定。
        for ratio in self.config.budgets:
            for strategy in self.config.strategies:
                for repeat in range(self.config.repeats):
                    yield ratio, strategy, repeat
        if self.config.include_full_context:
            yield 1.0, "full_context", 0
        if self.config.include_no_context:
            yield 0.0, "no_context", 0

    def build(
        self, request: MemoryRequest, ratio: float, strategy: str, repeat: int
    ) -> Dict[str, Any]:
        if strategy not in ("full_context", "no_context") and (
            ratio not in self.config.budgets or strategy not in self.config.strategies
        ):
            raise ValueError("请求的条件不在冻结实验计划中")
        if strategy == "full_context":
            ratio = 1.0
        if strategy == "no_context":
            # 参照条件：零预算、空记忆，不走 counter.budget（其拒绝 ratio=0）。
            ratio = 0.0
            budget = TokenBudget(
                ratio=0.0,
                source_tokens=self.counter.count(request.context),
                limit_tokens=0,
                tokenizer=self.counter.name,
            )
        else:
            budget = self.counter.budget(request.context, ratio)
        seed = self.seed(request, ratio, strategy, repeat)
        result = self.strategies.build(request, budget, strategy, seed)
        truncations = result.metadata.setdefault("truncations", [])
        retained_tokens = self.counter.count(result.memory)
        if retained_tokens > budget.limit_tokens:
            memory, event = self.counter.truncate_prefix(
                result.memory, budget.limit_tokens, "final_safety_check"
            )
            result.memory = memory
            if event is not None:
                truncations.append(event)
        retained_tokens = self.counter.count(result.memory)
        if not result.memory and strategy != "no_context":
            raise RuntimeError("最终记忆为空")
        over_limit_occurred = bool(truncations) or bool(
            result.metadata.get("initial_over_limit", False)
        )
        result.metadata.update(
            {
                "schema_version": "d2.memory.v1",
                "context_id": request.context_id,
                "goal_id": request.goal_id,
                "strategy": strategy,
                "repeat": repeat,
                "seed": seed,
                **budget.to_dict(),
                "budget_tokens": budget.limit_tokens,
                "retained_tokens": retained_tokens,
                "budget_utilization": retained_tokens / budget.limit_tokens
                if budget.limit_tokens
                else 0.0,
                "within_budget": retained_tokens <= budget.limit_tokens,
                "over_limit_occurred": over_limit_occurred,
                "prompt_version": summary_versions.effective_version(strategy, self.config.prompt_version),
                "sampling": dict(self.config.sampling),
                "compressor_inputs": ["context", "goal"],
                "source_sha256": hashlib.sha256(request.context.encode("utf-8")).hexdigest(),
                "memory_sha256": hashlib.sha256(result.memory.encode("utf-8")).hexdigest(),
            }
        )
        return result.to_dict()

    def run_request(self, request: MemoryRequest) -> List[Dict[str, Any]]:
        return [
            self.build(request, ratio, strategy, repeat)
            for ratio, strategy, repeat in self.plan(request)
        ]
