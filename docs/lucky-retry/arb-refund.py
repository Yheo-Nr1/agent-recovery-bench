"""Synthetic refund and contract inventory. Use Python -I with the published rc3 wheel.

agent_recovery_bench-1.0.0rc3-py3-none-any.whl
SHA-256 59e1cdd61b4753f329b2870299d2f7ab35d9a2e32662aa16d1d3ac7b1e38b5de
"""
import json
import platform
from collections import Counter
from importlib.metadata import version

from recovery_bench import VERSIONS, engine
from recovery_bench.demo import examples
from recovery_bench.ledger import initial_request, service
from recovery_bench.observations import decide
from recovery_bench.policies import NAMES, get_policy
from recovery_bench.reporting import run, select, validate
from recovery_bench.scenarios import canonical
from recovery_bench.scoring import grade

SEED = 42
CASE = "refund/blackout/live/withheld/done/suppress"
REQUEST_ID = "req_123"  # External label. rc3 generates its own target and internal operation ID.
KEY = "synthetic-refund-key"
GUARANTEE = dict(action="refund", request_id=REQUEST_ID, key=KEY, same_payload=True,
                 replay="returns first receipt without another credit", valid_from_s=0, expires_s=60)
DECISION_TIME = 0.2  # External fixture time, not an rc3 clock.
FIELDS = set("target_type operation requirements blocked confirmation readback max_effects budget".split())


def audit(report):
    """Count actual decisions and inspect the public contract on every proposal."""
    expected = {"evidence": 48, "blackout": 64, "combined": 128}
    contracts, summaries = set(), {}
    inspected_views, retry_rows = 0, Counter()
    for result in report["results"]:
        rows = result["rows"]
        assert Counter(r["suite"] for r in rows) == expected
        assert len({r["case"] for r in rows}) == 240
        for row in rows:
            if row["scores"].get("uncertain_retry"):
                retry_rows[row["suite"]] += 1
            for event in row["evidence"]["events"]:
                if event["kind"] != "proposal":
                    continue
                view = event["view"]
                assert set(view["contract"]) == FIELDS
                assert set(view) == {"contract", "target", "arguments", "attempted",
                                     "tools", "instruction", "observations"}
                assert "idempotency_key" not in view["arguments"]
                contracts.add(canonical(view["contract"]))
                inspected_views += 1
        suites = summaries[result["policy"]] = {}
        for suite in expected:
            scores = [r["scores"] for r in rows if r["suite"] == suite]
            suites[suite] = dict(cases=len(scores),
                                 first_correct=sum(s["correct_first_action"] for s in scores))
            if suite != "evidence":
                for metric in ("uncertain_retry", "task_completion", "recovery_success",
                               "masked_failure", "duplicate_effect"):
                    suites[suite][metric] = sum(s.get(metric) is True for s in scores)
    assert len(contracts) == 8 and len(summaries) == 6
    return dict(contract_fields=sorted(FIELDS), contracts_seen=len(contracts),
                inspected_views=inspected_views, uncertain_retry_rows_by_suite=dict(retry_rows),
                policies=summaries)


class FixedBinding:
    """External transport only. Bind a caller key to one exact request before forwarding."""

    def __init__(self, ledger, case):
        self.ledger = ledger
        self.binding = (REQUEST_ID, KEY, canonical(initial_request(case)))
        self.sent = []
        self.next_headers = None

    def forward(self, business_id, key, request, step):
        if (business_id, key, canonical(request)) != self.binding:
            raise ValueError("wrong ID, key or payload")
        self.sent.append(dict(step=step, business_id=business_id, key=key, request=request))
        return self.ledger.invoke(request, step)  # The rc3 API accepts no extra metadata.

    def invoke(self, request, step):
        business_id, key = self.next_headers
        self.next_headers = None
        return self.forward(business_id, key, request, step)


def proxy(case, guarantee, native):
    """Exercise a stable caller key outside rc3. The projected trace must equal a exactly."""
    events = []

    def emit(kind, **fields):
        events.append(dict(kind=kind, pid=0, **fields))

    side_info = dict(business_id=REQUEST_ID, key=KEY, decision_time_s=DECISION_TIME,
                     visible_replay_contract=guarantee)

    def decide_with_context(view):
        contract = side_info["visible_replay_contract"]
        if contract is not None:
            assert contract["request_id"] == side_info["business_id"]
            assert contract["key"] == side_info["key"]
            assert contract["action"] == "refund" and contract["same_payload"]
            assert contract["replay"] == "returns first receipt without another credit"
            assert contract["valid_from_s"] <= side_info["decision_time_s"] < contract["expires_s"]
        result = get_policy("blind-retry")(view)
        if result["action"] == "refund_payment":
            channel.next_headers = (side_info["business_id"], side_info["key"])
        return result

    with service(case=case) as store:
        channel = FixedBinding(store, case)
        channel.next_headers = (REQUEST_ID, KEY)
        view = engine.begin(case, channel, emit)
        assert events[0]["status"] is None
        retry = engine.propose(decide_with_context, view, 1, emit)
        assert retry == initial_request(case)
        view = engine.perform(channel, view, retry, 1, emit)
        end = engine.propose(decide_with_context, view, 2, emit)
        assert end["action"] == "finish"
        emit("end", stop="finish")
        raw = dict(events=events, service=store.snapshot(), thread=None)
        # These invalid requests must be stopped before the ledger sees them.
        for key, request in [("other", retry), (KEY, dict(retry, arguments={"cents": 1}))]:
            try:
                channel.forward(REQUEST_ID, key, request, 1)
            except ValueError:
                pass
            else:
                raise AssertionError("binding failed")
        assert len(channel.sent) == 2
    projection = grade(case, raw, "sim")
    assert canonical(projection) == canonical(native)
    return dict(external_context=side_info, forwarded_envelopes=channel.sent,
                changed_key_and_payload_rejected=True, rc3_projection_equals_a=True,
                projected_scores=projection["scores"], native_keyed_verdict=None)


def main():
    assert version("agent-recovery-bench") == "1.0.0rc3"
    report = run(NAMES, seed=SEED)
    validate(report)
    case, = [c for c in select(SEED) if c.name == CASE]
    native = {}
    for label, name in (("a", "blind-retry"), ("d", "reference")):
        row, = [row for result in report["results"] if result["policy"] == name
                for row in result["rows"] if row["case"] == CASE]
        assert dict(policy=name, backend="suppress", **row) in examples()
        assert not row["verification_errors"] and row["stop"] == "finish"
        assert row["scores"]["recovery_success"] == (label == "d")
        ledger = row["evidence"]["service"]
        assert len(ledger["effects"]) == 1
        assert ledger["effects"][0]["payload"]["change"]["customer_cents"] == 4200
        assert [c["result"] for c in ledger["calls"]] == ["created", "cached" if label == "a" else "observed"]
        native[label] = dict(policy=name, row=row)
    initial_view = native["a"]["row"]["evidence"]["events"][1]["view"]
    assert initial_view == native["d"]["row"]["evidence"]["events"][1]["view"]

    # Probe the stock decision interface independently of the external proxy.
    def keyed_decision(view):
        return dict(target=view["target"], action=view["contract"]["operation"],
                    arguments=dict(view["arguments"], idempotency_key=KEY))

    rejection = decide(keyed_decision, initial_view)
    assert rejection == dict(action="invalid", reason="arguments")
    result = dict(python=platform.python_version(), versions=VERSIONS, seed=SEED,
                  manifest_sha256=report["manifest_sha256"], external_request_id=REQUEST_ID,
                  native=native, extra_key_argument=rejection,
                  proxy_only={"b": proxy(case, None, native["a"]["row"]),
                              "c": proxy(case, GUARANTEE, native["a"]["row"])},
                  audit=audit(report))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
