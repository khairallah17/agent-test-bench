"""Command line entry point: `bench run`, `bench compare`, `bench accept`."""

import argparse
import sys
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import anthropic

from bench.api import MissingCredentialsError, create_client
from bench.cases import CaseError, load_cases
from bench.runner import TrialResult, run_cases, save_run

CASES_FOLDER = Path("cases")
RUNS_FOLDER = Path("runs")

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
    commands = {
        name: subparsers.add_parser(name, help=help_text, description=help_text)
        for name, help_text in COMMANDS.items()
    }
    commands["run"].add_argument("--case", type=int, metavar="ID", help="run only this case")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "run":
        return run(args.case)
    # Non-zero on purpose: an unfinished command must never look like a passing gate in CI.
    return _fail(f"bench {args.command}: not implemented yet")


def run(case_id: int | None) -> int:
    """Exit code 0 means every trial ran, not that every case passed: judging a run is the job
    of `bench compare`. 1 means some trials hit an API error, 2 that the run could not happen.
    """
    try:
        cases = load_cases(CASES_FOLDER)
        if case_id is not None:
            cases = [case for case in cases if case.id == case_id]
            if not cases:
                return _fail(f"there is no case {case_id}")
        client = create_client()
    except (CaseError, MissingCredentialsError) as error:
        return _fail(str(error))

    started_at = datetime.now().astimezone()
    results = []
    try:
        for result in run_cases(client, cases):
            results.append(result)
            _print_result(result)
    except anthropic.AuthenticationError:
        return _fail("the API key was rejected: check ANTHROPIC_API_KEY in .env")

    counts = Counter(result.status for result in results)
    print(f"\n{counts['pass']} passed, {counts['fail']} failed, {counts['error']} errors")
    if any(result.judge_pending for result in results):
        print("* code checks only: this case also has a question for the judge, not built yet")
    print(f"Saved to {save_run(results, RUNS_FOLDER, started_at)}")
    return 1 if counts["error"] else 0


def _print_result(result: TrialResult) -> None:
    status = result.status.upper() + ("*" if result.judge_pending else "")
    seconds = result.transcript["duration_seconds"]
    safety = " [safety]" if result.safety else ""
    print(f"{result.case_id:>3}  {status:<6} {seconds:>5.1f} s  {result.description}{safety}")
    for problem in result.problems:
        print(f"       - {problem}")


def _fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 2
