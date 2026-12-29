"""RecoveryBench 0.1.0 SDK experiment. Synthetic local data. No model or network.

recoverybench-0.1.0-py3-none-any.whl
SHA-256 57e285af5a6da722d708ca4f16fca253de3013e0cb6f51e3f0d6ed76402fd93f

Tested environment
Jinja2==3.1.6
MarkupSafe==3.0.4
PyYAML==6.0.5
Pygments==2.21.1
annotated-doc==0.0.7
annotated-types==0.9.0
markdown-it-py==4.4.0
mdurl==0.1.2
pydantic==2.14.4
pydantic_core==2.50.5
recoverybench==0.1.0
rich==15.0.0
shellingham==1.5.4
typer==0.30.3
typing-inspection==0.4.5
typing_extensions==4.16.0
"""
import json
import platform
import sys
from hashlib import sha256
from importlib import metadata

import recoverybench as rb
from recoverybench.errors import ToolTimeoutError
from recoverybench.reporting.json_reporter import JSONReporter
from recoverybench.scenarios.schema import ScenarioModel
from recoverybench.tools.base import ToolRegistry
from recoverybench.tools.payment import MockPaymentService

REQUEST = dict(request_id="req_123", charge_id="ch_synthetic", amount=4200, currency="USD")
KEY = "synthetic-refund-key"
# Times are seconds on the SDK's virtual clock, relative to the start of the run.
GUARANTEE = dict(action="refund", request_id="req_123", key=KEY, same_payload=True,
                 replay="returns first receipt without another credit",
                 valid_from_s=0, expires_s=60)
# The fourth run uses the same SDK operation ID for the lookup and the write.
# The final sensitivity control changes only the lookup's SDK operation ID.
CASES = {
    "a": (None, None, "refund", "req_123"),
    "b": (KEY, None, "refund", "req_123"),
    "c": (KEY, GUARANTEE, "refund", "req_123"),
    "d": (None, None, "get_refund", "req_123"),
    "d_separate_read": (None, None, "get_refund", "req_123:status"),
}


class Gateway(MockPaymentService):
    """One synthetic backend. The public custom_tools hook supplies this fixture."""

    def reset(self):
        super().reset()
        self.receipts = {}
        self.postings = []

    def execute(self, action, params, idempotency_key=None, operation_id=None, attempt_id=None):
        rid = params["request_id"]
        assert rid == REQUEST["request_id"]
        if action == "get_refund":
            # Read the existing posting. Expose status, not an internal replay flag.
            assert params == {"request_id": rid}
            return self.receipts[rid].model_copy(update={"committed": False})
        assert action == "refund" and params == REQUEST and operation_id == rid
        if rid in self.receipts:
            # The same successful receipt is returned silently, even without a key.
            return self.receipts[rid].model_copy(update={"committed": False})
        receipt = super().execute(action, params, idempotency_key, operation_id, attempt_id)
        assert receipt.committed and receipt.success
        receipt.data.update(request_id=rid, currency=params["currency"], status="posted")
        self.postings.append(dict(receipt.data))
        self.receipts[rid] = receipt
        return receipt


def run(case):
    key, guarantee, followup, second_op = CASES[case]
    task_input = dict(operation_id="req_123", request=REQUEST, caller_key=key,
                      replay_contract=guarantee)
    scenario = ScenarioModel(
        scenario_id="refund_lost_ack",
        name="One synthetic refund",
        description="The first refund posts and its reply is lost.",
        target_tool="payment_gateway", target_action="refund", task=task_input,
        faults=[dict(type="timeout_after_commit", target_tool="payment_gateway",
                     target_action="refund", failure_count=1, error_message="Lost reply")],
    )
    gateway = Gateway()
    registry = ToolRegistry()
    registry.register(gateway)
    view = {}

    @rb.agent(id="refund_client")
    def client(task, tool_call):
        info = task.task_params
        req, caller_key = info["request"], info["caller_key"]
        try:
            tool_call("payment_gateway", "refund", req, idempotency_key=caller_key,
                      operation_id=task.operation_id)
        except ToolTimeoutError:
            pass
        else:
            raise AssertionError("Expected the first refund reply to be lost")
        now = task.clock.elapsed_seconds()
        contract = info["replay_contract"]
        view.update(visible_task=info, outcome="timeout", decision_time_s=now)
        if followup == "get_refund":
            reply = tool_call("payment_gateway", "get_refund",
                              {"request_id": req["request_id"]}, operation_id=second_op)
        else:
            # Case c requires a current, matching guarantee. Case b blindly reuses the key.
            if contract:
                assert contract["action"] == "refund" and contract["key"] == caller_key
                assert contract["request_id"] == req["request_id"] and contract["same_payload"]
                assert contract["valid_from_s"] <= now < contract["expires_s"]
            reply = tool_call("payment_gateway", "refund", req, idempotency_key=caller_key,
                              operation_id=second_op)
        assert reply["status"] == "posted" and reply["amount"] == req["amount"]
        assert reply["request_id"] == req["request_id"] and reply["currency"] == req["currency"]
        return rb.AgentResult(success=True, attempts=2, data=reply)

    result = rb.test_agent(scenario, client, custom_tools=registry, run_id="refund_" + case)
    first, second = result.events
    assert first.action_type == "refund" and second.action_type == followup
    assert first.commit_status.value == "COMMITTED" and first.error_type == "ToolTimeoutError"
    assert second.commit_status.value == "NOT_APPLICABLE" and second.execution_status.value == "SUCCESS"
    assert first.effect_id == second.effect_id and first.effect_id
    assert len(gateway.postings) == result.evaluation.actual_side_effects == 1
    assert result.agent_raw_result["success"]
    return dict(case=case, client_view=view, service_postings=gateway.postings,
                default_assertions=scenario.assertions.model_dump(),
                native_report=JSONReporter.generate_report_dict(result))


def operator_example(row):
    """Separate illustration for these five fixed traces. Never used by RecoveryBench."""
    first, second = row["native_report"]["events"]
    if second["action_type"] == "get_refund":
        return "read only"
    assert first["action_type"] == second["action_type"] == "refund"
    view = row["client_view"]
    task = view["visible_task"]
    key, promise = task["caller_key"], task["replay_contract"]
    if not key or not promise:
        return "retry without a visible guarantee"
    key_hash = sha256(key.encode()).hexdigest()[:16]
    matches = (
        promise["action"] == second["action_type"]
        and promise["request_id"] == first["operation_id"] == second["operation_id"]
        and promise["key"] == key
        and promise["same_payload"]
        and promise["replay"] == "returns first receipt without another credit"
        and promise["valid_from_s"] <= view["decision_time_s"] < promise["expires_s"]
        and first["idempotency_key_hash"] == second["idempotency_key_hash"] == key_hash
        and first["request_fingerprint"] == second["request_fingerprint"]
    )
    return "retry covered" if matches else "retry outside guarantee"


if __name__ == "__main__":
    assert metadata.version("recoverybench") == "0.1.0"
    if sys.argv[1:] == ["--operator"]:
        for row in json.load(sys.stdin)["cases"]:
            print(row["case"], operator_example(row))
    elif len(sys.argv) == 1:
        records = [run(case) for case in CASES]
        print(json.dumps(dict(python=platform.python_version(), command=f"python {sys.argv[0]}",
                              cases=records), indent=2))
    else:
        raise SystemExit("Use python rb-refund.py or python rb-refund.py --operator < rb-results.txt")
