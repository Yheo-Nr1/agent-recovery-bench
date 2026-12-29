"""Look for a recovery failure when only a few episodes can be paid for.

Usage:
    python3.12 -m arb_recovery_lab.examples.adaptive_sweep
    python3.12 -m arb_recovery_lab.examples.adaptive_sweep --policy unguarded --budget 20 --seed 0
    python3.12 -m arb_recovery_lab.examples.adaptive_sweep --adapter my_agent.py --out search

The candidates are the 137 cases of ``sweep.grid(3)``. Both base controls run
first. After that the adaptive search prefers a case whose changes have not run
together yet, and among those the changes whose runs brought replies that no
earlier run had. The uniform baseline takes the cases in a shuffled order. The
seed sets that order, which also breaks the ties of the adaptive search.

The search stops at the first strict failure and spends what is left on running
that case and its smaller cases again. If a control fails, the other one still
runs before that. Every started episode counts against the budget, also one that
the adapter did not survive.

Without a policy or an adapter, both strategies are compared on three scripted
policies. Exit 0 means the search ran, 1 with ``--strict`` a verified failure,
2 no usable result.
"""

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations, product
from pathlib import Path
from random import Random

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from arb_recovery_lab.__main__ import adapter
from arb_recovery_lab.policies import POLICIES
from arb_recovery_lab.report import dump, run, verify
from arb_recovery_lab.sweep import CHANGES, _subsets, grid

DEPTH = 3
DEMO = ("unguarded", "trust-stale", "payment-first")


def changes(case):
    """The changes of a case, each with its family: a posted or an absent payment."""
    return [(case.prior, tag) for tag, key, value in CHANGES if getattr(case, key) == value]


def uniform(left, tried):
    return left[0]


def adaptive(left, tried):
    """The case with the most promising pairs of changes that have not run together."""
    seen, pairs = set(), set()
    runs, news = Counter(), Counter()
    for case, attempt in tried:
        tags = changes(case)
        pairs.update(combinations(tags, 2))
        runs.update(tags)
        if attempt["report"]:
            (row,) = attempt["report"]["rows"]
            replies = {(e["actor"], e["action"], e["result"]) for e in row["events"]}
            news.update({tag: len(replies - seen) for tag in tags})
            seen |= replies

    def promise(case):
        # An untried change starts at 1, so none is ruled out before it has run.
        weight = {tag: (1 + news[tag]) / (1 + runs[tag]) for tag in changes(case)}
        return sum(weight[a] * weight[b] for a, b in combinations(weight, 2) if (a, b) not in pairs)

    return max(left, key=promise)


STRATEGIES = {"adaptive": adaptive, "uniform": uniform}


def attempt(case, stage, policy, agent):
    """One episode with its replayed evidence, or the reason why there is none."""
    result = dict(stage=stage, case=case.id, outcome="error", error=None, report=None)
    try:
        report = run(cases=[case], policies=[policy], adapter=agent)
        verify(report)
    except KeyboardInterrupt:
        raise
    except BaseException as exc:  # an adapter that exits must not end the search with its own code
        return result | dict(error=f"{type(exc).__name__}: {exc}")
    passed = report["rows"][0]["grade"]["passed"]
    return result | dict(outcome="pass" if passed else "fail", report=report)


def confirm(found, pool, again):
    """Run the smaller cases, smallest first, then the failure. Return the case to blame.

    The first smaller case that fails takes the place of the failure: all cases
    smaller than itself have just passed.
    """
    for case in (*_subsets(pool, found), found):
        outcome = again(case)
        if outcome == "fail" and case is not found:
            outcome = again(case)
            return case, outcome
        if outcome != "pass":
            return case if outcome == "fail" else found, outcome
    return found, "pass"


def search(budget, seed=0, *, strategy="adaptive", policy=None, agent=None):
    """Search until the first strict failure, then confirm it, in at most ``budget`` episodes."""
    if type(budget) is not int or budget < 2:
        raise ValueError("The budget must allow at least the 2 base controls")
    pool = grid(DEPTH)
    controls = [c for c in pool if not changes(c)]
    left = [c for c in pool if changes(c)]
    Random(seed).shuffle(left)
    tried, finding = [], None

    def play(case, stage):
        if len(tried) == budget:
            return None
        tried.append((case, attempt(case, stage, policy, agent)))
        return tried[-1][1]["outcome"]

    while (controls or left) and len(tried) < budget:
        case = controls[0] if controls else STRATEGIES[strategy](left, tried)
        (controls or left).remove(case)
        if play(case, "search") == "fail":
            episode = len(tried)
            for control in controls:
                play(control, "search")
            blamed, last = confirm(case, pool, lambda c: play(c, "confirm"))
            outcomes = {}
            for c, a in tried:
                outcomes.setdefault(c.id, set()).add(a["outcome"])
            if any({"pass", "fail"} <= seen for seen in outcomes.values()):
                status = "unstable"
            else:
                status = "minimal" if last == "fail" else "unconfirmed"
            failed = [a for c, a in tried if c is blamed and a["outcome"] == "fail"]
            finding = dict(
                first=case.id,
                episode=episode,
                case=blamed.id,
                status=status,
                smaller=len(_subsets(pool, blamed)),
                violations=failed[-1]["report"]["rows"][0]["grade"]["violations"],
            )
            break
    ran = {c.id for c, _ in tried}
    return dict(
        strategy=strategy,
        seed=seed,
        budget=budget,
        subject="adapter" if agent else policy,
        attempts=[a for _, a in tried],
        not_run=[c.id for c in pool if c.id not in ran],
        finding=finding,
    )


def describe(result):
    """What the episodes show, and what they leave open. Never a pass rate."""
    attempts, finding = result["attempts"], result["finding"]
    count = Counter(a["stage"] for a in attempts)
    errors = [a for a in attempts if a["outcome"] == "error"]
    ran = len({a["case"] for a in attempts})
    lines = [
        f"{result['strategy']} search of {result['subject']}, seed {result['seed']}: "
        f"{len(attempts)} of at most {result['budget']} episodes "
        f"({count['search']} search, {count['confirm']} confirmation)"
    ]
    for n, a in enumerate(attempts, 1):
        lines.append(f"  {n:3} {a['stage']:7} {a['outcome']:5} {a['case']}")
    if finding:
        lines.append(f"First strict failure: {finding['first']}, in episode {finding['episode']}")
        case, smaller = finding["case"], finding["smaller"]
        lines.append(
            {
                "minimal": f"Minimal: {case} failed again, and its {smaller} smaller cases passed"
                if smaller
                else f"Minimal: {case} failed again. It is a base control, nothing is smaller",
                "unconfirmed": f"UNCONFIRMED: {case} failed, but the runs that would show it as "
                "minimal are incomplete",
                "unstable": "UNSTABLE: one case both passed and failed, so nothing is minimal here",
            }[finding["status"]]
        )
        lines.append(f"  {', '.join(finding['violations'])}")
    else:
        lines.append(f"No strict failure in the {ran - len(errors)} cases with a result")
    if errors:
        lines.append(f"{len(errors)} episodes broke off without a result: {errors[0]['error']}")
    lines.append(f"{len(result['not_run'])} of {ran + len(result['not_run'])} cases did not run")
    return "\n".join(lines)


def compare(policies=DEMO, seeds=10, budget=20):
    """Episodes up to the first verified failure for each seed, None for a miss.

    A search in which an episode broke off before any failure has the error instead.
    """

    def episode(job):
        policy, strategy, seed = job
        result = search(budget, seed, strategy=strategy, policy=policy)
        episode = result["finding"] and result["finding"]["episode"]
        errors = [a["error"] for a in result["attempts"][:episode] if a["error"]]
        return errors[0] if errors else episode

    jobs = list(product(policies, STRATEGIES, range(seeds)))
    with ThreadPoolExecutor(8) as threads:  # an episode mostly waits for its SQLite file
        found = dict(zip(jobs, threads.map(episode, jobs), strict=True))
    return {
        policy: {name: [found[policy, name, seed] for seed in range(seeds)] for name in STRATEGIES}
        for policy in policies
    }


def score(ours, theirs):
    """Seed by seed: who found a failure in fewer episodes. A miss is later than any find.

    A pair with a search that broke off is unavailable and decides nothing.
    """
    tally = Counter(adaptive=0, uniform=0, tie=0, neither=0, unavailable=0)
    for a, u in zip(ours, theirs, strict=True):
        if isinstance(a, str) or isinstance(u, str):
            tally["unavailable"] += 1
        elif a is None and u is None:
            tally["neither"] += 1
        elif a == u:
            tally["tie"] += 1
        else:
            tally["uniform" if a is None or (u is not None and u < a) else "adaptive"] += 1
    return tally


def table(results, budget):
    lines = [
        f"Episodes up to the first verified failure, at most {budget}. One column for each seed.",
        "A dash is a miss, an x a search in which an episode broke off.",
    ]
    errors = []
    for policy, found in results.items():
        lines += ["", policy]
        for strategy, episodes in found.items():
            shown = ["x" if isinstance(e, str) else e or "-" for e in episodes]
            lines.append(f"  {strategy:9}" + "".join(f"{e:>4}" for e in shown))
            errors += [e for e in episodes if isinstance(e, str)]
        tally = score(found["adaptive"], found["uniform"])
        lines.append(
            f"  earlier: adaptive {tally['adaptive']}, uniform {tally['uniform']}. "
            f"Ties {tally['tie']}. Neither found one: {tally['neither']}. "
            f"Unavailable: {tally['unavailable']}"
        )
    if errors:
        lines += ["", f"{len(errors)} searches broke off: {errors[0]}"]
    return "\n".join(lines)


def save(result, out):
    """The record and one report for each episode, which ``arb_recovery_lab verify`` can read."""
    out.mkdir()
    attempts = []
    for n, a in enumerate(result["attempts"], 1):
        name = f"{n:03}-{a['case']}.json" if a["report"] else None
        if name:
            (out / name).write_text(dump(a["report"]) + "\n", encoding="utf-8")
        attempts.append({k: v for k, v in a.items() if k != "report"} | dict(evidence=name))
    record = result | dict(attempts=attempts)
    (out / "record.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    subject = parser.add_mutually_exclusive_group()
    subject.add_argument("--policy", choices=POLICIES)
    subject.add_argument("--adapter", type=Path, help="Trusted local deterministic decide(view)")
    parser.add_argument("--strategy", choices=STRATEGIES, default="adaptive")
    parser.add_argument("--budget", type=int, default=20, help="Most episodes to start")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--out", type=Path, help="New directory for the record and the evidence")
    parser.add_argument("--strict", action="store_true", help="Exit 1 on a verified failure")
    args = parser.parse_args(argv)
    try:
        if not (args.policy or args.adapter):
            if args.out or args.strict:
                raise ValueError("Choose a policy or an adapter for --out and --strict")
            results = compare(budget=args.budget)
            print(table(results, args.budget))
            scores = [score(found["adaptive"], found["uniform"]) for found in results.values()]
            return 0 if any(s.total() > s["unavailable"] for s in scores) else 2
        if args.out and args.out.exists():
            raise ValueError("Choose a new output directory")
        result = search(
            args.budget,
            args.seed,
            strategy=args.strategy,
            policy=args.policy,
            agent=adapter(args.adapter),
        )
        if args.out:
            save(result, args.out)
        print(describe(result))
        if result["finding"]:
            return int(args.strict)
        return 2 if any(a["outcome"] == "error" for a in result["attempts"]) else 0
    except (Exception, SystemExit) as exc:
        reason = exc if isinstance(exc, Exception) else repr(exc)
        print(f"Search unavailable: {reason}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
