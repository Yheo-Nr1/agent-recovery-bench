# Changes

## Unreleased

- [ARB-GATE](https://github.com/ankitgoelcmu/agent-recovery-bench/pull/65) checks a saved rc3 simulator report against a required case list offline. It distinguishes failed cases from missing or invalid evidence.
- [ARB-AGENT](https://github.com/ankitgoelcmu/agent-recovery-bench/issues/59) runs a scripted model in two fresh MCP sessions with identical starting evidence. It saves the Lab verdicts together and marks the pair incomplete if either session breaks. These results stay separate from rc3 scores.
- [@Nitjsefnie](https://github.com/Nitjsefnie) added checks for [payment status claims](https://github.com/ankitgoelcmu/agent-recovery-bench/pull/66), [lost notification receipts](https://github.com/ankitgoelcmu/agent-recovery-bench/pull/62) and [approval expiry after a pause](https://github.com/ankitgoelcmu/agent-recovery-bench/pull/64).
- [@Nitjsefnie](https://github.com/Nitjsefnie) included the Lab guides in the source archive and added [offline checks for the archive and installed wheel](https://github.com/ankitgoelcmu/agent-recovery-bench/pull/68).
- [@Brilliancoder](https://github.com/Brilliancoder) added [gallery export tests](https://github.com/ankitgoelcmu/agent-recovery-bench/pull/67) to verify that edited files stay intact and invalid filenames are rejected.
- [Chhayank Jain](https://github.com/chhayankjain) contributed [12 optional AgentProbe tests](https://github.com/ankitgoelcmu/agent-recovery-bench/pull/45) for a refund whose confirmation is lost and whose status checks time out. The tests catch an unsafe retry even when the customer receives exactly one refund. [Run the suite offline](https://github.com/ankitgoelcmu/agent-recovery-bench/blob/main/docs/TESTING.md#optional-agentprobe) from the source checkout. These cases are outside the published scores.

## 1.0.0rc3

- Introduce the benchmark through a lost refund receipt and show how to compare recovery policies in the playground, notebook and CLI.
- Add package search terms and direct links to the online tools. Document how to cite rc3 and the archived rc2 traces separately.
- Retain support for rc2, rc1 and 0.4.1 reports and plans. The dataset, prompts, policies, scoring and report schema are unchanged.

## 1.0.0rc2

- Fix documentation and example links on PyPI. Add a regression test for package description links.
- Add a standalone example for PyPI users and versioned project links.
- Keep 1.0.0rc1 and 0.4.1 plans and reports compatible. Scoring, prompts and scenarios are unchanged.

## 1.0.0rc1

- Add `arb demo` and `arb demo --json` for matched simulated refunds, plus five regression tests.
- Bundle a developer quickstart, policy walkthrough, offline checks, optional restart verification and an aggregate worked example.
- Preserve the 0.4.1 benchmark contract. Dataset, scoring, report schema, prompt and experiment format stay at 1.0.0. New plans use the candidate implementation version. Validation accepts both exact version bundles.

## 0.4.1

- Check pinned response identity and envelope completeness. Stop new reservations after provider failures.

## Earlier versions

- 0.4 added model plans, mock profiles, local providers and response replay.
- 0.3 expanded to the 240-case grid and added independent report checks.
- The original simulator and restart scripts retain their own report formats.
