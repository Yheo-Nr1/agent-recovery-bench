"""Read two independent evidence formats. Never import a submitted agent."""

from contextlib import closing
import sqlite3

from arb_recovery_lab import __version__, report as lab
from arb_recovery_lab.domain import Domain
from arb_recovery_lab.engine import ACTIONS, BUDGET, Session
from arb_recovery_lab.examples import agent_pair
from arb_recovery_lab.mcp_server import PROTOCOL
from arb_recovery_lab.policies import builtin
from arb_recovery_lab.scenarios import SUITES

from . import VERSIONS
from .validation import require, same


def agent_failures(plan, report):
    """Rebuild each deterministic session from the saved tool sequence."""
    cases = {case.id: case for case in agent_pair.PAIR}
    require(set(plan) == {'schema', 'suite', 'versions', 'agent', 'model', 'build_id', 'required_cases'}
            and plan['suite'] == 'retained', 'expected the retained pair')
    require(set(plan['required_cases']) <= cases.keys(), 'unknown required case')
    versions = dict(arb=VERSIONS['implementation'], lab=__version__, mcp=PROTOCOL)
    require(plan['versions'] == versions, 'unsupported versions')
    for field in ('agent', 'build_id'):
        require(isinstance(plan[field], str) and plan[field].strip(), 'missing run identity')
    require(plan['model'] in ('scripted', 'local-adapter'), 'unsupported model')
    script = builtin(agent_pair.SCRIPTS[plan['agent']]) if plan['model'] == 'scripted' else None

    episodes = report['episodes']
    require(isinstance(episodes, list) and len(episodes) == len(cases), 'incomplete pair')
    failed = set()
    for episode in episodes:
        key = episode['case_id']
        case = cases.pop(key)  # A duplicate, missing or unknown case is invalid.
        actions = episode['actions']
        require(isinstance(actions, list) and 0 < len(actions) <= BUDGET, 'missing decisions')
        with closing(Session(case)) as replay:
            for action in actions:
                require(action in ACTIONS, 'unknown action')
                if script:
                    require(action == script(replay.view()), 'wrong scripted decision')
                replay.act(action)
            grade = replay.row('mcp')['grade']  # rejects nonterminal prefixes
        verdict = 'pass' if grade['passed'] else 'fail'
        same(episode, dict(case_id=key, actions=actions, first_decision=actions[0], grade=grade,
                           completion='complete', verdict=verdict), 'episode does not replay')
        if not grade['passed']:
            failed.add(key)
    same(report, dict(schema=agent_pair.SCHEMA, versions=versions, agent=plan['agent'],
                      model=plan['model'], build_id=plan['build_id'], episodes=episodes,
                      completion='complete', verdict='fail' if failed else 'pass'), 'wrong pair')
    return failed


def lab_failures(plan, report):
    """Pin the complete default-domain grid, even for a one-case release rule."""
    require(set(plan) == {'schema', 'suite', 'policy', 'trials', 'trial_kind', 'required_cases'},
            'bad Lab plan')
    require(set(report) == {'schema', 'manifest', 'rows'}, 'bad Lab report')
    require(isinstance(plan['policy'], str) and plan['policy'].removeprefix('adapter/').strip(),
            'missing Lab policy or adapter label')
    cases = SUITES[plan['suite']]
    ids = [case.id for case in cases]
    require(set(plan['required_cases']) <= set(ids), 'unknown required case')
    # Compare fixture contents as well as IDs. A report can be self-consistent
    # while using an easier custom scenario under a familiar name.
    same(report['manifest'], dict(suite=plan['suite'], cases=ids, fixtures=[c.spec() for c in cases],
                                  policies=[plan['policy']], trials=plan['trials'],
                                  trial_kind=plan['trial_kind'], domain=Domain().spec(), budget=BUDGET),
         'unexpected Lab configuration')
    lab.verify(report)  # verifies every trial, including those outside the release rule
    return {row['case'] for row in report['rows'] if not row['grade']['passed']}


def check_recovery(plan, report):
    readers = {agent_pair.SCHEMA: agent_failures, lab.SCHEMA: lab_failures}
    try:
        required = plan['required_cases']
        require(isinstance(required, list) and required and all(isinstance(c, str) for c in required)
                and len(set(required)) == len(required), 'expected unique required cases')
        require(plan['schema'] == report['schema'], 'wrong result format')
        failures = readers[plan['schema']](plan, report)
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError,
            OverflowError, RecursionError, sqlite3.Error):
        # No unverified label, tool value or exception text belongs in a CI log.
        return 2, dict(verdict='invalid', reason='incompatible plan or unverified recovery evidence')
    failed = [key for key in required if key in failures]
    return int(bool(failed)), dict(verdict='fail' if failed else 'pass', required=len(required),
                                   missing=[], failed=failed)
