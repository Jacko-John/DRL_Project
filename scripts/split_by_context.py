"""按 context_id 分组重切 testmini，消除 context 级泄漏。

从 62 个唯一 context 中按 dataset 分层抽取 12 个（连带其全部 goal）作为
validation_new.jsonl，其余 50 个 context 的全部行作为 test_new.jsonl。
seed=42，可复现；输出行保持 testmini 原始顺序。

用法: uv run python scripts/split_by_context.py
"""

import json
import random
from collections import defaultdict
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "GACC-Bench" / "data"
SEED = 42
N_VAL_CONTEXTS = 12

# 各 dataset 的 context 总数（共 62）:
# LEval 16, MeetingBank 14, LongCodeBench 11, HELMET 7, Loong 6, SWE-agent 6, LongBench-v2 2
# 按比例分配 12 个名额（最大余数法）: 3, 3, 2, 1, 1, 1, 1
QUOTA = {
    "LEval": 3,
    "MeetingBank": 3,
    "LongCodeBench": 2,
    "HELMET": 1,
    "Loong": 1,
    "SWE-agent": 1,
    "LongBench-v2": 1,
}


def main() -> None:
    # 只按 \n 切分；splitlines() 会误切 JSON 字符串内的 Unicode 行边界字符
    lines = (DATA / "GACC-Bench-testmini.jsonl").read_text().split("\n")
    records = [json.loads(l) for l in lines if l.strip()]

    ctx_ds = {}
    for x in records:
        cid = x["context_id"]
        if cid in ctx_ds and ctx_ds[cid] != x["dataset"]:
            raise ValueError(f"context {cid} 跨 dataset，分层假设不成立")
        ctx_ds[cid] = x["dataset"]

    by_ds = defaultdict(list)
    for cid, ds in ctx_ds.items():
        by_ds[ds].append(cid)

    rng = random.Random(SEED)
    val_ctx = set()
    for ds in sorted(by_ds):
        pool = sorted(by_ds[ds])
        k = QUOTA[ds]
        if k > len(pool):
            raise ValueError(f"{ds} 名额 {k} 超过可用 context 数 {len(pool)}")
        val_ctx.update(rng.sample(pool, k))

    assert len(val_ctx) == N_VAL_CONTEXTS

    # 按原始行序输出；原始行文本原样保留，保证与 testmini 逐字节一致
    val_lines, test_lines = [], []
    for line in lines:
        if not line.strip():
            continue
        cid = json.loads(line)["context_id"]
        (val_lines if cid in val_ctx else test_lines).append(line)

    (DATA / "validation_new.jsonl").write_text("\n".join(val_lines) + "\n")
    (DATA / "test_new.jsonl").write_text("\n".join(test_lines) + "\n")

    print("validation contexts (12):")
    for cid in sorted(val_ctx):
        print(f"  {ctx_ds[cid]:<14} {cid}")
    print(f"validation_new: {len(val_lines)} 行, test_new: {len(test_lines)} 行")


if __name__ == "__main__":
    main()