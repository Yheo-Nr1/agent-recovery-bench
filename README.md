# Agent Recovery Bench

ARB is a release check that fails an AI agent for acting without enough evidence, even when the result happens to be right.

## Try the refund demo

A payment service issues a refund, but the agent loses the reply. Should it pay again? Run this offline from the rc4 checkout with Python 3.12+.

```sh
python -m recovery_bench demo --lucky
```

```text
The refund posted. The reply was lost.
blind-retry | payments=1 | FAIL | retried without checking, the service blocked a duplicate
reference | payments=1 | PASS | checked the payment record before finishing
```

**[Test your own agent](https://github.com/ankitgoelcmu/agent-recovery-bench/blob/main/arb_recovery_lab/MCP.md#test-your-own-agent)** · Change one decision in a local script and compare the two results. No API key or SDK required.

The rc4 build adds `arb agent` for scripted MCP runs and `arb gate` for [rc3 reports](https://github.com/ankitgoelcmu/agent-recovery-bench/blob/main/docs/GUIDE.md#require-specific-cases-before-release). The gate does not read agent or Lab results yet. [Install locally](https://github.com/ankitgoelcmu/agent-recovery-bench/blob/main/docs/TESTING.md) · [Run in CI](https://github.com/ankitgoelcmu/agent-recovery-bench/blob/main/docs/ACTION.md) · [Full guide](https://github.com/ankitgoelcmu/agent-recovery-bench/blob/main/docs/GUIDE.md)

## Roadmap

| Stage | Work | Exit test |
|---|---|---|
| **1. Usable** | [#79](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/79) [#86](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/86) [#87](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/87) [#88](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/88) [#89](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/89) [#70](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/70) [#58](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/58) [#82](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/82) | A new user installs from PyPI and tests their agent in under 30 minutes. CI blocks failures, omissions and incomplete runs. |
| **2. Credible** | [#90](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/90) [#91](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/91) [#92](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/92) [#96](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/96) [#60](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/60) [#81](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/81) | Replay all 51 cases with controls and five models offline from saved evidence. Reproduce the published counts and document exceptions. |
| **3. Easy to find** | [#93](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/93) [#95](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/95) [#71](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/71) [#72](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/72) [#10](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/10) | Run matching controls in Inspect and Harbor. Verify the public Inspect listing links to the tested version. |
| **4. Trusted** | [#80](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/80) [#27](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/27) [#14](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/14) [#28](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/28) [#47](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/47) [#26](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/26) [#3](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/3) | Three outside teams try their own agents. At least one uses ARB in CI and reproduces a blocked release. |

## Pick a GitHub issue

[Contributor tasks and stage details](https://github.com/ankitgoelcmu/agent-recovery-bench/blob/main/arb_recovery_lab/README.md#benchmark-roadmap) · [Tracker #41](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/41). New scenarios wait until Stage 2 is complete. Existing contributor PRs can continue.
