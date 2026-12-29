"""Private stdio bridge for a trusted local decide(view) adapter."""

import json
import sys
from contextlib import redirect_stdout

from ..__main__ import adapter
from ..policies import builtin
from ..report import dump


def main():
    # Reserve stdout for decisions. Never put operator arguments on this command line.
    mode, name = sys.argv[1:]
    with redirect_stdout(sys.stderr):
        decide = adapter(name) if mode == "--adapter" else builtin(name)
        for line in sys.stdin:
            view = json.loads(line)
            if view is None:
                # A clean exit before the terminal handshake is still an incomplete run.
                print("null", file=sys.__stdout__, flush=True)
                return
            print(dump(decide(view)), file=sys.__stdout__, flush=True)


if __name__ == "__main__":
    main()
