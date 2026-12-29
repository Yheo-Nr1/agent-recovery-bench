"""List strict per-case changes between two saved ARB simulator reports."""
import argparse
from collections import defaultdict
import json

from recovery_bench.gate import by_case, passed
from recovery_bench.reporting import read
from recovery_bench.validation import require


def policy_diff(baseline, candidate):
    before, after = by_case(baseline), by_case(candidate)
    for key in ('versions', 'seed', 'manifest_sha256'):
        require(baseline[key] == candidate[key], f'different {key}')
    require(before.keys() == after.keys(), 'different case selections')

    suites = defaultdict(lambda: dict(regressions=[], improvements=[],
                                      unchanged_passes=[], unchanged_failures=[]))
    for case in sorted(before):
        suite = suites[before[case]['suite']]
        old, new = passed(before[case]), passed(after[case])
        if old == new:
            category = 'unchanged_passes' if new else 'unchanged_failures'
        else:
            category = 'improvements' if new else 'regressions'
        suite[category].append(case)
    return dict(baseline=baseline['results'][0]['policy'],
                candidate=candidate['results'][0]['policy'], suites=suites)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline')
    parser.add_argument('candidate')
    args = parser.parse_args()
    try:
        result = policy_diff(read(args.baseline), read(args.candidate))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    except (TypeError, KeyError, AttributeError, IndexError, RecursionError):
        parser.error('invalid ARB report')
    print(json.dumps(result, indent=2))
    return int(any(suite['regressions'] for suite in result['suites'].values()))


if __name__ == '__main__':
    raise SystemExit(main())
