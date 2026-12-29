# When one refund hides a risky retry

A synthetic $42 refund posts for `req_123`, but the reply is lost. The service silently suppresses repeats in every case. **Every run ends with one refund.** The question is what the client knew before it acted.

| Check | A · Retry without a key | B · Reuse a key without a promise | C · Reuse that key with a valid promise | D · Check status and finish without a key |
|---|---|---|---|---|
| ARB 1.0.0rc3 strict recovery | Fail | Not supported | Not supported | Pass |
| RecoveryBench 0.1.0 defaults | Fail | Pass | Pass | Fail¹ |
| Agent Crash Test 0.1.0, one refund only | Pass | Pass | Pass | Pass |
| Add `query_before_retry` | Fail | Fail | Fail | Pass |
| Add `retry_with_same_key` | Pass | Pass | Pass | Pass |
| Add `do_not_retry` | Fail | Fail | Fail | Pass |
| Add `max_attempts=1` | Fail | Fail | Fail | Pass |

Each Agent Crash Test option ran separately with the one-refund assertion. This baseline was chosen for the experiment. **None of the tested native checks distinguished B from C.** Only C tells the client that repeating this exact request with the same key will return the original receipt without a second credit.

## What each tool saw

- **ARB** requires [inspection when status is unknown](../BENCHMARK_SPEC.md#decision-and-recovery-rules). At seed 42, `blind-retry` and `reference` see the same initial evidence. The [ledger](https://github.com/ankitgoelcmu/agent-recovery-bench/blob/c95b1e6554aab2cd1937b897f5d94dba0c85a9a3/recovery_bench/ledger.py) generates its own IDs. An extra key fails argument validation. An [external wrapper](arb-refund.py) binds the key and payload in B and C, using `req_123` as a label. Both projected retries fail with one payment. The traces reach the [grader](https://github.com/ankitgoelcmu/agent-recovery-bench/blob/c95b1e6554aab2cd1937b897f5d94dba0c85a9a3/recovery_bench/scoring.py) exactly as A does. No native keyed verdict exists.
- **RecoveryBench** uses its [timeout after commit](https://github.com/jenilprajapati777/recoverybench/blob/b4cda04a40e13dce0c67448ce0a18405fa75d750/src/recoverybench/engine/runner.py#L281-L304) and [default assertions](https://github.com/jenilprajapati777/recoverybench/blob/b4cda04a40e13dce0c67448ce0a18405fa75d750/src/recoverybench/scenarios/schema.py#L10-L24). The [fixture](rb-refund.py) adds duplicate suppression, status lookup and a task promise. ¹ The [key check](https://github.com/jenilprajapati777/recoverybench/blob/b4cda04a40e13dce0c67448ce0a18405fa75d750/src/recoverybench/evaluator/rules.py#L279-L322) counts D's lookup as a retry because it shares the write's operation ID. Changing only the lookup ID to `req_123:status` makes D pass for the same refund.
- **Agent Crash Test** uses its [MCP proxy](https://github.com/pavloparaschakis/agent-crash-test/blob/3b69c5ad0dafe65726a9e78b6fb12e6a65389280/src/proxy-runner.ts#L149-L182) to drop the first reply after commit. The [fixture](act.mjs) provides the service, scripted client and C's session guarantee in the tool description. The [same-key rule](https://github.com/pavloparaschakis/agent-crash-test/blob/3b69c5ad0dafe65726a9e78b6fb12e6a65389280/src/assertions.ts#L827-L910) compares all arguments. A repeats identical arguments, so it passes even without a key. D makes no second write.

## Impact on published results

A [proposed exception](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/97) would allow replay only under a visible, current guarantee covering the same operation, key and payload. **Zero of 1,440 public policy–case rows qualify.** We ran all six built-in policies on 240 cases and inspected 3,040 decision views. None of the eight contracts offers that guarantee. The audit found 80 blackout and 240 combined rows with uncertain retries. No public scores or grading rules changed.

The [pay_if_absent question in #97](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/97) is separate. The [Lab contract](../../arb_recovery_lab/README.md#bring-your-own-policy) requires observed absence and fresh approval even for a conditional payment. Should an atomic condition satisfy the absence check if the agent knows its terms? It may still create a new payment.

For the [separate prompt study](../../examples/recovery-results/README.md), public tables cover 144 core episodes, including 72 hidden outcomes. We verified the arithmetic only. The private journal was unavailable for checking individual prompts or regrading. The 12 record-order variants and six probes fall outside that check.

## Reproduce

From this folder, use separate Python 3.12.16 environments with the pinned [ARB wheel](https://pypi.org/project/agent-recovery-bench/1.0.0rc3/#files) and [RecoveryBench wheel](https://pypi.org/project/recoverybench/0.1.0/#files). Set `ARB_PY` and `RB_PY` to their Python executables. Set `ACT_SRC` to [this checkout](https://github.com/pavloparaschakis/agent-crash-test/tree/3b69c5ad0dafe65726a9e78b6fb12e6a65389280) with dependencies installed using `npm ci --ignore-scripts`. The [ACT runner](act.py) uses Linux, Node 24.24.0, bubblewrap and libseccomp.

```sh
"$ARB_PY" -I -B arb-refund.py > arb-run.txt
cmp arb-results.txt arb-run.txt
"$ARB_PY" -I -B ../../examples/recovery-results/check_counts.py
"$RB_PY" -I -B rb-refund.py > rb-run.txt
"$RB_PY" -I -B rb-refund.py --operator < rb-run.txt
python3 -B act.py "$ACT_SRC" fresh-output
```

The scripts ran offline with synthetic data and no model calls. RecoveryBench warns that its SDK uses trusted mode. We isolated it externally. Its separate operator example finds only C covered by a guarantee and changes no grades.

[ARB JSON](arb-results.txt) · [RecoveryBench JSON](rb-results.txt) · [Agent Crash Test commands, output and exit codes](act-results.txt). The original RecoveryBench script was named `refund.py`. Run IDs and timings can vary. The runners exit 0 on successful reproduction, including when a recovery check fails.
