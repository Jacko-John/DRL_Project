"""使用官方 GACC-Bench Reader/Judge 运行四种 d.2 记忆策略。"""

import argparse
import json
import os
from pathlib import Path
from typing import Optional, Tuple

from .llm import DEFAULT_BASE_URL, OpenCodeClient
from .official import OfficialClient, OfficialD2Experiment, load_official
from .runner import ExperimentConfig
from .strategies import STRATEGIES, SUMMARY_STRATEGIES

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
    parser.add_argument("--stage", choices=("compression", "all"), default="all")
    parser.add_argument("--include-full-context", type=_boolean, default=False, metavar="true|false")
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


def _client(model: str, url: str, key: str, qps: float, attempts: int, audit_path: Path) -> OfficialClient:
    client = OpenCodeClient(
        api_key=key,
        model=model,
        base_url=url,
        max_attempts=attempts,
        temperature=0.0,
    )
    return OfficialClient(client, qps=qps, audit_path=audit_path)


def main(argv: Optional[list] = None) -> int:
    _load_env(PROJECT_ROOT / ".env")
    _load_env(Path.cwd() / ".env")
    parser = _parser()
    args = parser.parse_args(argv)
    if args.limit < 0 or args.repeats < 1 or args.workers < 1 or args.qps < 0:
        parser.error("limit、repeats、workers 或 qps 无效")
    official = load_official(args.official_root)
    bundles = official.load(args.input.resolve(), args.limit or None)
    config = ExperimentConfig(
        budgets=args.budgets,
        strategies=args.strategies,
        repeats=args.repeats,
        base_seed=args.base_seed,
        max_chunk_tokens=args.chunk_size,
        include_full_context=args.include_full_context,
    )
    question_count = sum(len(bundle["questions"]) for bundle in bundles)
    summary_count = sum(strategy in SUMMARY_STRATEGIES for strategy in args.strategies)
    condition_count = len(args.strategies) * len(args.budgets)
    if args.stage == "all" and args.include_full_context:
        condition_count += 1
    plan = {
        "official_root": str(args.official_root.resolve()),
        "input": str(args.input.resolve()),
        "contexts": len({bundle["context_id"] for bundle in bundles}),
        "goals": len(bundles),
        "questions": question_count,
        "budgets": [official.percent(ratio) for ratio in args.budgets],
        "strategies": list(args.strategies),
        "repeats": args.repeats,
        "stage": args.stage,
        "include_full_context": args.include_full_context,
        "memory_artifacts": len(bundles) * len(args.budgets) * len(args.strategies) * args.repeats,
        "initial_summary_llm_calls": len(bundles) * len(args.budgets) * summary_count * args.repeats,
        "reader_calls": question_count * condition_count * args.repeats if args.stage == "all" else 0,
        "judge_calls": question_count * condition_count * args.repeats if args.stage == "all" else 0,
        "compressor_model": args.compressor_model,
        "reader_model": args.reader_model if args.stage == "all" else None,
        "judge_model": args.judge_model if args.stage == "all" else None,
        "output": str(args.output.resolve()),
    }
    print(json.dumps(plan, ensure_ascii=False, indent=2), flush=True)
    if args.dry_run:
        return 0

    key = os.environ.get("OPENCODE_API_KEY", "")
    if not key:
        parser.error("缺少 OPENCODE_API_KEY；请在 code/.env 中配置")
    output = args.output.resolve()
    compressor = None
    if set(args.strategies) & set(SUMMARY_STRATEGIES):
        compressor = _client(
            args.compressor_model, args.compressor_url, key, args.qps,
            args.max_attempts, output / "api_calls/compressor.jsonl",
        )
    reader = judge = None
    if args.stage == "all":
        reader = _client(
            args.reader_model, args.reader_url,
            os.environ.get("GACC_READER_API_KEY", key), args.qps,
            args.max_attempts, output / "api_calls/reader.jsonl",
        )
        judge = _client(
            args.judge_model, args.judge_url,
            os.environ.get("GACC_JUDGE_API_KEY", key), args.qps,
            args.max_attempts, output / "api_calls/judge.jsonl",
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
