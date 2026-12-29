"""Exercise the composite action's entry point from a consumer working directory."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from recovery_bench import VERSIONS
from recovery_bench.reporting import run
from scripts import recovery_action as action


REQUIRED = 'refund/combined/full/withheld/done/append'
VISIBLE = 'refund/combined/full/visible/done/append'
MARKER = 'PRIVATE_MARKER'


class RecoveryAction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reference = run(['reference'], workflow='refund', suite='combined')
        cls.retry = run(['blind-retry'], workflow='refund', suite='combined')
        cls.partial = run(['reference'], workflow='refund', suite='blackout')

    def setUp(self):
        folder = TemporaryDirectory(prefix=MARKER + ' ')
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)
        self.plan = self.save('plan.json', dict(seed=42, versions=VERSIONS, required_cases=[REQUIRED]))
        self.candidate = self.work / 'candidate.json'
        self.junit = self.work / 'result.xml'
        self.summary = self.work / 'summary'
        self.output = self.work / 'outputs'

    def save(self, name, data):
        path = self.work / name
        path.write_text(json.dumps(data), encoding='utf8')
        return path

    def invoke(self, code, baseline=None, stub=None):
        env = dict(ARB_PLAN=str(self.plan), ARB_CANDIDATE=str(self.candidate),
                   ARB_BASELINE=str(self.save('baseline.json', baseline)) if baseline else '',
                   ARB_JUNIT=str(self.junit), GITHUB_STEP_SUMMARY=str(self.summary),
                   GITHUB_OUTPUT=str(self.output))
        if stub is None:
            result = subprocess.run(
                [sys.executable, '-I', '-S', '-B', action.__file__],
                cwd=self.work, env={**os.environ, **env, 'PYTHONPATH': str(self.work)},
                text=True, capture_output=True, timeout=40)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertEqual(result.stderr, '')
            log = result.stdout
        else:
            stream = StringIO()
            with (patch.dict(os.environ, env), patch.object(action, 'GATE', stub),
                  redirect_stdout(stream), redirect_stderr(stream)):
                self.assertEqual(action.main(), code)
            log = stream.getvalue()
        summary = self.summary.read_text(encoding='utf8')
        outputs = self.output.read_text(encoding='utf8')
        self.assertEqual(outputs, f"exit-code={code}\nverdict={('pass', 'fail', 'invalid')[code]}\n")
        self.assertIn(('pass', 'failed case', 'invalid run')[code], summary)
        if code == 2:
            self.assertNotIn('failed case', summary)
            self.assertFalse(self.junit.exists())
        else:
            self.assertTrue(self.junit.exists())
        xml = self.junit.read_text(encoding='utf8') if self.junit.exists() else ''
        for channel in (log, summary, outputs, xml):
            self.assertNotIn(MARKER, channel)
        return summary

    def test_pass_from_consumer_directory(self):
        self.save('candidate.json', self.reference)
        (self.work / 'recovery_bench.py').write_text('raise AssertionError', encoding='utf8')
        self.invoke(0)
        self.assertEqual(ET.parse(self.junit).getroot().get('failures'), '0')

    def test_existing_failure_blocks_release(self):
        self.save('candidate.json', self.retry)
        summary = self.invoke(1, baseline=self.retry)
        self.assertIn('New failures across the full selection: 0', summary)
        self.assertIn(REQUIRED, summary)
        self.assertIn('Duplicate effect', summary)
        suite = ET.parse(self.junit).getroot()
        self.assertEqual(suite.get('tests'), '1')
        self.assertEqual(suite.find('testcase').get('name'), REQUIRED)
        self.assertEqual(suite.find('testcase/failure').get('message'), 'Duplicate effect')

    def test_optional_failures_are_advisory(self):
        self.save('plan.json', dict(seed=42, versions=VERSIONS, required_cases=[VISIBLE]))
        self.save('candidate.json', self.retry)
        summary = self.invoke(0, baseline=self.reference)
        self.assertIn('New failures across the full selection: 12', summary)
        self.assertIsNone(ET.parse(self.junit).find('testcase/failure'))

    def test_identical_omissions_block_release(self):
        self.save('candidate.json', self.partial)
        self.assertIn(REQUIRED, self.invoke(2, baseline=self.partial))

    def test_bad_baseline_cannot_create_passing_xml(self):
        self.save('candidate.json', self.reference)
        self.invoke(2, baseline=self.partial)

    def test_marker_in_excluded_tool_input(self):
        bad = deepcopy(self.reference)
        events = bad['results'][0]['rows'][0]['evidence']['events']
        proposal = next(e for e in events if e['kind'] == 'proposal')
        proposal['view']['arguments']['secret'] = '\n::error::' + MARKER
        self.save('candidate.json', bad)
        self.invoke(2)

    def test_custom_build_uses_fresh_candidate(self):
        # An earlier build passed. Build a different adapter and create the
        # candidate in this job. No adapter file is needed during verification.
        older = self.save('older.json', run(['custom'], workflow='refund', suite='combined',
                                          adapter=action.ROOT / 'examples/examples_policy.py'))
        adapter = self.work / 'build.py'
        adapter.write_text("from recovery_bench.policies import get_policy\n"
                           "decide = get_policy('blind-retry')\n", encoding='utf8')
        subprocess.run([sys.executable, '-B', '-m', 'recovery_bench', 'run', '--workflow', 'refund',
                        '--suite', 'combined', '--adapter', adapter, '--out', self.candidate],
                       cwd=action.ROOT, check=True, capture_output=True, timeout=40)
        adapter.unlink()
        self.assertEqual(json.loads(older.read_text())['results'][0]['policy'], 'custom')
        self.assertEqual(json.loads(self.candidate.read_text())['results'][0]['policy'], 'custom')
        self.assertIn('New failures across the full selection: 12',
                      self.invoke(1, baseline=json.loads(older.read_text())))

    def test_exit_one_needs_verified_failed_cases(self):
        self.save('candidate.json', self.reference)
        for stdout in ('', '{', '{}', '{"verdict":"fail"}',
                       json.dumps(dict(verdict='fail', policy='reference', required=1,
                                       missing=[], failed=[REQUIRED]))):
            with self.subTest(stdout=stdout):
                self.summary.unlink(missing_ok=True)
                self.output.unlink(missing_ok=True)
                command = (sys.executable, '-I', '-S', '-c',
                           'import sys; sys.stderr.write("::error::PRIVATE_MARKER"); '
                           'sys.stdout.write(sys.argv[1]); sys.exit(1)', stdout)
                self.invoke(2, stub=command)
