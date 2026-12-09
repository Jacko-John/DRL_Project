"""将四种 d.2 记忆策略接入未修改的官方 GACC-Bench 评测器。"""

import hashlib
import importlib.util
import json
import threading
import time
from pathlib import Path
from types import ModuleType
from typing import Any, Dict, List, Optional

from .models import MemoryRequest
from .runner import ExperimentConfig, MemoryExperiment
from .strategies import SUMMARY_STRATEGIES


def load_official(root: Path) -> ModuleType:
    """按文件路径载入官方 evaluate.py，不要求修改其导入路径。"""
    path = root.resolve() / "evaluate.py"
    if not path.exists():
        raise ValueError("官方仓库缺少 evaluate.py: {}".format(path))
    spec = importlib.util.spec_from_file_location("gacc_official_evaluate", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("无法载入官方评测器")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.RATIOS = tuple(module.RATIOS)
    return module


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def mapping_sha256(value: Dict[str, Any]) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class OfficialClient:
    """为官方 Reader/Judge 提供 chat 接口，并补充限流和调用审计。"""

    def __init__(self, client: Any, qps: float = 0, audit_path: Optional[Path] = None) -> None:
        if qps < 0:
            raise ValueError("qps 不能为负数")
        self.client = client
        self.interval = 1 / qps if qps else 0
        self.audit_path = audit_path
        self._slot_lock = threading.Lock()
        self._audit_lock = threading.Lock()
        self._next_request = 0.0

    def _slot(self) -> None:
        with self._slot_lock:
            now = time.monotonic()
            wait = max(0.0, self._next_request - now)
            self._next_request = max(now, self._next_request) + self.interval
        if wait:
            time.sleep(wait)

    def _invoke(self, system_prompt: str, user_prompt: str) -> Any:
        self._slot()
        return self.client.complete(system_prompt, user_prompt)

    def complete(self, system_prompt: str, user_prompt: str) -> Any:
        """压缩类调用（摘要/选块精排）统一在此审计到 api_calls/*.jsonl。"""
        started = time.monotonic()
        prompt_hash = hashlib.sha256(
            (system_prompt + "\0" + user_prompt).encode("utf-8")
        ).hexdigest()
        try:
            result = self._invoke(system_prompt, user_prompt)
        except Exception as exc:
            self._audit({
                "status": "failed", "model": self.client.model, "prompt_sha256": prompt_hash,
                "latency_seconds": time.monotonic() - started, "error": str(exc),
                "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            })
            raise
        self._audit({
            "status": "ok", "model": result.model, "response_id": result.response_id,
            "prompt_sha256": prompt_hash, "latency_seconds": result.latency_seconds,
            "api_usage": result.usage, "cost_usd": result.cost_usd,
            "output_text_sha256": hashlib.sha256(result.text.encode("utf-8")).hexdigest(),
            "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        })
        return result

    def _audit(self, value: Dict[str, Any]) -> None:
        if self.audit_path is None:
            return
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(value, ensure_ascii=False) + "\n"
        with self._audit_lock:
            with self.audit_path.open("a", encoding="utf-8") as stream:
                stream.write(line)

    def chat(self, model: str, prompt: str) -> str:
        if model != self.client.model:
            raise ValueError("官方评测请求的模型与客户端冻结模型不一致")
        started = time.monotonic()
        prompt_hash = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
        try:
            result = self._invoke("", prompt)
        except Exception as exc:
            self._audit({
                "status": "failed", "model": model, "prompt_sha256": prompt_hash,
                "latency_seconds": time.monotonic() - started, "error": str(exc),
                "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            })
            raise
        self._audit({
            "status": "ok", "model": result.model, "response_id": result.response_id,
            "prompt_sha256": prompt_hash, "latency_seconds": result.latency_seconds,
            "api_usage": result.usage, "cost_usd": result.cost_usd,
            "output_text_sha256": hashlib.sha256(result.text.encode("utf-8")).hexdigest(),
            "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        })
        return result.text


class OfficialD2Experiment:
    """每个策略和 repeat 使用独立官方产物树，避免多策略互相覆盖。"""

    def __init__(
        self,
        official: ModuleType,
        official_root: Path,
        bundles: List[Dict[str, Any]],
        output: Path,
        input_path: Path,
        config: ExperimentConfig,
        compressor_model: str,
        reader_model: str,
        judge_model: str,
        compressor: Optional[OfficialClient],
        reader: Optional[OfficialClient],
        judge: Optional[OfficialClient],
        workers: int,
    ) -> None:
        if workers < 1:
            raise ValueError("workers 必须至少为 1")
        self.official = official
        self.official_root = official_root.resolve()
        self.bundles = bundles
        self.output = output.resolve()
        self.input_path = input_path.resolve()
        self.config = config
        self.compressor_model = compressor_model
        self.reader_model = reader_model
        self.judge_model = judge_model
        self.compressor = compressor
        self.reader = reader
        self.judge = judge
        self.workers = workers
        self.official.RATIOS = config.budgets
        self.memory_experiment = MemoryExperiment(
            llm_client=compressor,
            config=config,
        )
        source_files = ["evaluate.py", "prompts/compression.txt", "prompts/reader.txt", "prompts/judge.txt"]
        self.manifest: Dict[str, Any] = {
            "schema_version": "d2.official_run.v1",
            "input": str(self.input_path),
            "input_sha256": file_sha256(self.input_path),
            "contexts": len({bundle["context_id"] for bundle in bundles}),
            "goals": len(bundles),
            "questions": sum(len(bundle["questions"]) for bundle in bundles),
            "config": config.to_dict(),
            "compressor_model": compressor_model,
            "reader_model": reader_model,
            "judge_model": judge_model,
            "official_source_sha256": {
                name: file_sha256(self.official_root / name) for name in source_files
            },
        }
        self.manifest = json.loads(json.dumps(self.manifest, ensure_ascii=False))
        self.run_fingerprint = mapping_sha256(self.manifest)

    def _prepare(self) -> None:
        path = self.output / "run_manifest.json"
        if path.exists():
            existing = self.official.read(path)
            if existing != self.manifest:
                raise ValueError("输出目录属于另一份配置；请使用新的 --output，避免复用不兼容产物")
        else:
            self.official.write(path, self.manifest)

    def _memory(self, bundle: Dict[str, Any], ratio: float, strategy: str, repeat: int, root: Path) -> Path:
        official = self.official
        path = official.memory_path(root, ratio, bundle)
        if path.exists():
            try:
                old = official.read(path)
                if (
                    old.get("status") == "ok"
                    and old.get("model") == self.compressor_model
                    and old.get("run_fingerprint") == self.run_fingerprint
                    and old.get("strategy") == strategy
                    and old.get("repeat") == repeat
                ):
                    return path
            except Exception:
                pass
        request = MemoryRequest.from_gacc_record(bundle)
        meta = {
            "type": "memory", "model": self.compressor_model,
            "context_id": bundle["context_id"], "goal_id": bundle["goal_id"],
            "ratio": ratio, "strategy": strategy, "repeat": repeat,
            "run_fingerprint": self.run_fingerprint,
        }
        try:
            result = self.memory_experiment.build(request, ratio, strategy, repeat)
            generated_tokens = result.get("initial_output_tokens", result["retained_tokens"])
            value = {
                **result, **meta, "generated_tokens": generated_tokens,
                "truncated": bool(result.get("truncations")),
                "finished_at": official.stamp(),
            }
        except Exception as exc:
            value = official.failure("compression", meta, exc)
        official.write(path, value)
        return path

    def _strategy(self, strategy: str, repeat: int, root: Path, evaluate: bool) -> Dict[str, Any]:
        official = self.official
        memories = [(bundle, ratio) for bundle in self.bundles for ratio in self.config.budgets]
        official.parallel(
            memories,
            lambda item: self._memory(item[0], item[1], strategy, repeat, root),
            self.workers,
            "{}:compression:r{}".format(strategy, repeat),
        )
        if evaluate:
            if self.reader is None or self.judge is None:
                raise RuntimeError("完整评测需要 Reader 和 Judge 客户端")
            answers = []
            for ratio in self.config.budgets:
                condition = "{}%".format(official.percent(ratio))
                answers.extend(
                    (bundle, question, condition, ratio)
                    for bundle in self.bundles for question in bundle["questions"]
                )
            official.parallel(
                answers,
                lambda item: official.answer(self.reader, self.reader_model, *item, root),
                self.workers,
                "{}:reader:r{}".format(strategy, repeat),
            )
            official.parallel(
                answers,
                lambda item: official.judge(self.judge, self.judge_model, *item, root),
                self.workers,
                "{}:judge:r{}".format(strategy, repeat),
            )
        metadata = {
            **self.manifest,
            "strategy": strategy,
            "repeat": repeat,
            "run_fingerprint": self.run_fingerprint,
            "stage": "all" if evaluate else "compression",
            "denominator": "all_planned_cases",
            "prompt_sha256": {
                name: file_sha256(self.official_root / "prompts" / name)
                for name in ("reader.txt", "judge.txt")
            },
        }
        if evaluate:
            return official.report(root, self.bundles, metadata, False)
        output = {
            **metadata,
            "conditions": {},
            "compression_usage": official.compression_usage(root, self.bundles),
        }
        official.write(root / "reports/compression.json", output)
        return output

    def _full_context(self, repeat: int, root: Path) -> Dict[str, Any]:
        official = self.official
        if self.reader is None or self.judge is None:
            raise RuntimeError("完整上下文评测需要 Reader 和 Judge 客户端")
        items = [
            (bundle, question, "full_context", None)
            for bundle in self.bundles for question in bundle["questions"]
        ]
        official.parallel(
            items,
            lambda item: official.answer(self.reader, self.reader_model, *item, root),
            self.workers,
            "full_context:reader:r{}".format(repeat),
        )
        official.parallel(
            items,
            lambda item: official.judge(self.judge, self.judge_model, *item, root),
            self.workers,
            "full_context:judge:r{}".format(repeat),
        )
        rows = official.results(root, self.bundles, "full_context")
        conditions = {
            "full_context": {
                "benchmarks": {
                    name: official.summarize([
                        (result, bundle) for result, bundle in rows
                        if official.dataset(bundle["dataset"]) == name
                    ])
                    for name in official.DATASETS
                },
                "overall": official.summarize(rows),
            }
        }
        output = {
            **self.manifest, "repeat": repeat, "run_fingerprint": self.run_fingerprint,
            "conditions": conditions, "compression_usage": {},
        }
        official.write(root / "reports/metrics.json", output)
        official.write_jsonl(
            root / "reports/results.jsonl",
            [
                {**bundle, "compression_usage": {}, "evaluation": {
                    "full_context": official.goal_result(root, bundle, "full_context")
                }}
                for bundle in self.bundles
            ],
        )
        return output

    def _no_context(self, repeat: int, root: Path) -> Dict[str, Any]:
        """baseline 参照条件：空记忆（0 次压缩 LLM 调用）+ 官方 Reader/Judge。

        记忆产物写入独立 no_context 产物树的 memories/0%（ratio=0.0），
        与压缩策略的产物树/summary 键名互不冲突；官方 answer 读到
        status=ok 且 memory=\"\" 时以空上下文正常答题。
        """

        official = self.official
        if self.reader is None or self.judge is None:
            raise RuntimeError("空记忆基线评测需要 Reader 和 Judge 客户端")
        official.parallel(
            self.bundles,
            lambda bundle: self._memory(bundle, 0.0, "no_context", repeat, root),
            self.workers,
            "no_context:compression:r{}".format(repeat),
        )
        items = [
            (bundle, question, "no_context", 0.0)
            for bundle in self.bundles for question in bundle["questions"]
        ]
        official.parallel(
            items,
            lambda item: official.answer(self.reader, self.reader_model, *item, root),
            self.workers,
            "no_context:reader:r{}".format(repeat),
        )
        official.parallel(
            items,
            lambda item: official.judge(self.judge, self.judge_model, *item, root),
            self.workers,
            "no_context:judge:r{}".format(repeat),
        )
        rows = official.results(root, self.bundles, "no_context")
        conditions = {
            "no_context": {
                "benchmarks": {
                    name: official.summarize([
                        (result, bundle) for result, bundle in rows
                        if official.dataset(bundle["dataset"]) == name
                    ])
                    for name in official.DATASETS
                },
                "overall": official.summarize(rows),
            }
        }
        output = {
            **self.manifest, "repeat": repeat, "run_fingerprint": self.run_fingerprint,
            "conditions": conditions, "compression_usage": {},
        }
        official.write(root / "reports/metrics.json", output)
        official.write_jsonl(
            root / "reports/results.jsonl",
            [
                {**bundle, "compression_usage": {}, "evaluation": {
                    "no_context": official.goal_result(root, bundle, "no_context")
                }}
                for bundle in self.bundles
            ],
        )
        return output

    @staticmethod
    def _mean(values: List[Optional[float]]) -> Optional[float]:
        valid = [value for value in values if value is not None]
        return sum(valid) / len(valid) if valid else None

    def _summary(self, repeats: List[Dict[str, Any]]) -> Dict[str, Any]:
        conditions: Dict[str, Any] = {}
        for repeat in repeats:
            for strategy, report in repeat["strategies"].items():
                for budget, metrics in report["conditions"].items():
                    key = "{}@{}".format(strategy, budget)
                    entry = conditions.setdefault(key, {"observations": []})
                    overall = metrics["overall"]
                    entry["observations"].append({
                        "repeat": repeat["repeat"],
                        "micro_accuracy": overall["micro_accuracy"],
                        "macro_accuracy": overall["macro_accuracy"],
                        "questions": overall["questions"],
                        "goals": overall["goals"],
                    })
            for reference in ("full_context", "no_context"):
                if repeat.get(reference) is not None:
                    overall = repeat[reference]["conditions"][reference]["overall"]
                    conditions.setdefault(reference, {"observations": []})["observations"].append({
                        "repeat": repeat["repeat"],
                        "micro_accuracy": overall["micro_accuracy"],
                        "macro_accuracy": overall["macro_accuracy"],
                        "questions": overall["questions"],
                        "goals": overall["goals"],
                    })
        for entry in conditions.values():
            observations = entry["observations"]
            entry["mean_micro_accuracy"] = self._mean([row["micro_accuracy"] for row in observations])
            entry["mean_macro_accuracy"] = self._mean([row["macro_accuracy"] for row in observations])
        return {
            "schema_version": "d2.official_summary.v1",
            "run_fingerprint": self.run_fingerprint,
            "planned_repeats": self.config.repeats,
            "completed_repeats": len(repeats),
            "conditions": conditions,
        }

    def run(self, stage: str = "all") -> Dict[str, Any]:
        if stage not in {"all", "compression"}:
            raise ValueError("stage 必须为 all 或 compression")
        self._prepare()
        repeats = []
        for repeat in range(self.config.repeats):
            repeat_root = self.output / "repeat_{:03d}".format(repeat)
            strategies = {}
            for strategy in self.config.strategies:
                root = repeat_root / strategy
                report = self._strategy(strategy, repeat, root, evaluate=stage == "all")
                strategies[strategy] = report
                self.official.print_summary(report)
            full = None
            if stage == "all" and self.config.include_full_context:
                full = self._full_context(repeat, repeat_root / "full_context")
            no_context = None
            if stage == "all" and self.config.include_no_context:
                no_context = self._no_context(repeat, repeat_root / "no_context")
            repeats.append({
                "repeat": repeat, "strategies": strategies,
                "full_context": full, "no_context": no_context,
            })
        summary = self._summary(repeats)
        summary["stage"] = stage
        self.official.write(self.output / "reports/summary.json", summary)
        return summary
