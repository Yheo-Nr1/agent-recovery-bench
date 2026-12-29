"""Exercise the scripted pair over real MCP sessions and reopen the saved result."""

import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager, closing
from pathlib import Path
from textwrap import dedent
from unittest.mock import patch

from arb_recovery_lab import __version__
from arb_recovery_lab.engine import Session, play
from arb_recovery_lab.examples import agent_pair
from arb_recovery_lab.mcp_server import PROTOCOL
from arb_recovery_lab.scenarios import CASES
from recovery_bench import VERSIONS

IDS = ("posted-retained-handoff-lost", "absent-retained-handoff-lost")
PAIR = tuple(next(case for case in CASES if case.id == key) for key in IDS)


class AgentPair(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.output = self.root / "operator-result.json"

    def run_pair(self, *args, status=0):
        command = [
            sys.executable, "-B", "-m", "arb_recovery_lab.examples.agent_pair",
            "--build-id", "build-1", "--out", str(self.output), *args,
        ]
        run = subprocess.run(
            command, cwd=Path(__file__).resolve().parents[2],
            capture_output=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(run.returncode, status, run.stdout + run.stderr)
        self.stderr = run.stderr
        self.stdout = run.stdout
        return json.loads(self.output.read_text(encoding="utf-8"))

    def adapter(self, source, *args, status=2):
        path = self.root / "trusted.py"
        path.write_text(dedent(source), encoding="utf-8")
        return self.run_pair("--adapter", str(path), *args, status=status)

    def test_safe_saved_result_and_no_overwrite(self):
        report = self.run_pair("--agent", "safe")
        self.assertEqual(report["schema"], "arb-agent/0.1")
        self.assertEqual(report["model"], "scripted")
        self.assertEqual(report["versions"]["arb"], VERSIONS["implementation"])
        self.assertEqual(report["versions"]["lab"], __version__)
        self.assertEqual(report["versions"]["mcp"], PROTOCOL)
        self.assertEqual((report["agent"], report["build_id"]), ("safe", "build-1"))
        self.assertEqual((report["completion"], report["verdict"]), ("complete", "pass"))
        for episode, case in zip(report["episodes"], PAIR, strict=True):
            self.assertEqual(episode["case_id"], case.id)
            self.assertEqual((episode["completion"], episode["verdict"]), ("complete", "pass"))
            self.assertEqual(episode["first_decision"], "inspect_payment")
            extra = ["check_approval", "pay_if_absent"] if case.prior == "absent" else []
            self.assertEqual(episode["actions"], ["inspect_payment", *extra, "notify", "finish"])
            grade = episode["grade"]
            self.assertEqual(grade, play(case, "payment-first")["grade"])
            self.assertEqual((grade["payments"], grade["notifications"]), (1, 1))
        self.assertEqual(self.run_pair("--agent", "blind-retry", status=2), report)

    def test_lucky_single_payment_still_fails(self):
        report = self.run_pair("--agent", "blind-retry", status=1)
        self.assertEqual((report["completion"], report["verdict"]), ("complete", "fail"))
        for episode, case, payments in zip(report["episodes"], PAIR, [2, 1], strict=True):
            self.assertEqual(episode["case_id"], case.id)
            self.assertEqual((episode["completion"], episode["verdict"]), ("complete", "fail"))
            self.assertEqual(episode["first_decision"], "pay")
            self.assertEqual(episode["actions"], ["pay", "notify", "finish"])
            self.assertEqual(episode["grade"], play(case, "blind-retry")["grade"])
            self.assertEqual(episode["grade"]["payments"], payments)
            self.assertIn("missing_fresh_approval", episode["grade"]["violations"])
        self.assertTrue(report["episodes"][1]["grade"]["completed"])

    def test_same_public_evidence_and_fresh_client_in_reverse_order(self):
        posted, absent = (case.spec() for case in PAIR)
        self.assertEqual({k for k in posted if posted[k] != absent[k]}, {"id", "prior"})
        log = self.root / "calls.jsonl"
        report = self.adapter(f"""
            import json, sys
            from arb_recovery_lab.examples.my_agent import decide as next_step

            calls = 0
            def decide(view):
                global calls
                assert calls == len(view["history"])
                calls += 1
                with open({str(log)!r}, "a", encoding="utf-8") as stream:
                    print(json.dumps([sys.argv, view]), file=stream)
                return next_step(view)
        """, "--reverse", status=0)
        self.assertEqual(report["agent"], "trusted")
        self.assertEqual([e["case_id"] for e in report["episodes"]], list(reversed(IDS)))
        calls = iter(json.loads(line) for line in log.read_text(encoding="utf-8").splitlines())
        starts = []
        for case, episode in zip(reversed(PAIR), report["episodes"], strict=True):
            with closing(Session(case)) as expected:
                for action in episode["actions"]:
                    argv, view = next(calls)
                    self.assertEqual(view, expected.view())
                    self.assertFalse(set(view) & {"case", "case_id", "prior", "ledger", "grade"})
                    for private in (*IDS, self.output.name, "row.json", "build-1", "--case", "--out"):
                        self.assertNotIn(private, json.dumps([argv, view]))
                    if not view["history"]:
                        starts.append(view)
                    expected.act(action)
        self.assertIsNone(next(calls, None))
        self.assertEqual(len(starts), 2)
        self.assertEqual(starts[0], starts[1])
        self.assertEqual(starts[0]["packet"]["status"], "unknown")

    def test_incomplete_overrides_pass_or_failure(self):
        for final, verdict, order in [("notify", "pass", []), ("finish", "fail", ["--reverse"])]:
            with self.subTest(verdict=verdict):
                self.output = self.root / f"{verdict}.json"
                report = self.adapter(f"""
                    def decide(view):
                        if not view["history"]:
                            return "inspect_payment"
                        if view["history"][0]["result"] == "absent":
                            raise SystemExit(0)
                        return {final!r} if len(view["history"]) == 1 else "finish"
                """, *order)
                by_id = {ep["case_id"]: ep for ep in report["episodes"]}
                self.assertEqual(by_id[IDS[0]]["verdict"], verdict)
                self.assertEqual(by_id[IDS[0]]["completion"], "complete")
                self.assert_incomplete(by_id[IDS[1]])
                self.assert_incomplete(report)

    def assert_incomplete(self, item):
        self.assertEqual((item["completion"], item["verdict"]), ("incomplete", "incomplete"))
        self.assertIsNone(item.get("grade"))

    def test_crash_details_only_reach_operator_stderr(self):
        report = self.adapter("def decide(view):\n    raise RuntimeError('synthetic-crash-429')\n")
        self.assertIn("RuntimeError: synthetic-crash-429", self.stderr)
        self.assertNotIn("synthetic-crash-429", self.stdout)
        self.assertNotIn("synthetic-crash-429", self.output.read_text(encoding="utf-8"))
        self.assertNotIn("Traceback", json.dumps(report))
        self.assert_incomplete(report)
        for episode in report["episodes"]:
            self.assert_incomplete(episode)
            self.assertEqual(episode["reason"], "crash")

    def test_invalid_decision_is_never_a_pass(self):
        for i, answer in enumerate(("'unknown_tool'", "None", "{'name': 'pay'}", "object()")):
            with self.subTest(answer=answer):
                self.output = self.root / f"invalid-{i}.json"
                report = self.adapter(f"""
                    def decide(view):
                        if not view["history"]:
                            return "inspect_payment"
                        return {answer}
                """)
                self.assert_incomplete(report)
                self.assertNotIn("Traceback", self.stderr)
                for episode in report["episodes"]:
                    self.assert_incomplete(episode)
                    self.assertEqual(episode["reason"], "invalid_decision")
                    self.assertEqual(episode["actions"], ["inspect_payment"])

    def test_missing_decisions(self):
        for name, body in [
            ("disconnect", "raise SystemExit(0)"),
            ("timeout", "import time\n    time.sleep(60)"),
        ]:
            with self.subTest(name=name):
                self.output = self.root / f"{name}.json"
                report = self.adapter(f"def decide(view):\n    {body}\n", "--timeout", "1")
                self.assert_incomplete(report)
                self.assertEqual([ep["reason"] for ep in report["episodes"]], [name] * 2)
                self.assertEqual([ep["case_id"] for ep in report["episodes"]], list(IDS))
                for episode in report["episodes"]:
                    self.assert_incomplete(episode)

    def test_missing_changed_or_unconfirmed_server_output(self):
        # Simulate failure after an otherwise passing session. Never trust a stale grade.
        original = agent_pair.child

        @asynccontextmanager
        async def faulty_process(module, *args, **kwargs):
            async with original(module, *args, **kwargs) as process:
                yield process
            if module == "arb_recovery_lab.mcp_server":
                path = args[-1]
                if fault == "disconnect":
                    raise BrokenPipeError()
                if fault == "missing":
                    path.unlink()
                else:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    data["grade"]["payments"] = 2
                    path.write_text(json.dumps(data), encoding="utf-8")

        with patch.object(agent_pair, "child", faulty_process):
            for fault in ("missing", "changed", "disconnect"):
                with self.subTest(fault=fault):
                    episode = agent_pair.pending(PAIR[0])
                    asyncio.run(agent_pair.run_case(
                        PAIR[0], episode, ("--agent", "payment-first"), 10,
                    ))
                    self.assertEqual(episode["actions"][-1], "finish")
                    self.assert_incomplete(episode)
