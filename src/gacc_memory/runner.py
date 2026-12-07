"""统一实验计划、稳定随机种子和最终预算校验。"""

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, Iterator, List, Optional, Tuple

from .models import MemoryRequest
from .prompts import PROMPT_VERSION
from .strategies import STRATEGIES, MemoryStrategies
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
    prompt_version: str = PROMPT_VERSION
    sampling: Dict[str, Any] = field(default_factory=lambda: {"temperature": 0.0})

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

    def build(
        self, request: MemoryRequest, ratio: float, strategy: str, repeat: int
    ) -> Dict[str, Any]:
        if strategy != "full_context" and (
            ratio not in self.config.budgets or strategy not in self.config.strategies
        ):
            raise ValueError("请求的条件不在冻结实验计划中")
        if strategy == "full_context":
            ratio = 1.0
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
        if not result.memory:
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
                "budget_utilization": retained_tokens / budget.limit_tokens,
                "within_budget": retained_tokens <= budget.limit_tokens,
                "over_limit_occurred": over_limit_occurred,
                "prompt_version": self.config.prompt_version,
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
