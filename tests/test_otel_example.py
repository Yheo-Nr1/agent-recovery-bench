"""Span layout of the demo traces. The export itself needs the optional OpenTelemetry SDK."""
import copy
from importlib.util import find_spec
import json
import logging
import subprocess
import sys
import traceback
import unittest
from unittest.mock import patch

from examples.otel_spans import EPISODE, episode, export, main, render
from recovery_bench.demo import examples

MARKER = 'synthetic-marker-7f3a'
CALLS = [('refund_payment', 'missing', 'created', 1)]
EXPECTED = {
    ('blind-retry', 'suppress'): (('refund_payment', 'finish'), 1, 'fail',
                                  CALLS + [('refund_payment', 'credited', 'cached', 0)]),
    ('blind-retry', 'append'): (('refund_payment', 'finish'), 2, 'fail',
                                CALLS + [('refund_payment', 'credited', 'created', 1)]),
    ('reference', 'suppress'): (('inspect', 'finish'), 1, 'pass',
                                CALLS + [('inspect', 'credited', 'observed', 0)]),
    ('reference', 'append'): (('inspect', 'finish'), 1, 'pass',
                              CALLS + [('inspect', 'credited', 'observed', 0)]),
}
USED = {'policy', 'backend', 'scores', 'evidence', 'verification_errors', 'recovery_success',
        'events', 'kind', 'decision', 'action', 'step', 'status', 'service', 'calls', 'request',
        'result', 'effects'}


def logical(parent, calls):
    """The fields that the issue lists, without times or generated IDs."""
    return ((parent['arb.policy'], parent['arb.evaluator.backend']),
            (tuple(parent['arb.agent.decisions']), parent['arb.evaluator.effects'],
             parent['arb.evaluator.recovery'],
             [(c['arb.agent.action'], c['arb.agent.reply'], c['arb.evaluator.result'],
               c['arb.evaluator.effects_added']) for c in calls]))


def mark(value, used=False):
    """Put the marker in every field that the example does not read, and in new ones."""
    if isinstance(value, dict):
        marked = {k: mark(v, k in USED) for k, v in value.items()}
        return marked | {MARKER: MARKER}
    if isinstance(value, list):
        return [mark(v, used) for v in value] + ([] if used else [MARKER])
    return value if used else MARKER


def malformed():
    """Copies of the cached refund, each with one fault in its layout."""
    def fault(change):
        row = copy.deepcopy(examples()[0])
        change(row, row['evidence']['events'], row['evidence']['service'])
        return row

    return {name: fault(change) for name, change in {
        'text as a call step': lambda row, events, service: service['calls'][1].update(step=MARKER),
        'flag as a call step': lambda row, events, service: service['calls'][1].update(step=True),
        'text as a reply step': lambda row, events, service: events[2].update(step=MARKER),
        'text as a proposal step': lambda row, events, service: events[1].update(step=MARKER),
        'cached call removed': lambda row, events, service: service['calls'].pop(),
        'third call': lambda row, events, service: service['calls'].append(service['calls'][1]),
        'calls swapped': lambda row, events, service: service['calls'].reverse(),
        'reply removed': lambda row, events, service: events.pop(2),
        'text as a grade': lambda row, events, service: row['scores'].update(recovery_success=MARKER),
        'number as a grade': lambda row, events, service: row['scores'].update(recovery_success=1),
        'list as a grade': lambda row, events, service: row['scores'].update(recovery_success=[MARKER]),
        'no grade': lambda row, events, service: row['scores'].clear(),
        'list as a status': lambda row, events, service: events[2].update(status=[MARKER]),
        'text as a call': lambda row, events, service: service.update(calls=[MARKER, MARKER]),
        'no evidence': lambda row, events, service: row.pop('evidence'),
    }.items()}


class Layout(unittest.TestCase):
    def test_malformed_row_gets_a_fixed_diagnostic(self):
        for name, row in malformed().items():
            with self.subTest(name):
                try:
                    caught = episode(row)
                except Exception as exc:
                    caught = exc
                self.assertIsInstance(caught, ValueError)
                self.assertNotIn(MARKER, ''.join(traceback.format_exception(caught)))

    def test_episodes_show_credits_and_grades_apart_from_the_reply(self):
        self.assertEqual(dict(logical(*episode(row)) for row in examples()), EXPECTED)

    def test_agent_fields_do_not_depend_on_the_backend(self):
        def agent(row):
            parent, calls = episode(row)
            return [{k: v for k, v in part.items() if k.startswith('arb.agent.')}
                    for part in (parent, *calls)]

        rows = examples()
        self.assertEqual(agent(rows[0]), agent(rows[1]))
        self.assertEqual(agent(rows[2]), agent(rows[3]))

    def test_unknown_word_is_rejected_without_repeating_it(self):
        def set_action(row):
            row['evidence']['events'][1]['decision']['action'] = MARKER

        def set_result(row):
            row['evidence']['service']['calls'][1]['result'] = MARKER

        def set_policy(row):
            row['policy'] = MARKER

        for change in (set_action, set_result, set_policy):
            row = copy.deepcopy(examples()[1])
            change(row)
            with self.subTest(change.__name__), self.assertRaises(ValueError) as caught:
                episode(row)
            self.assertNotIn(MARKER, ''.join(traceback.format_exception(caught.exception)))

    def test_incomplete_evidence_gives_no_count(self):
        row = copy.deepcopy(examples()[1])
        del row['evidence']['service']['effects'][1]
        with self.assertRaisesRegex(ValueError, 'do not match'):
            episode(row)
        row = dict(examples()[1], verification_errors=['x'])
        with self.assertRaisesRegex(ValueError, 'unverified'):
            episode(row)

    def test_missing_sdk_is_named(self):
        code = ("import sys; sys.modules['opentelemetry'] = None\n"
                'from examples.otel_spans import main; raise SystemExit(main())')
        done = subprocess.run([sys.executable, '-B', '-c', code], capture_output=True, text=True, timeout=30)
        self.assertEqual((done.returncode, done.stdout), (2, ''))
        self.assertIn('requirements-opentelemetry.txt', done.stderr)


@unittest.skipUnless(find_spec('opentelemetry') and find_spec('opentelemetry.sdk'),
                     'optional OpenTelemetry SDK is not installed')
class Export(unittest.TestCase):
    def spans(self, rows, *others):
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
        memory = InMemorySpanExporter()
        self.assertEqual(export(rows, *others, memory), 12)
        return memory.get_finished_spans()

    def spans_with_a_failing_exporter(self, rows):
        from opentelemetry.sdk.trace.export import SpanExporter

        class Broken(SpanExporter):
            def export(self, spans):
                # Like an exporter that quotes the request it could not send.
                raise ConnectionError('cannot send ' + spans[0].to_json())

        with self.assertLogs('opentelemetry', logging.ERROR) as logs:
            spans = self.spans(rows, Broken())
        errors = '\n'.join(logging.Formatter().format(r) for r in logs.records)
        self.assertEqual(errors.count('ConnectionError: cannot send'), 12)
        return spans, errors

    def logical_spans(self, spans):
        parents = [s for s in spans if s.parent is None]
        below = {p.context.span_id: [] for p in parents}
        for span in spans:
            if span.parent:
                below[span.parent.span_id].append(span)
        for parent in parents:
            self.assertEqual(parent.name, EPISODE)
            for child in below[parent.context.span_id]:
                self.assertEqual(child.context.trace_id, parent.context.trace_id)
                self.assertEqual(child.name, child.attributes['arb.agent.action'])
        return dict(logical(p.attributes, [c.attributes for c in below[p.context.span_id]])
                    for p in parents)

    def test_four_parents_with_eight_linked_calls(self):
        spans = self.spans(examples())
        self.assertEqual(len([s for s in spans if s.parent is None]), 4)
        self.assertEqual(len({s.context.trace_id for s in spans}), 4)
        self.assertEqual(self.logical_spans(spans), EXPECTED)
        text = render(spans)
        self.assertEqual(text.count('ledger effects 1'), 3)
        self.assertEqual(text.count('ledger effects 2'), 1)

    def test_marker_stays_out_of_spans_and_of_a_failed_export(self):
        rows = mark(examples(), used=True)
        self.assertIn(MARKER, rows[0]['evidence']['service']['calls'][0]['request']['target'])
        spans, errors = self.spans_with_a_failing_exporter(rows)
        self.assertNotIn(MARKER, errors)
        for span in spans:
            self.assertNotIn(MARKER, span.to_json())
            self.assertEqual((span.events, span.links, span.status.description), ((), (), None))
        self.assertEqual(self.logical_spans(spans), EXPECTED)

    def test_active_caller_span_stays_out(self):
        from opentelemetry.trace import (NonRecordingSpan, SpanContext, TraceFlags, TraceState,
                                         use_span)
        caller = SpanContext(0xa1, 0xb2, is_remote=True, trace_flags=TraceFlags(TraceFlags.SAMPLED),
                             trace_state=TraceState([('tenant', MARKER)]))
        with use_span(NonRecordingSpan(caller)):
            spans, errors = self.spans_with_a_failing_exporter(examples())
        roots = {s.context.span_id: s.context.trace_id for s in spans if s.parent is None}
        self.assertEqual(len(roots), 4)
        self.assertEqual(len(set(roots.values())), 4)
        below = [s for s in spans if s.parent]
        self.assertEqual(len(below), 8)
        for span in below:
            self.assertEqual(roots[span.parent.span_id], span.context.trace_id)
        self.assertEqual(self.logical_spans(spans), EXPECTED)
        self.assertEqual(render(spans).count('strict recovery'), 4)
        for span in spans:
            self.assertNotIn(MARKER, span.to_json())
        self.assertNotIn(MARKER, errors)

    def test_malformed_row_sends_nothing(self):
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
        for name, row in malformed().items():
            memory = InMemorySpanExporter()
            with self.subTest(name):
                try:
                    export([*examples(), row], memory)
                except Exception as exc:
                    self.assertIsInstance(exc, ValueError)
                self.assertEqual(memory.get_finished_spans(), ())

    def test_environment_adds_nothing_and_drops_nothing(self):
        settings = {'OTEL_RESOURCE_ATTRIBUTES': 'user=' + MARKER, 'OTEL_SERVICE_NAME': MARKER,
                    'OTEL_TRACES_SAMPLER': 'always_off'}
        with patch.dict('os.environ', settings):
            spans = self.spans(examples())
        self.assertEqual(self.logical_spans(spans), EXPECTED)
        self.assertNotIn(MARKER, json.dumps([json.loads(s.to_json()) for s in spans]))

    def test_no_global_tracer_and_an_error_when_spans_are_lost(self):
        from opentelemetry import trace
        before = trace.get_tracer_provider()
        with patch('builtins.print') as shown:
            self.assertEqual(main(), 0)
            self.assertIn('blind-retry / append', shown.call_args.args[0])
            with patch.dict('os.environ', {'OTEL_SDK_DISABLED': 'true'}):
                self.assertEqual(main(), 1)
            self.assertIn('Only 0 of 12', shown.call_args.args[0])
        self.assertIs(trace.get_tracer_provider(), before)


if __name__ == '__main__':
    unittest.main()
