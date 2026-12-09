"""free/structured summary v1/v2 与参照条件的离线管线测试（假 HTTP + 字节级 tiktoken，不依赖网络）。

移植自 DRL_Project/tests/test_summary_pipeline.py 的适用用例；
依赖 seed/same_source/流式/manifest 模板审计键的用例不移植。
本地扩展：structured v2 不再回落 v1；新增 no_context 参照条件用例。
"""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import tiktoken

from gacc_memory import official_cli, prompts, summary_versions
from gacc_memory.runner import ExperimentConfig

FREE = ["--strategies", "free_summary"]
COMPRESS = ["--stage", "compression"]

# 冻结基准：DRL runs/free_summary_goal_validation_v1_v2/study.json
FROZEN_DIGESTS = {
    "v1": {
        "initial": "bba30d4df1eef488b54c1fc386d24e1cb668ef6f256e46721718cf16b9b89769",
        "rewrite": "290e73c654e015132f9c281cc50ca84fc27288e6dc0708fe05d9dd6981a233b4",
    },
    "v2": {
        "initial": "840fc8607d0bb08eeedb3c3c34b2f7a1269e81c0441e920e057d9e371a77b2dd",
        "rewrite": "ffec1dbc9dd11caa7d55bc820c00666c18cf244d70753643115a883bf3fa0637",
    },
}

# 冻结基准：structured v1（prompts.py 四标题格式段，逐字节不变）。
STRUCTURED_V1_DIGESTS = {
    "initial": "2ddc80cd631147e91c44a5443b45015b439cf764af7e86490b217b08d2683add",
    "rewrite": "e4189e9fbeab32c6789d88b7a2935bf2dd7b806631636c9ad4210649cba652ff",
}
# 本地扩展：structured v2（draft.md 格式段）的首次固定指纹。
STRUCTURED_V2_DIGESTS = {
    "initial": "354c518833f46513e2191a15c0545012584aba35c480ed7515c8304ed4fd61f9",
    "rewrite": "f59ca10519a61a31c945eb917d2df13c57708cea66a3bd4b32b58c6f2a1cfbdc",
}


def ordinary_reply(payload):
    message = payload["messages"][-1]["content"]
    if "<GROUND_TRUTH>" in message:
        return '{"grade":"CORRECT"}', "stop"
    return "Rain.", "stop"


class SummaryVersionUnitTests(unittest.TestCase):
    def test_template_digests_match_frozen_baseline(self):
        for version, expected in FROZEN_DIGESTS.items():
            self.assertEqual(
                summary_versions.template_digests("free_summary", summary_versions.VERSIONS[version]),
                expected,
            )
        self.assertEqual(
            summary_versions.template_digests("free_summary", prompts.PROMPT_VERSION),
            prompts.template_digests("free_summary"),
        )

    def test_structured_v2_routes_to_own_template_and_v1_stays_frozen(self):
        self.assertEqual(
            summary_versions.template_digests("structured_summary", prompts.PROMPT_VERSION),
            STRUCTURED_V1_DIGESTS,
        )
        self.assertEqual(
            summary_versions.template_digests("structured_summary", summary_versions.V2),
            STRUCTURED_V2_DIGESTS,
        )
        self.assertEqual(
            summary_versions.effective_version("structured_summary", summary_versions.V2),
            summary_versions.STRUCTURED_V2,
        )
        self.assertEqual(
            summary_versions.effective_version("structured_summary", prompts.PROMPT_VERSION),
            prompts.PROMPT_VERSION,
        )
        # free_summary 路由不受 structured 扩展影响。
        self.assertEqual(
            summary_versions.effective_version("free_summary", summary_versions.V2),
            summary_versions.V2,
        )

    def test_structured_v2_format_matches_draft_md_body(self):
        draft = (Path(__file__).resolve().parents[1] / "draft.md").read_text(encoding="utf-8")
        body = draft.split('"""', 2)[1]
        self.assertEqual(body, summary_versions._STRUCTURED_V2_FORMAT)
        initial = summary_versions.initial_prompt(
            "structured_summary", "G", "C", 200, summary_versions.V2)
        self.assertIn("Return four plain-text sections in this order:", initial)
        self.assertIn("metric(unit; original_column1|original_column2):", initial)
        self.assertIn("at most 200 tokens", initial)
        self.assertNotIn("Organize the memory under exactly these four headings:", initial)
        rewrite = summary_versions.rewrite_prompt(
            "structured_summary", "G", "C", "D", 200, summary_versions.V2)
        self.assertIn("<previous_over_limit_draft>\nD\n</previous_over_limit_draft>", rewrite)
        self.assertIn("Rebuild this layout on rewrite.", rewrite)

    def test_v2_soft_target_and_rewrite_semantics(self):
        initial = summary_versions.initial_prompt("free_summary", "G", "C", 200, summary_versions.V2)
        self.assertIn("at most 200 cl100k_base tokens", initial)
        self.assertIn("Aim for about 170", initial)  # 200 * 85 // 100
        self.assertNotIn("<previous_over_limit_draft>", initial)
        rewrite = summary_versions.rewrite_prompt("free_summary", "G", "C", "D", 200, summary_versions.V2)
        self.assertIn("highest-priority evidence", rewrite)
        self.assertIn("<previous_over_limit_draft>\nD\n</previous_over_limit_draft>", rewrite)

    def test_config_rejects_unknown_prompt_version(self):
        with self.assertRaises(ValueError):
            ExperimentConfig(prompt_version="d2-free-summary-v99")


class SummaryPipelineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.record = {
            "dataset": "MeetingBank", "context_id": "c1", "goal_id": "g1",
            "context": "Forecast rain. " + "Other business was discussed. " * 60,
            "goal": "Forecast", "questions": [
                {"question_id": "q1", "question": "Which forecast?", "gold_answer": "Rain"},
                {"question_id": "q2", "question": "What was discussed?", "gold_answer": "Other business"},
            ],
        }
        self.input = self.root / "input.jsonl"
        self.input.write_text(json.dumps(self.record) + "\n", encoding="utf-8")
        # 字节级真实编码，无需下载词表。
        encoding = tiktoken.Encoding(name="test-bytes", pat_str=r"(?s).",
                                     mergeable_ranks={bytes([n]): n for n in range(256)},
                                     special_tokens={})
        for mock in (patch("tiktoken.get_encoding", return_value=encoding),
                     patch.dict(os.environ, {"OPENCODE_API_KEY": "offline-test"})):
            mock.start()
            self.addCleanup(mock.stop)

    def invoke(self, args, reply=ordinary_reply, directory="run"):
        self.output = self.root / directory
        self.sent = []

        def respond(request, timeout):
            payload = json.loads(request.data)
            self.sent.append(payload)
            content, reason = reply(payload)
            wire = {"model": payload["model"], "choices": [
                {"message": {"content": content}, "finish_reason": reason}
            ], "usage": {"prompt_tokens": 50, "completion_tokens": 5}}
            return io.BytesIO(json.dumps(wire).encode())

        argv = ["--input", str(self.input), "--output", str(self.output), "--workers", "1",
                "--qps", "0", "--budgets", "5", *args]
        self.stderr = io.StringIO()
        with patch("gacc_memory.llm.request.urlopen", side_effect=respond):
            with redirect_stdout(io.StringIO()), redirect_stderr(self.stderr):
                code = official_cli.main(argv)
        return code

    def memory(self, strategy="free_summary", repeat=0, budget="5%"):
        folder = self.output / f"repeat_{repeat:03}" / strategy / "memories" / budget
        for path in folder.glob("*.json"):
            memory = json.loads(path.read_text())
            if memory["goal_id"] == self.record["goal_id"]:
                return memory
        self.fail(f"Missing memory for {self.record['goal_id']} in {folder}")

    def test_v2_priorities_reach_both_calls(self):
        def generate(payload):
            prompt = payload["messages"][-1]["content"]
            return ("Short." if "<previous_over_limit_draft>" in prompt else "Long. " * 200), "stop"

        self.assertEqual(self.invoke(FREE + COMPRESS + ["--summary-version", "v2"], generate), 0)
        self.assertEqual(len(self.sent), 2)
        for payload in self.sent:
            prompt = payload["messages"][-1]["content"]
            self.assertIn("Make the opening useful on", prompt)
            self.assertNotIn(self.record["questions"][0]["question"], prompt)
        memory = self.memory()
        self.assertEqual(memory["status"], "ok")
        self.assertEqual(memory["prompt_version"], summary_versions.V2)
        self.assertEqual(memory["rewrite_count"], 1)

    def test_default_v1_prompt_is_byte_identical_to_legacy_template(self):
        self.assertEqual(self.invoke(FREE + COMPRESS, ordinary_reply), 0)
        self.assertEqual(len(self.sent), 1)
        memory = self.memory()
        self.assertEqual(memory["prompt_version"], prompts.PROMPT_VERSION)
        self.assertEqual(self.sent[0]["messages"][0]["content"], prompts.SYSTEM_PROMPT)
        self.assertEqual(
            self.sent[0]["messages"][-1]["content"],
            prompts.initial_prompt("free_summary", self.record["goal"],
                                   self.record["context"], memory["budget_tokens"]),
        )

    def test_structured_summary_v2_uses_draft_template(self):
        self.assertEqual(self.invoke(["--strategies", "structured_summary"] + COMPRESS
                                     + ["--summary-version", "v2"], ordinary_reply,
                                     directory="structured-v2"), 0)
        memory = self.memory("structured_summary")
        self.assertEqual(memory["prompt_version"], summary_versions.STRUCTURED_V2)
        self.assertEqual(
            self.sent[0]["messages"][-1]["content"],
            summary_versions.initial_prompt("structured_summary", self.record["goal"],
                                            self.record["context"], memory["budget_tokens"],
                                            summary_versions.V2),
        )

    def test_structured_summary_v1_template_byte_identical(self):
        self.assertEqual(self.invoke(["--strategies", "structured_summary"] + COMPRESS,
                                     ordinary_reply, directory="structured-v1"), 0)
        memory = self.memory("structured_summary")
        self.assertEqual(memory["prompt_version"], prompts.PROMPT_VERSION)
        self.assertEqual(
            self.sent[0]["messages"][-1]["content"],
            prompts.initial_prompt("structured_summary", self.record["goal"],
                                   self.record["context"], memory["budget_tokens"]),
        )

    def test_no_context_reference_condition_end_to_end(self):
        args = ["--strategies", "random_chunks",
                "--include-no-context", "true", "--include-full-context", "true"]
        self.assertEqual(self.invoke(args, ordinary_reply, directory="refs"), 0)
        # 0 次压缩调用：random_chunks 确定性，参照条件无 LLM；全部请求均为 reader/judge。
        questions = len(self.record["questions"])
        self.assertEqual(len(self.sent), questions * 3 * 2)  # 3 条件 × reader+judge
        for payload in self.sent:
            self.assertEqual(payload["messages"][0]["role"], "user")
        # 空记忆产物与自洽元数据。
        folder = self.output / "repeat_000" / "no_context" / "memories" / "0%"
        memories = [json.loads(p.read_text()) for p in folder.glob("*.json")]
        self.assertEqual(len(memories), 1)
        memory = memories[0]
        self.assertEqual(memory["status"], "ok")
        self.assertEqual(memory["memory"], "")
        self.assertTrue(memory["reference_condition"])
        self.assertEqual(memory["llm_calls"], [])
        self.assertEqual(memory["ratio"], 0.0)
        self.assertEqual(memory["budget_tokens"], 0)
        self.assertEqual(memory["retained_tokens"], 0)
        self.assertEqual(memory["budget_utilization"], 0.0)
        self.assertTrue(memory["within_budget"])
        # reader 收空记忆正常答题、judge 正常判分。
        answers = list((self.output / "repeat_000" / "no_context" / "answers" / "no_context").glob("*.json"))
        self.assertEqual(len(answers), questions)
        for path in answers:
            self.assertEqual(json.loads(path.read_text())["status"], "ok")
        judgments = list((self.output / "repeat_000" / "no_context" / "judgments" / "no_context").glob("*.json"))
        self.assertEqual(len(judgments), questions)
        for path in judgments:
            value = json.loads(path.read_text())
            self.assertEqual(value["status"], "ok")
            self.assertEqual(value["grade"], "CORRECT")
        summary = json.loads((self.output / "reports" / "summary.json").read_text())
        self.assertEqual(set(summary["conditions"]),
                         {"random_chunks@5%", "full_context", "no_context"})
        self.assertEqual(summary["conditions"]["no_context"]["mean_micro_accuracy"], 1.0)

    def test_local_truncation_after_one_completed_rewrite_is_valid(self):
        draft = "Long draft. " * 100
        for version in ("v1", "v2"):
            self.assertEqual(self.invoke(FREE + COMPRESS + ["--summary-version", version],
                                         lambda payload: (draft, "stop"),
                                         directory=f"trunc-{version}"), 0)
            memory = self.memory()
            self.assertEqual(memory["rewrite_count"], 1)
            self.assertEqual(memory["retained_tokens"], memory["budget_tokens"])
            self.assertEqual(memory["truncations"][0]["reason"], "rewrite_still_over_limit")
            self.assertEqual(memory["memory"] + memory["truncations"][0]["removed_text"], draft.strip())

    def test_compression_sees_its_goal_and_is_invariant_to_questions_and_gold(self):
        def generate(payload):
            prompt = payload["messages"][-1]["content"]
            return ("Final." if "<previous_over_limit_draft>" in prompt else "Draft. " * 180), "stop"

        records = [{**self.record, "goal_id": "g" + str(n), "goal": "VISIBLE_GOAL_" + str(n),
                    "questions": [{"question_id": "HIDDEN_QID_" + str(n), "question": "HIDDEN_Q_" + str(n),
                                   "gold_answer": "HIDDEN_GOLD_" + str(n)}]} for n in range(2)]
        self.input.write_text("".join(json.dumps(r) + "\n" for r in records))
        for version in ("v1", "v2"):
            args = FREE + COMPRESS + ["--summary-version", version]
            self.assertEqual(self.invoke(args, generate, directory=version), 0)
            self.assertEqual(len(self.sent), 4)
            wire = json.dumps(self.sent)
            self.assertNotIn("HIDDEN_", wire)
            for record in records:
                scoped = [p["messages"][-1]["content"] for p in self.sent
                          if "<high_level_goal>\n" + record["goal"] + "\n</high_level_goal>" in p["messages"][-1]["content"]]
                self.assertEqual(len(scoped), 2)
                self.assertEqual(sum("<previous_over_limit_draft>" in p for p in scoped), 1)
            bodies = list(self.sent)
            mem = list(self.output.glob("repeat_000/free_summary/memories/*/*.json"))
            self.assertEqual(len(mem), 2)
            saved = [json.loads(f.read_text()) for f in mem]
            self.assertEqual({tuple(v["compressor_inputs"]) for v in saved}, {("context", "goal")})
            self.assertEqual({v["goal_id"] for v in saved}, {r["goal_id"] for r in records})
            changed = [{**r, "questions": [{**q, "question": "NEW_HIDDEN_Q", "gold_answer": "NEW_HIDDEN_GOLD"}
                                           for q in r["questions"]]} for r in records]
            self.input.write_text("".join(json.dumps(r) + "\n" for r in changed))
            self.assertEqual(self.invoke(args, generate, directory=version + "-changed"), 0)
            self.assertEqual(bodies, self.sent)
            self.input.write_text("".join(json.dumps(r) + "\n" for r in records))


class DryRunPlanTests(unittest.TestCase):
    def plan(self, args):
        log = io.StringIO()
        with redirect_stdout(log):
            self.assertEqual(official_cli.main(["--dry-run", "--limit", "1", *args]), 0)
        return json.loads(log.getvalue())

    def test_default_summary_version_is_v1(self):
        plan = self.plan(FREE)
        self.assertEqual(plan["free_summary_version"], "v1")

    def test_v2_plan_only_adds_version_key_and_estimates_unchanged(self):
        v1 = self.plan(FREE)
        v2 = self.plan(FREE + ["--summary-version", "v2"])
        self.assertEqual(v2.pop("free_summary_version"), "v2")
        v1.pop("free_summary_version")
        self.assertEqual(v1, v2)
        self.assertEqual(v2["compressor_calls_estimate"], v2["initial_summary_llm_calls"])

    def test_selection_v3_plan_keys_unchanged(self):
        args = ["--strategies", "relevant_chunks", "--selection-version", "v3"]
        plan = self.plan(args)
        self.assertNotIn("free_summary_version", plan)
        self.assertNotIn("structured_summary_version", plan)
        plan_v2 = self.plan(args + ["--summary-version", "v2"])
        self.assertNotIn("free_summary_version", plan_v2)
        self.assertEqual(plan, plan_v2)


class TenGroupDryRunTests(unittest.TestCase):
    """10 组方法的 dry-run 冒烟：每组 CLI 组合唯一确定且调用预估正确。"""

    # (组名, 额外参数, 压缩 LLM 调用数, 参照条件数)；--limit 1 → 1 goal，默认 2 预算。
    GROUPS = [
        ("random_chunks", ["--strategies", "random_chunks"], 0, 0),
        ("relevant_chunks_v1", ["--strategies", "relevant_chunks", "--selection-version", "v1"], 0, 0),
        ("relevant_chunks_v2", ["--strategies", "relevant_chunks", "--selection-version", "v2"], 0, 0),
        ("relevant_chunks_v3", ["--strategies", "relevant_chunks", "--selection-version", "v3"], 1, 0),
        ("free_summary_v1", ["--strategies", "free_summary"], 2, 0),
        ("free_summary_v2", ["--strategies", "free_summary", "--summary-version", "v2"], 2, 0),
        ("structured_summary_v1", ["--strategies", "structured_summary"], 2, 0),
        ("structured_summary_v2", ["--strategies", "structured_summary", "--summary-version", "v2"], 2, 0),
        ("no_context", ["--strategies", "random_chunks", "--include-no-context", "true"], 0, 1),
        ("full_context", ["--strategies", "random_chunks", "--include-full-context", "true"], 0, 1),
    ]

    def plan(self, args):
        log = io.StringIO()
        with redirect_stdout(log):
            self.assertEqual(official_cli.main(["--dry-run", "--limit", "1", *args]), 0)
        return json.loads(log.getvalue())

    def test_ten_groups_dry_run_estimates(self):
        self.assertEqual(len(self.GROUPS), 10)
        for name, args, compressor_calls, references in self.GROUPS:
            plan = self.plan(args)
            self.assertEqual(plan["goals"], 1, name)
            self.assertEqual(plan["compressor_calls_estimate"], compressor_calls, name)
            conditions = 1 * len(plan["budgets"]) + references
            self.assertEqual(plan["reader_calls"], plan["questions"] * conditions, name)
            self.assertEqual(plan["judge_calls"], plan["questions"] * conditions, name)
            self.assertEqual(plan["include_no_context"], "--include-no-context" in args, name)
            self.assertEqual(plan["include_full_context"], "--include-full-context" in args, name)
            if "free_summary" in args:
                expected = "v2" if "--summary-version" in args else "v1"
                self.assertEqual(plan["free_summary_version"], expected, name)
            if "structured_summary" in args:
                expected = "v2" if "--summary-version" in args else "v1"
                self.assertEqual(plan["structured_summary_version"], expected, name)


if __name__ == "__main__":
    unittest.main()