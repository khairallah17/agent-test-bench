"""Command line entry point: `bench run`, `bench compare`, `bench accept`."""

import argparse
import sys
from collections.abc import Sequence

COMMANDS = {
    "run": "run the agent against the test cases",
    "compare": "compare a run with the accepted baseline",
    "accept": "save a run as the new baseline",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bench", description="Test a booking agent and catch regressions."
    )
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="command")
    for name, help_text in COMMANDS.items():
        subparsers.add_parser(name, help=help_text, description=help_text)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    # Non-zero on purpose: an unfinished command must never look like a passing gate in CI.
    print(f"bench {args.command}: not implemented yet", file=sys.stderr)
    return 2
