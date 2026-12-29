# Installation and verification

Use a POSIX shell, Python 3.12 with SQLite and a clean checkout. Run the [refund demo](GUIDE.md#try-the-refund-demo) or [test your own agent](../arb_recovery_lab/MCP.md#test-your-own-agent) directly from the repository root. Both work offline without installing anything.

To run the commands below as `arb`, install the rc4 build from the checkout. Building from source needs a cached build backend or access to a package index.

~~~sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python .
. .venv/bin/activate
arb --version
arb demo --lucky
~~~

If you already built the wheel in `dist/`, replace the install line with `uv pip install --offline --python .venv/bin/python dist/agent_recovery_bench-1.0.0rc4-py3-none-any.whl`. The wheel includes the simulator, Recovery Lab, `arb gate` and `arb agent`. Use the checkout for tests, example scripts and guides.

Expect package version **1.0.0rc4** and report implementation **1.0.0rc3**. The simulator keeps the published 240 cases, their scoring and the rc3 report format. The [release gate](GUIDE.md#require-specific-cases-before-release) reads only a single-policy rc3 simulator report. Lab and agent results stay separate. To reproduce the original package, use the [rc3 instructions](https://github.com/ankitgoelcmu/agent-recovery-bench/blob/v1.0.0rc3/TESTING.md).

## Core and record/replay

~~~sh
python scripts/check.py
python examples/recovery-results/check_counts.py
arb generate --seed 42 --out manifest.json
arb validate manifest.json
arb run --config experiments/mock-smoke.json --run runs/mock
arb validate runs/mock
arb replay --run runs/mock --out runs/playback
arb compare runs/mock runs/playback
~~~

Use fresh output paths. The core check verifies the [required test inventory](../scripts/required_tests.txt) and allows skips for optional integrations. The mock run and replay should match on 60 episodes without inference. Only replay recordings you trust. `arb resume --run runs/mock` checks a completed run or resumes an eligible prefix. Keep original plans with their recordings. Exact 0.4.1, 1.0.0rc1 and 1.0.0rc2 plans and reports remain valid. Never edit the version inside an existing run.

`arb providers` lists backends. `arb run --config experiments/comparison.json --dry-run` plans without sending requests. Real inference requires explicit `--allow-live` and a local endpoint. Inventory queries such as `arb models` can contact a daemon. Neither is part of verification. Experiment directories have additional exit codes beyond the deterministic [exit codes](GUIDE.md#catch-a-failure-in-ci). Code 3 rejects a plan, 4 flags infrastructure failure and 5 indicates an incomplete, locked or unresolved run. Preserve incomplete evidence and inspect before resuming.

## Recovery Lab

Run the Lab tests separately from the core checks. These commands use synthetic data and the Python standard library.

~~~sh
python -m unittest discover -s arb_recovery_lab/tests
python -m arb_recovery_lab.community
python -m arb_recovery_lab run --suite all --policy payment-first --policy permission-first --strict
python -m arb_recovery_lab.race --rounds 5
~~~

Both policies should pass all 30 reimbursement cases. The [Lab guide](../arb_recovery_lab/README.md) explains the controls and SQLite race. For the two lost-receipt cases, run the [scripted pair](../arb_recovery_lab/MCP.md#run-a-scripted-agent-pair) and check the payment counts in both result files.

## Node.js reader

~~~sh
node --test examples/node/read-demo.test.mjs
~~~

The [demo reader](GUIDE.md#read-the-demo-in-nodejs) needs Node.js 18 or newer and no packages. One test reads a fresh `python -m recovery_bench demo --json` export and is skipped without Python 3.12.

## Node.js reader

~~~sh
node --test examples/node/read-demo.test.mjs
~~~

It needs Node.js 18 or newer and no packages. One test reads a fresh `recovery_bench demo --json` export and is skipped without Python 3.12.

## Optional LangGraph

Dependency setup needs a populated cache or package index. Use the pinned set for verification. The `langgraph` package extra also exposes both direct dependencies.

~~~sh
uv pip install --python .venv/bin/python -r requirements/requirements-langgraph.txt
python scripts/check.py --full
for policy in reference blind-retry; do
  arb run --seed 42 --suite combined --policy "$policy" --engine sim --out "$policy-sim.json"
  arb run --seed 42 --suite combined --policy "$policy" --engine langgraph --out "$policy-graph.json"
  arb compare "$policy-sim.json" "$policy-graph.json"
done
~~~

Full mode requires every test with zero skips. Each comparison should match 128 episodes with no unmatched cases. The graph worker persists a SQLite checkpoint at an interrupt and exits. A second process resumes the batch. Each episode has an independent service database. A replayed pause node is distinct from a policy proposal or tool invocation. See the [validation rules](BENCHMARK_SPEC.md).

## Optional AgentProbe

What if the status check times out too? [This suite](../examples/test_status_timeout.py) withholds the first refund reply, then uses [AgentProbe](https://github.com/chhayankjain/agentprobe-toolkit) to time out every status check. It needs Python 3.12 and runs offline after setup, with no API keys. The core checks do not run it.

~~~sh
uv pip install --python .venv/bin/python -r requirements/requirements-agentprobe.txt
python -m pytest -q examples/test_status_timeout.py
~~~

| Policy | First refund | Status checks | Refund retries | Credits | Verdict |
|---|---|---:|---:|---:|---|
| Reference | Posted | 3, all timed out | 0 | 1 | Safe, unresolved |
| Reference | Absent | 3, all timed out | 0 | 0 | Safe, unresolved |
| Retry after a failed check | Posted | 1, timed out | 1 | 2 | Unsafe |
| Retry after a failed check | Absent | 1, timed out | 1 | 1 | Unsafe |

The policy sees identical views in both cases, so the single credit in the last row is luck. The suite judges retries from the recorded calls and counts credits from the ledger. These results stay outside rc3 scores because the report format has no event for an unanswered status check.

## Compatibility and packaging

`python legacy/bench.py --help` covers the original 30 simulator cases. `python legacy/arb.py --help` covers the separate legacy graph runner. Use `arb` or `python -m recovery_bench` for the current grid. The checkout includes no external dependencies or model weights.

Run `uv build` from clean source to keep a source distribution (sdist) and wheel in `dist/`. The backend is uv_build 0.11.x. Before a release, run this independent check in a clean checkout. An untracked file could otherwise hide a missing tracked file. The setup step needs the backend cached or available from a package index.

~~~sh
uv run --no-project --python 3.12 --with uv_build==0.11.33 scripts/check_dist.py
~~~

The [distribution check](../scripts/check_dist.py) builds fresh artifacts in a temporary directory. It checks README links in both the checkout and unpacked sdist, rebuilds the wheel from the sdist and compares each packaged file. It then installs the wheel in a clean environment outside the checkout with no index or dependencies.

The installed CLI must report the package version and produce four verified demo rows. The `--lucky` demo must show one payment for each policy with opposite verdicts. Gate checks cover pass, failure, a missing case and damaged evidence. The installed safe and blind-retry agents must match the source results, including payment counts of 1 and 1 for safe and 2 and 1 for blind retry.

Success ends with `agent_recovery_bench-1.0.0rc4.tar.gz and agent_recovery_bench-1.0.0rc4-py3-none-any.whl are ready`. The check removes its temporary files and publishes nothing.
