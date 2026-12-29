# Check required recovery cases in GitHub Actions

Use [the composite action](../action.yml) with Python 3.12+ and one saved rc3 simulator report. It validates evidence offline and runs no adapter. It does not accept Lab or AGENT results.

Set the repository variable `ARB_SHA` to a reviewed 40-character ARB commit containing the action. This example checks out that revision in `arb/` and uses its synthetic adapter as the sample build. To check your own code, build your trusted adapter in this same job and replace the sample adapter path. Keep the [plan](GUIDE.md#require-specific-cases-before-release) under team control. A `custom` label cannot identify a build. Generate a fresh report for every build and never restore the candidate from cache.

~~~yaml
name: Recovery check
on: [push]
permissions:
  contents: read
jobs:
  recovery:
    runs-on: ubuntu-latest
    steps:
      - name: Require a pinned revision
        env:
          ARB_SHA: ${{ vars.ARB_SHA }}
        run: '[[ "$ARB_SHA" =~ ^[0-9a-f]{40}$ ]]'
      - uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803
        with:
          repository: ankitgoelcmu/agent-recovery-bench
          ref: ${{ vars.ARB_SHA }}
          path: arb
          persist-credentials: false
      - uses: actions/setup-python@ece7cb06caefa5fff74198d8649806c4678c61a1
        with:
          python-version: "3.12"
      - name: Create this build's report
        working-directory: arb
        run: |
          cat > "$RUNNER_TEMP/plan.json" <<'JSON'
          {
            "seed": 42,
            "versions": {"implementation":"1.0.0rc3","report_schema":"1.0.0","dataset":"1.0.0","scoring":"1.0.0"},
            "required_cases": ["refund/combined/full/withheld/done/append"]
          }
          JSON
          python -m recovery_bench run --seed 42 --workflow refund --suite combined \
            --adapter examples/examples_policy.py --out "$RUNNER_TEMP/candidate.json"
      - uses: ./arb
        id: recovery
        with:
          plan: ${{ runner.temp }}/plan.json
          candidate: ${{ runner.temp }}/candidate.json
          junit: ${{ runner.temp }}/arb-junit.xml
~~~

The outputs are `exit-code` and `verdict`. Keep this step required. The job fails on 1 or 2. Only verified required cases go into local JUnit XML. Use a new path each time. Nothing is uploaded.

For an optional comparison, set `baseline` to a saved report with the same seed, versions and case selection. New failures across that selection appear separately. Only required cases decide the grade. An incompatible comparison makes the run invalid.

| Try in a fresh job | Exit | Verdict | Required case |
|---|---|---|---|
| Run the workflow above | 0 | pass | One refund |
| Replace the adapter option with `--policy blind-retry` and supply an earlier blind-retry baseline | 1 | fail | Duplicate refund, zero new failures |
| Keep the sample adapter and change `--suite combined` to `--suite blackout` | 2 | invalid | Required case missing, no XML |
| Run the action under Python 3.11 after preparing a valid report | 2 | invalid | Summary says **invalid run**, no XML |

The [consumer jobs](https://github.com/ankitgoelcmu/agent-recovery-bench/blob/main/.github/workflows/offline.yml) run all four controls on GitHub. Only the test jobs continue after an expected failure. The action reports **invalid run** before reading evidence on Python older than 3.12.

Run `python -m unittest tests.test_recovery_action` from a checkout to reproduce these outcomes offline.
