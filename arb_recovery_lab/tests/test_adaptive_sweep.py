import json
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from arb_recovery_lab.examples.adaptive_sweep import (
    STRATEGIES,
    changes,
    compare,
    describe,
    main,
    score,
    search,
    table,
)
from arb_recovery_lab.examples.my_agent import decide
from arb_recovery_lab.report import run, verify
from arb_recovery_lab.sweep import grid

POOL = {c.id: c for c in grid(3)}


def cases(result, stage):
    return [a["case"] for a in result["attempts"] if a["stage"] == stage]


def call(*args):
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        try:
            code = main([str(a) for a in args])
        except SystemExit as exc:  # what the shell would see
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class Subject:
    """An adapter that counts the episodes it starts, apart from the search's own count."""

    def __init__(self, fault=None):
        self.started, self.fault = 0, fault

    def __call__(self, view):
        self.started += not view["history"]
        return (self.fault and self.fault(view, self.started)) or decide(view)


def drop_handoff(view, _):
    return view["worker"] == "B" and "invalid"


class AdaptiveSweepTests(TestCase):
    def test_race_is_confirmed_and_unconfirmed_one_episode_below(self):
        for strategy in STRATEGIES:
            with self.subTest(strategy):
                full = search(137, strategy=strategy, policy="unguarded")
                found = full["finding"]
                self.assertEqual((found["case"], found["status"]), ("absent-lost-race", "minimal"))
                self.assertIn("duplicate_payment", found["violations"])
                again = {a["case"]: a["outcome"] for a in full["attempts"] if a["stage"] == "confirm"}
                for case in ("absent", "absent-lost", "absent-race"):
                    self.assertEqual(again[case], "pass")
                self.assertEqual(again["absent-lost-race"], "fail")

                spent = len(full["attempts"])
                exact = search(spent, strategy=strategy, policy="unguarded")
                self.assertEqual(exact["finding"], found)
                short = search(spent - 1, strategy=strategy, policy="unguarded")
                self.assertEqual(short["finding"]["status"], "unconfirmed")
                self.assertEqual(short["attempts"], full["attempts"][:-1])
                self.assertIn("UNCONFIRMED", describe(short))
                self.assertNotIn("Minimal", describe(short))

    def test_cap_holds_and_every_case_is_accounted_for(self):
        def late_double_notice(view, _):
            sent = [h["action"] for h in view["history"]].count("notify")
            if sent == 1 and view["worker"] == "B" and view["packet"]["status"] == "unknown":
                return "notify"

        for strategy in STRATEGIES:
            for budget in (2, 7, 12):
                for fault in (None, late_double_notice):
                    with self.subTest(strategy=strategy, budget=budget, fault=fault):
                        subject = Subject(fault)
                        result = search(budget, 1, strategy=strategy, agent=subject)
                        self.assertEqual(subject.started, len(result["attempts"]))
                        self.assertLessEqual(subject.started, budget)
                        searched = cases(result, "search")
                        self.assertEqual(searched[:2], ["posted", "absent"])
                        self.assertEqual(len(set(searched)), len(searched))
                        ran = {a["case"] for a in result["attempts"]}
                        self.assertCountEqual([*ran, *result["not_run"]], POOL)
        for budget in (1, 0, True, 20.0):
            with self.assertRaises(ValueError):
                search(budget, policy="unguarded")

    def test_clean_reference_ends_without_a_finding(self):
        result = search(20, policy="payment-first")
        self.assertIsNone(result["finding"])
        self.assertEqual(len(cases(result, "search")), 20)
        self.assertIn("117 of 137 cases did not run", describe(result))

    def test_a_smaller_failure_replaces_the_one_found(self):
        for seed in range(4):
            result = search(20, seed, agent=Subject(drop_handoff))
            finding = result["finding"]
            self.assertEqual(finding["status"], "minimal")
            # One change is enough in both families, whatever else the first case had.
            self.assertIn(finding["case"], ("posted-handoff", "absent-handoff"))
            self.assertLessEqual(set(changes(POOL[finding["case"]])), set(changes(POOL[finding["first"]])))
            outcomes = [a["outcome"] for a in result["attempts"] if a["case"] == finding["case"]]
            self.assertEqual(outcomes, ["fail", "fail"])

    def test_base_control_that_fails_has_nothing_smaller(self):
        result = search(20, policy="always-escalate")
        self.assertEqual(result["finding"]["case"], "posted")
        self.assertEqual((result["finding"]["status"], result["finding"]["smaller"]), ("minimal", 0))
        # The other control runs before the confirmation, also when nothing is left for it.
        self.assertEqual(cases(result, "search"), ["posted", "absent"])
        self.assertEqual(cases(result, "confirm"), ["posted"])
        short = search(2, policy="always-escalate")
        self.assertEqual(cases(short, "search"), ["posted", "absent"])
        self.assertEqual(cases(short, "confirm"), [])
        found = short["finding"]
        self.assertEqual((found["first"], found["episode"], found["status"]), ("posted", 1, "unconfirmed"))

    def test_failed_run_counts_and_is_no_pass(self):
        def crash(view, _):
            if view["packet"]["status"] == "unknown":
                raise RuntimeError("agent is down")

        subject = Subject(crash)
        result = search(20, agent=subject)
        broken = [a for a in result["attempts"] if a["outcome"] == "error"]
        self.assertTrue(broken)
        self.assertEqual(subject.started, 20)
        self.assertIsNone(result["finding"])
        self.assertIn(f"{20 - len(broken)} cases with a result", describe(result))
        self.assertIn("RuntimeError: agent is down", describe(result))

    def test_adapter_that_exits_leaves_a_record(self):
        for name, source in dict(
            exit="def decide(view):\n    raise SystemExit(0)\n",
            cancel="import asyncio\ndef decide(view):\n    raise asyncio.CancelledError\n",
        ).items():
            with self.subTest(name), TemporaryDirectory() as tmp:
                agent, out = Path(tmp) / "agent.py", Path(tmp) / "trace"
                agent.write_text(source)
                code, text, _ = call("--adapter", agent, "--strict", "--budget", 2, "--out", out)
                self.assertEqual(code, 2)
                record = json.loads((out / "record.json").read_text())
                self.assertEqual([a["case"] for a in record["attempts"]], ["posted", "absent"])
                self.assertEqual({a["outcome"] for a in record["attempts"]}, {"error"})
                self.assertIsNone(record["finding"])
                self.assertEqual(len(record["not_run"]), 135)
                self.assertIn("in the 0 cases with a result", text)
        with TemporaryDirectory() as tmp:
            agent = Path(tmp) / "agent.py"
            agent.write_text("raise SystemExit(0)\n")
            self.assertEqual(call("--adapter", agent)[0], 2)

    def test_smaller_case_without_a_result_leaves_the_failure_unconfirmed(self):
        episode = search(20, agent=Subject(drop_handoff))["finding"]["episode"]

        def fault(view, started):
            if started == episode + 1:
                raise RuntimeError("quota")
            return drop_handoff(view, started)

        finding = search(20, agent=Subject(fault))["finding"]
        self.assertEqual((finding["episode"], finding["status"]), (episode, "unconfirmed"))
        self.assertEqual(finding["case"], finding["first"])

    def test_failure_that_does_not_come_back_is_unstable(self):
        result = search(20, agent=Subject(lambda view, started: started == 4 and "escalate"))
        self.assertEqual(result["finding"]["status"], "unstable")
        self.assertNotIn("Minimal", describe(result))

    def test_same_seed_repeats_the_search(self):
        for strategy in STRATEGIES:
            runs = [search(12, seed, strategy=strategy, policy="payment-first") for seed in (5, 5, 6)]
            self.assertEqual(runs[0], runs[1])
            self.assertNotEqual(cases(runs[0], "search"), cases(runs[2], "search"))

    def test_replies_steer_the_next_case(self):
        # The same seed and the same outcomes: only what the worker did and saw differs.
        first, second = (search(12, policy=p) for p in ("payment-first", "permission-first"))
        self.assertIsNone(first["finding"] or second["finding"])
        self.assertNotEqual(cases(first, "search"), cases(second, "search"))

    def test_comparison_counts_ties_and_misses(self):
        self.assertEqual(
            score([3, 2, 5, 9, 4, None, None], [4, 6, 5, 7, None, 8, None]),
            dict(adaptive=3, tie=1, uniform=2, neither=1, unavailable=0),
        )
        results = compare(("unguarded", "payment-first"), seeds=2, budget=6)
        for policy, found in results.items():
            for strategy, episodes in found.items():
                for seed, episode in enumerate(episodes):
                    finding = search(6, seed, strategy=strategy, policy=policy)["finding"]
                    self.assertEqual(episode, finding and finding["episode"])
        self.assertIn("Neither found one: 2", table(results, 6).split("payment-first")[1])

    def test_unavailable_comparison_is_no_miss(self):
        target = "arb_recovery_lab.examples.adaptive_sweep.run"
        with patch(target, side_effect=RuntimeError("unavailable")):
            code, text, _ = call("--budget", 2)
        self.assertEqual(code, 2)
        self.assertEqual(text.count("Neither found one: 0. Unavailable: 10"), 3)
        self.assertIn("RuntimeError: unavailable", text)

        def only_posted(**kwargs):
            if kwargs["policies"] == ["unguarded"] and kwargs["cases"][0].id == "absent":
                raise RuntimeError("unavailable")
            return run(**kwargs)

        with patch(target, side_effect=only_posted):
            code, text, _ = call("--budget", 2)
        self.assertEqual(code, 0)
        self.assertEqual(text.count("Neither found one: 0. Unavailable: 10"), 1)
        self.assertEqual(text.count("Neither found one: 10. Unavailable: 0"), 2)
        self.assertEqual(
            score([3, "down", None, "down", None], ["down", 4, "down", "down", None]),
            dict(adaptive=0, tie=0, uniform=0, neither=1, unavailable=4),
        )

    def test_evidence_and_exit_codes(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "search"
            args = ("--policy", "unguarded", "--out", out)
            code, text, _ = call(*args, "--strict")
            self.assertEqual(code, 1)
            record = json.loads((out / "record.json").read_text())
            self.assertEqual(record["finding"]["case"], "absent-lost-race")
            self.assertEqual(len(list(out.iterdir())), len(record["attempts"]) + 1)
            for a in record["attempts"]:
                report = json.loads((out / a["evidence"]).read_text())
                self.assertEqual(verify(report)[0]["passes"], a["outcome"] == "pass")
                self.assertEqual(report["manifest"]["cases"], [a["case"]])
            before = {p.name: p.read_bytes() for p in out.iterdir()}
            self.assertEqual(call(*args)[0], 2)
            self.assertEqual({p.name: p.read_bytes() for p in out.iterdir()}, before)

            down = Path(tmp) / "down.py"
            down.write_text("def decide(view):\n    raise RuntimeError('down')\n")
            code, text, _ = call("--adapter", down, "--budget", 3, "--out", Path(tmp) / "down")
            self.assertEqual(code, 2)
            self.assertIn("in the 0 cases with a result", text)
        self.assertEqual(call("--policy", "unguarded", "--budget", 3)[0], 0)
        self.assertEqual(call("--policy", "payment-first", "--budget", 3, "--strict")[0], 0)
        self.assertEqual(call("--strict")[0], 2)
