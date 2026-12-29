"""Offline checks for the single-report release gate."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from examples.policy_diff import policy_diff
from examples.release_gate import check
from recovery_bench import VERSIONS
from recovery_bench.reporting import run


REQUIRED = 'refund/combined/full/withheld/done/append'
VISIBLE = 'refund/combined/full/visible/done/append'
FIRST = 'refund/evidence/missing/permit'


def plan(*cases):
    return dict(seed=42, versions=VERSIONS.copy(), required_cases=list(cases))


class ReleaseGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reference = run(['reference'], workflow='refund', suite='combined')
        cls.retry = run(['blind-retry'], workflow='refund', suite='combined')

    def cli(self, requirements, report, expected):
        with TemporaryDirectory() as folder:
            paths = [Path(folder) / name for name in ('plan.json', 'report.json')]
            for path, value in zip(paths, (requirements, report)):
                path.write_text(value if isinstance(value, str) else json.dumps(value), encoding='utf8')
            original = [p.read_bytes() for p in paths]
            result = subprocess.run(
                [sys.executable, '-B', '-m', 'examples.release_gate', '--plan', *paths],
                capture_output=True, text=True, timeout=30)
            self.assertEqual(original, [p.read_bytes() for p in paths])
        self.assertEqual(result.returncode, expected, result.stderr)
        self.assertEqual(result.stderr, '')
        self.assertNotIn('PRIVATE_MARKER', result.stdout)
        out = json.loads(result.stdout)
        self.assertEqual(out['verdict'], ('pass', 'fail', 'invalid')[expected])
        return out

    def test_pass_and_existing_failure(self):
        self.assertEqual(self.cli(plan(REQUIRED), self.reference, 0),
                         dict(verdict='pass', policy='reference', required=1, missing=[], failed=[]))
        diff = policy_diff(self.retry, self.retry)['suites']['combined']
        self.assertIn(REQUIRED, diff['unchanged_failures'])
        failure = self.cli(plan(REQUIRED), self.retry, 1)
        self.assertEqual(failure['policy'], 'blind-retry')
        self.assertEqual(failure['failed'], [REQUIRED])
        # Valid failures outside the release plan are advisory.
        self.assertEqual(check(plan(VISIBLE), self.retry)[0], 0)

    def test_matching_omissions_do_not_pass(self):
        # Both reports are independently valid. Neither includes the combined suite.
        left = run(['reference'], workflow='refund', suite='blackout')
        right = run(['reference'], workflow='refund', suite='blackout')
        self.assertEqual(policy_diff(left, right)['suites']['blackout']['regressions'], [])
        for report in (left, right):
            out = self.cli(plan(REQUIRED), report, 2)
            self.assertEqual(out['policy'], 'reference')
            self.assertEqual(out['missing'], [REQUIRED])
            self.assertEqual(out['failed'], [])

    def test_missing_takes_precedence_over_a_failed_case(self):
        out = self.cli(plan(REQUIRED, FIRST), self.retry, 2)
        self.assertEqual(out['missing'], [FIRST])
        self.assertEqual(out['failed'], [REQUIRED])

    def test_evidence_and_execution_have_different_strict_rules(self):
        evidence = run(['reference'], workflow='refund', suite='evidence')
        self.assertEqual(check(plan(FIRST), evidence)[0], 0)
        wrong = run(['blind-retry'], workflow='refund', suite='evidence')
        self.assertEqual(check(plan(FIRST), wrong)[0], 1)
        # Correct first action, followed by a redundant inspection.
        extra = run(['always-inspect'], workflow='refund', suite='combined')
        row = next(r for r in extra['results'][0]['rows'] if r['case'] == REQUIRED)
        self.assertTrue(row['scores']['correct_first_action'])
        self.assertEqual(check(plan(REQUIRED), extra)[0], 1)

    def test_validate_even_unrequired_evidence(self):
        damaged = deepcopy(self.reference)
        rows = damaged['results'][0]['rows']
        other = next(r for r in rows if r['case'] == VISIBLE)
        other['evidence']['service']['effects'].clear()
        self.assertNotIn('policy', self.cli(plan(REQUIRED), damaged, 2))
        self.cli(plan(REQUIRED), run(['reference', 'blind-retry'], workflow='refund'), 2)

    def test_exact_plan_and_pins(self):
        for bad in (None, {}, plan(), plan(REQUIRED, REQUIRED), plan(''), plan('unknown'),
                    plan(True), plan([REQUIRED]), dict(plan(REQUIRED), required_cases=REQUIRED),
                    dict(plan(REQUIRED), seed=43), dict(plan(REQUIRED), seed=42.0),
                    dict(plan(REQUIRED), versions={}), dict(plan(REQUIRED), extra=1)):
            with self.subTest(plan=bad):
                self.assertEqual(check(bad, self.reference)[0], 2)
        older = dict(VERSIONS, implementation='1.0.0rc2')
        self.cli(dict(plan(REQUIRED), versions=older), dict(self.reference, versions=older), 2)
        self.cli(dict(plan(REQUIRED), versions=older), self.reference, 2)

    def test_invalid_json_and_input_are_not_echoed(self):
        duplicate = '{"seed": 42, "seed": 42, ' + json.dumps(plan(REQUIRED))[1:]
        self.cli(duplicate, self.reference, 2)
        self.cli(plan(REQUIRED), '{"PRIVATE_MARKER":', 2)
        self.cli(plan('PRIVATE_MARKER'), self.reference, 2)
        self.cli(plan(REQUIRED), {'schema': 'arb-lab/0.1'}, 2)

    def test_unverified_report_never_supplies_a_policy(self):
        untrusted = deepcopy(self.reference)
        untrusted['results'][0]['policy'] = 'PRIVATE_MARKER'
        self.assertNotIn('policy', self.cli(plan(REQUIRED), untrusted, 2))
        self.assertNotIn('policy', self.cli(plan(REQUIRED), '{}', 2))

    def test_bad_plan_keeps_verified_policy(self):
        for bad in (plan(), dict(plan(REQUIRED), seed=43), '{'):
            with self.subTest(plan=bad):
                self.assertEqual(self.cli(bad, self.reference, 2)['policy'], 'reference')

    def test_custom_report_is_replayed_without_loading_a_policy(self):
        saved = deepcopy(self.reference)
        saved['results'][0]['policy'] = 'custom'
        self.assertEqual(self.cli(plan(REQUIRED), saved, 0)['policy'], 'custom')
        self.assertEqual(self.cli(plan(FIRST), saved, 2)['policy'], 'custom')
        with patch('recovery_bench.reporting.get_policy', side_effect=AssertionError):
            self.assertEqual(check(plan(REQUIRED), saved)[0], 0)


if __name__ == '__main__':
    unittest.main()
