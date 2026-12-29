"""Backward-compatible entry point for the installed arb gate command."""
from recovery_bench.gate import check, check_plan, invalid, main

if __name__ == '__main__':
    raise SystemExit(main())
