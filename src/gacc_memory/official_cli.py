"""使用官方 GACC-Bench Reader/Judge 运行四种 d.2 记忆策略。"""

import argparse
import json
import os
from pathlib import Path
from typing import Optional, Tuple

from .llm import DEFAULT_BASE_URL, OpenCodeClient
from .official import OfficialClient, OfficialD2Experiment, load_official
from .runner import ExperimentConfig
from .strategies import (
    DEFAULT_BM25_B,
    DEFAULT_SHORTLIST_TOKEN_LIMIT,
    STRATEGIES,
    SUMMARY_STRATEGIES,
)
from .summary_versions import VERSIONS

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _load_env(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        os.environ.setdefault(key.strip(), value)


def _percentages(value: str) -> Tuple[float, ...]:
    try:
        ratios = tuple(float(part.strip()) / 100 for part in value.split(",") if part.strip())
    except ValueError as exc:
        raise argparse.ArgumentTypeError("预算必须是逗号分隔的百分数") from exc
    if not ratios or any(not 0 < ratio <= 1 for ratio in ratios):
        raise argparse.ArgumentTypeError("预算必须位于 (0, 100] 区间")
    if len(set(ratios)) != len(ratios):
        raise argparse.ArgumentTypeError("预算不能重复")
    return ratios


def _boolean(value: str) -> bool:
    normalized = value.lower()
    if normalized in {"true", "1", "yes"}:
        return True
    if normalized in {"false", "0", "no"}:
        return False
    raise argparse.ArgumentTypeError("必须为 true 或 false")


def _thinking_from_env() -> Optional[bool]:
    """GACC_ENABLE_THINKING：false/0→False，true/1→True，未设→None（不注入）。"""
    raw = os.environ.get("GACC_ENABLE_THINKING")
    if raw is None or not raw.strip():
        return None
    normalized = raw.strip().lower()
    if normalized in ("false", "0"):
        return False
    if normalized in ("true", "1"):
        return True
    raise ValueError("GACC_ENABLE_THINKING 必须为 true/false/0/1")


def _env_sources(process_keys: set) -> dict:
    """标注各配置键生效来源：进程环境变量覆盖 / .env / 默认。

    _load_env 为 setdefault 语义：shell 残留 export 会覆盖 .env，此回显用于发现该情况。
    """
    keys = (
        "OPENCODE_API_KEY", "OPENCODE_BASE_URL", "OPENCODE_MODEL",
        "GACC_MODEL", "GACC_READER_MODEL", "GACC_JUDGE_MODEL",
        "GACC_READER_URL", "GACC_JUDGE_URL",
        "GACC_READER_API_KEY", "GACC_JUDGE_API_KEY", "GACC_ENABLE_THINKING",
    )
    sources = {}
    for key in keys:
        if key in process_keys:
            sources[key] = "进程环境变量覆盖"
        elif key in os.environ:
            sources[key] = ".env"
        else:
            sources[key] = "默认"
    return sources


def _strategies(value: str) -> Tuple[str, ...]:
    selected = tuple(part.strip() for part in value.split(",") if part.strip())
    unknown = set(selected) - set(STRATEGIES)
    if not selected or unknown or len(set(selected)) != len(selected):
        raise argparse.ArgumentTypeError("策略为空、重复或包含未知值: {}".format(sorted(unknown)))
    return selected


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official-root", type=Path, default=PROJECT_ROOT / "GACC-Bench")
    parser.add_argument("--input", type=Path, default=PROJECT_ROOT / "GACC-Bench/data/GACC-Bench-testmini.jsonl")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "runs/d2_official")
    parser.add_argument("--limit", type=int, default=0, help="前 N 个目标；0 表示全部 testmini")
    parser.add_argument("--budgets", type=_percentages, default=(0.05, 0.10))
    parser.add_argument("--strategies", type=_strategies, default=STRATEGIES)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--base-seed", type=int, default=2026)
    parser.add_argument("--chunk-size", type=int, default=256)
    parser.add_argument("--selection-version", choices=("v1", "v2", "v3"), default="v3",
                        help="relevant_chunks 选择策略版本：v1 冻结 IDF 基线 / v2 确定性 BM25 / v3 LLM 精排")
    parser.add_argument("--summary-version", choices=("v1", "v2"), default="v1",
                        help="摘要提示词版本：v1 冻结基线 / v2 free=优先级证据重建、structured=draft.md 四节规则布局（默认 v1）")
    parser.add_argument("--bm25-b", type=float, default=DEFAULT_BM25_B,
                        help="BM25 长度归一参数 b（v2/v3 打分，[0, 1]）")
    parser.add_argument("--shortlist-token-limit", type=int, default=DEFAULT_SHORTLIST_TOKEN_LIMIT,
                        help="v3 送入 LLM 精排的候选总 token 上限")
    parser.add_argument("--stage", choices=("compression", "all"), default="all")
    parser.add_argument("--include-full-context", type=_boolean, default=False, metavar="true|false")
    parser.add_argument("--include-no-context", type=_boolean, default=False, metavar="true|false",
                        help="同时评测空记忆 baseline 参照条件（0 次压缩调用）")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--qps", type=float, default=2.0)
    parser.add_argument("--max-attempts", type=int, default=4)
    parser.add_argument("--compressor-model", default=os.environ.get("GACC_MODEL", os.environ.get("OPENCODE_MODEL", "deepseek-v4.1-flash")))
    parser.add_argument("--reader-model", default=os.environ.get("GACC_READER_MODEL", "deepseek-v4.1-flash"))
    parser.add_argument("--judge-model", default=os.environ.get("GACC_JUDGE_MODEL", "deepseek-v4.1-flash"))
    parser.add_argument("--compressor-url", default=os.environ.get("OPENCODE_BASE_URL", DEFAULT_BASE_URL))
    parser.add_argument("--reader-url", default=os.environ.get("GACC_READER_URL", os.environ.get("OPENCODE_BASE_URL", DEFAULT_BASE_URL)))
    parser.add_argument("--judge-url", default=os.environ.get("GACC_JUDGE_URL", os.environ.get("OPENCODE_BASE_URL", DEFAULT_BASE_URL)))
    parser.add_argument("--dry-run", action="store_true")
    return parser


def _client(
    model: str, url: str, key: str, qps: float, attempts: int, audit_path: Path,
    enable_thinking: Optional[bool] = None,
) -> OfficialClient:
    client = OpenCodeClient(
        api_key=key,
        model=model,
        base_url=url,
        max_attempts=attempts,
        temperature=0.0,
        enable_thinking=enable_thinking,
    )
    return OfficialClient(client, qps=qps, audit_path=audit_path)


def main(argv: Optional[list] = None) -> int:
    # 先快照进程环境变量键，再加载 .env（setdefault），用于 plan 来源标注。
    process_env_keys = set(os.environ)
    _load_env(PROJECT_ROOT / ".env")
    _load_env(Path.cwd() / ".env")
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        enable_thinking = _thinking_from_env()
    except ValueError as exc:
        parser.error(str(exc))
    if args.limit < 0 or args.repeats < 1 or args.workers < 1 or args.qps < 0:
        parser.error("limit、repeats、workers 或 qps 无效")
    if not 0 <= args.bm25_b <= 1:
        parser.error("--bm25-b 必须位于 [0, 1]")
    if args.shortlist_token_limit < 1:
        parser.error("--shortlist-token-limit 必须至少为 1")
    official = load_official(args.official_root)
    bundles = official.load(args.input.resolve(), args.limit or None)
    config = ExperimentConfig(
        budgets=args.budgets,
        strategies=args.strategies,
        repeats=args.repeats,
        base_seed=args.base_seed,
        max_chunk_tokens=args.chunk_size,
        include_full_context=args.include_full_context,
        include_no_context=args.include_no_context,
        selection_version=args.selection_version,
        bm25_b=args.bm25_b,
        shortlist_token_limit=args.shortlist_token_limit,
        prompt_version=VERSIONS[args.summary_version],
    )
    question_count = sum(len(bundle["questions"]) for bundle in bundles)
    summary_count = sum(strategy in SUMMARY_STRATEGIES for strategy in args.strategies)
    # v3：relevant_chunks 每 goal 1 次选块精排调用（run 级缓存：同 goal 跨预算、
    # 跨 repeat 共享，预估不乘 repeats；多 repeat 只测 reader/judge 方差）。
    # v1/v2 为确定性路径，0 次压缩 LLM 调用。
    selection_count = sum(
        strategy == "relevant_chunks" and args.selection_version == "v3"
        for strategy in args.strategies
    )
    selection_calls = len(bundles) * selection_count
    summary_calls = len(bundles) * len(args.budgets) * summary_count * args.repeats
    condition_count = len(args.strategies) * len(args.budgets)
    if args.stage == "all" and args.include_full_context:
        condition_count += 1
    if args.stage == "all" and args.include_no_context:
        condition_count += 1
    plan = {
        "official_root": str(args.official_root.resolve()),
        "input": str(args.input.resolve()),
        "contexts": len({bundle["context_id"] for bundle in bundles}),
        "goals": len(bundles),
        "questions": question_count,
        "budgets": [official.percent(ratio) for ratio in args.budgets],
        "strategies": list(args.strategies),
        "selection_version": args.selection_version,
        "bm25_b": args.bm25_b,
        "shortlist_token_limit": args.shortlist_token_limit,
        "repeats": args.repeats,
        "stage": args.stage,
        "include_full_context": args.include_full_context,
        "include_no_context": args.include_no_context,
        "memory_artifacts": len(bundles) * len(args.budgets) * len(args.strategies) * args.repeats,
        "initial_summary_llm_calls": summary_calls,
        "selection_llm_calls_estimate": selection_calls,
        "compressor_calls_estimate": summary_calls + selection_calls,
        "compressor_calls_note": "预估不含摘要超长重写与重试增量；仅 selection_version=v3 时 relevant_chunks 每 goal 仅 1 次精排调用（v1/v2 为 0），精排结果跨 repeat 共享（run 级缓存），多 repeat 只测 reader/judge 方差；解析失败/调用失败时回退 BM25 不额外调用",
        "reader_calls": question_count * condition_count * args.repeats if args.stage == "all" else 0,
        "judge_calls": question_count * condition_count * args.repeats if args.stage == "all" else 0,
        "compressor_model": args.compressor_model,
        "reader_model": args.reader_model if args.stage == "all" else None,
        "judge_model": args.judge_model if args.stage == "all" else None,
        "compressor_url": args.compressor_url,
        "reader_url": args.reader_url,
        "judge_url": args.judge_url,
        "enable_thinking": enable_thinking,
        "config_sources": _env_sources(process_env_keys),
        "output": str(args.output.resolve()),
    }
    # 仅当策略含 free_summary 时新增键，保持既有（不含 free_summary 的）plan 键不变。
    if "free_summary" in args.strategies:
        plan["free_summary_version"] = args.summary_version
    # 同理：仅当策略含 structured_summary 时回显其版本开关。
    if "structured_summary" in args.strategies:
        plan["structured_summary_version"] = args.summary_version
    print(json.dumps(plan, ensure_ascii=False, indent=2), flush=True)
    if args.dry_run:
        return 0

    key = os.environ.get("OPENCODE_API_KEY", "")
    if not key:
        parser.error("缺少 OPENCODE_API_KEY；请在 code/.env 中配置")
    output = args.output.resolve()
    compressor = None
    needs_compressor = bool(set(args.strategies) & set(SUMMARY_STRATEGIES)) or (
        "relevant_chunks" in args.strategies and args.selection_version == "v3"
    )
    if needs_compressor:
        compressor = _client(
            args.compressor_model, args.compressor_url, key, args.qps,
            args.max_attempts, output / "api_calls/compressor.jsonl",
            enable_thinking=enable_thinking,
        )
    reader = judge = None
    if args.stage == "all":
        reader = _client(
            args.reader_model, args.reader_url,
            os.environ.get("GACC_READER_API_KEY", key), args.qps,
            args.max_attempts, output / "api_calls/reader.jsonl",
            enable_thinking=enable_thinking,
        )
        judge = _client(
            args.judge_model, args.judge_url,
            os.environ.get("GACC_JUDGE_API_KEY", key), args.qps,
            args.max_attempts, output / "api_calls/judge.jsonl",
            enable_thinking=enable_thinking,
        )
    experiment = OfficialD2Experiment(
        official=official,
        official_root=args.official_root,
        bundles=bundles,
        output=output,
        input_path=args.input,
        config=config,
        compressor_model=args.compressor_model,
        reader_model=args.reader_model,
        judge_model=args.judge_model,
        compressor=compressor,
        reader=reader,
        judge=judge,
        workers=args.workers,
    )
    summary = experiment.run(stage=args.stage)
    print(json.dumps({
        "status": "ok",
        "summary": str(output / "reports/summary.json"),
        "completed_repeats": summary["completed_repeats"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
