# Agent Recovery Bench

ARB is a release check for AI agents that take over unfinished work. Every required case must run, and every action must be backed by what the agent knew.

## Try the refund demo

Start in an empty folder with Python 3.12+ and SQLite. The demo runs offline after installation.

```sh
pip install agent-recovery-bench==1.0.0rc4
arb demo --lucky
```

```text
The refund posted. The reply was lost.
blind-retry | payments=1 | FAIL | retried without checking, the service blocked a duplicate
reference | payments=1 | PASS | checked the payment record before finishing
```

## Test your own agent

```sh
arb agent --init my_agent.py
arb agent --adapter my_agent.py --build-id demo-1 --out result.json
```

The starter is a scripted agent. It gets the same missing receipt twice. In one case the employee was paid. In the other, the payment never posted. The starter checks first and passes both cases with one payment each.

Replace `decide(view)` in `my_agent.py` with your decision logic. Return one of `view["actions"]`. Run the second command again with a new build ID and file name. The starter command never overwrites a file. Only run adapters you trust.

[Try an unsafe edit and fix it](https://github.com/ankitgoelcmu/agent-recovery-bench/blob/main/arb_recovery_lab/MCP.md#test-your-own-agent) · [Run in CI](https://github.com/ankitgoelcmu/agent-recovery-bench/blob/main/docs/ACTION.md) · [Full guide](https://github.com/ankitgoelcmu/agent-recovery-bench/blob/main/docs/GUIDE.md)

**Release checks in rc4.** [`arb gate`](https://github.com/ankitgoelcmu/agent-recovery-bench/blob/main/docs/GUIDE.md#require-specific-cases-before-release) checks only rc3 simulator reports against a separate list of required cases. For `arb agent`, check its exit code directly until [AGENT and Lab gate #86](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/86) lands. Only exit 0 passes.

## Roadmap

| Stage | Work | Exit test |
|---|---|---|
| **1. Usable** | [PyPI release #79](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/79) · [AGENT and Lab gate #86](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/86) | A new user installs from PyPI and tests their agent in under 30 minutes. CI blocks failures, missing cases and incomplete runs. |
| **2. Credible** | [Suite controls #90](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/90) · [Model runner #91](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/91) | Replay 51 cases and their controls for five models from saved evidence. Reproduce the counts and document exceptions. |
| **3. Easy to find** | [Inspect #93](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/93) · [Harbor #95](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/95) | Match the controls in Inspect and Harbor. Verify the Inspect listing points to the tested version. |
| **4. Trusted** | [Team pilots #80](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/80) · [Runtime parity #27](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/27) | Three outside teams try their agents. At least one uses ARB in CI and reproduces a blocked release. |

[All stage tasks](https://github.com/ankitgoelcmu/agent-recovery-bench/blob/main/arb_recovery_lab/README.md#benchmark-roadmap) · [Tracker #41](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/41). New scenarios wait until Stage 2 is complete. Existing contributor PRs can continue.

## Pick a GitHub issue

**Help wanted**

- [Approval expiry #87](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/87) — let a team’s agent resume after approval expires.
- [Suite controls #90](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/90) — pair each recovery case with a run without a fault.
- [Result challenges #96](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/96) — explain how to report a scoring error and challenge a result.
- [Inspect #93](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/93) — run an existing case through Inspect.
