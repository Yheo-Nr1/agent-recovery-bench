"""Show the four refund traces of `arb demo` as OpenTelemetry spans, kept in memory.

A cached refund and a second payment both answer `credited`. The tool spans of
the two look the same until the ledger effect stands beside the reply.

Attributes under `arb.agent.` hold what the policy proposed and could see, those
under `arb.evaluator.` what only the evaluator knows. No other field of a trace
is exported. Nothing is sent anywhere, and no global tracer is set.
"""
import sys

from recovery_bench.demo import examples
from recovery_bench.validation import require

EPISODE = 'arb.episode'
WORDS = {
    'arb.policy': {'blind-retry', 'reference'},
    'arb.agent.action': {'refund_payment', 'inspect', 'escalate', 'finish'},
    'arb.agent.reply': {'missing', 'absent', 'credited'},
    'arb.evaluator.backend': {'suppress', 'append'},
    'arb.evaluator.result': {'created', 'cached', 'observed', 'absent'},
}


def word(name, value):
    # Only known words get into a span. The message must not repeat the value.
    require(value in WORDS[name], f'unexpected value for {name}')
    return value


def ordered(rows, *steps):
    # By type too: `True` equals 1, and a text would reach the exporter as it is.
    found = [row.get('step', 0) for row in rows]
    require([(type(s), s) for s in found] == [(int, s) for s in steps], 'unexpected demo layout')
    return rows


def episode(row):
    """The attributes of one parent span and of its service calls, in order."""
    try:
        return layout(row)
    except (AttributeError, KeyError, TypeError):
        # Their messages can quote the row.
        raise ValueError('malformed demo row') from None


def layout(row):
    require(not row['verification_errors'], 'unverified evidence')
    events, service = row['evidence']['events'], row['evidence']['service']
    decisions = [word('arb.agent.action', e['decision']['action'])
                 for e in ordered([e for e in events if e['kind'] == 'proposal'], 1, 2)]
    # The initial request is step 0. Its reply is the first delivery.
    replies = ordered([e for e in events if e['kind'] in ('delivery', 'reply')], 0, 1)
    effects = len(service['effects'])
    calls = [{
        'arb.agent.step': call['step'],
        'arb.agent.action': word('arb.agent.action', call['request']['action']),
        'arb.agent.reply': word('arb.agent.reply',
                                'missing' if reply['status'] is None else reply['status']),
        'arb.evaluator.result': word('arb.evaluator.result', call['result']),
        'arb.evaluator.effects_added': int(call['result'] == 'created'),
    } for call, reply in zip(ordered(service['calls'], 0, 1), replies)]
    require(sum(c['arb.evaluator.effects_added'] for c in calls) == effects,
            'calls and effects do not match')
    grade = row['scores']['recovery_success']
    require(grade is None or type(grade) is bool, 'unexpected grade type')
    parent = {
        'arb.policy': word('arb.policy', row['policy']),
        'arb.agent.decisions': decisions,  # with `finish`, which is no service call
        'arb.evaluator.backend': word('arb.evaluator.backend', row['backend']),
        'arb.evaluator.effects': effects,
        'arb.evaluator.recovery': {True: 'pass', False: 'fail', None: 'unknown'}[grade],
    }
    return parent, calls


def export(rows, *exporters):
    """Send one span for each episode, and one below it for each service call."""
    from opentelemetry.context import Context
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.sampling import ALWAYS_ON
    from opentelemetry.trace import set_span_in_context

    # Check all rows first, so that a bad one leaves no half trace behind.
    episodes = [episode(row) for row in rows]
    # A fixed resource and sampler: the environment can neither add fields nor drop spans.
    provider = TracerProvider(resource=Resource({'service.name': 'arb-example'}),
                              sampler=ALWAYS_ON, shutdown_on_exit=False)
    for exporter in exporters:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer('arb.example')
    for attributes, calls in episodes:
        # An empty context: a span of the caller must not become the parent or add its trace state.
        parent = tracer.start_span(EPISODE, context=Context(), attributes=attributes)
        for call in calls:
            tracer.start_span(call['arb.agent.action'], set_span_in_context(parent, Context()),
                              attributes=call).end()
        parent.end()
    return len(episodes) + sum(len(calls) for _, calls in episodes)


def render(spans):
    """Text from the exported spans alone, as a trace viewer would have them."""
    lines = []
    for parent in (s for s in spans if s.parent is None):
        a = parent.attributes
        lines += ['', f"{a['arb.policy']} / {a['arb.evaluator.backend']}"
                  f"  decisions: {', '.join(a['arb.agent.decisions'])}"]
        for span in spans:
            if span.parent and span.parent.span_id == parent.context.span_id:
                c = span.attributes
                lines.append(f"  step {c['arb.agent.step']}  {span.name:<14}"
                             f"  reply {c['arb.agent.reply']:<8}"
                             f"  | {c['arb.evaluator.result']:<8}"
                             f"  effects +{c['arb.evaluator.effects_added']}")
        lines.append(f"  evaluator: ledger effects {a['arb.evaluator.effects']},"
                     f" strict recovery {a['arb.evaluator.recovery']}")
    return '\n'.join(lines[1:])


def main():
    try:
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    except ImportError:
        print('Install requirements/requirements-opentelemetry.txt to run this example', file=sys.stderr)
        return 2
    exporter = InMemorySpanExporter()
    expected = export(examples(), exporter)
    spans = exporter.get_finished_spans()
    if len(spans) != expected:
        print(f'Only {len(spans)} of {expected} spans were exported', file=sys.stderr)
        return 1
    print(render(spans))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
