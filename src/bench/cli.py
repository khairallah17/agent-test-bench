"""Command line entry point: `bench run`, `bench compare`, `bench accept`."""

import argparse
import sys
from collections.abc import Sequence
from contextlib import closing
from datetime import datetime
from pathlib import Path

from bench.agent import DEFAULT_MODEL
from bench.api import MissingCredentialsError, create_client
from bench.cases import CaseError, load_cases
from bench.prices import load_price
from bench.report import render
from bench.runner import FATAL_ERRORS, TrialResult, run_trials, save_run

CASES_FOLDER = Path("cases")
RUNS_FOLDER = Path("runs")
PRICES_FILE = Path("prices.yaml")
DEFAULT_TRIALS = 5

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
    run_parser = commands["run"]
    run_parser.add_argument("--case", type=int, metavar="ID", help="run only this case")
    run_parser.add_argument(
        "--trials",
        type=_positive,
        default=DEFAULT_TRIALS,
        metavar="N",
        help="trials per case (default: %(default)s)",
    )
    run_parser.add_argument(
        "--model", default=DEFAULT_MODEL, help="model for the agent (default: %(default)s)"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "run":
        return run(args.case, args.trials, args.model)
    # Non-zero on purpose: an unfinished command must never look like a passing gate in CI.
    return _fail(f"bench {args.command}: not implemented yet")


def run(case_id: int | None, trials: int, model: str) -> int:
    """Exit code 0 means every trial ran, not that every trial passed: judging a run is the job
    of `bench compare`. 1 means API errors or an interrupted run, 2 that the run could not happen.
    """
    try:
        cases = load_cases(CASES_FOLDER)
        if case_id is not None:
            cases = [case for case in cases if case.id == case_id]
            if not cases:
                return _fail(f"there is no case {case_id}")
        price = load_price(PRICES_FILE, model)
        client = create_client()
    except (CaseError, MissingCredentialsError, OSError) as error:
        return _fail(str(error))

    started_at = datetime.now().astimezone()
    total = len(cases) * trials
    results: list[TrialResult] = []
    print(f"Running {total} trials on {model}")
    try:
        with closing(run_trials(client, cases, trials, model, price)) as finished:
            for result in finished:
                results.append(result)
                _show_progress(len(results), total)
    except KeyboardInterrupt:
        print("\nStopped early.", file=sys.stderr)
    except FATAL_ERRORS as error:
        _fail(f"the API refused the request, check your key and the model name: {error.message}")
        if not results:
            return 2
    finally:
        # Also after an unexpected crash: finished trials are already paid for.
        if results:
            path = save_run(
                results,
                RUNS_FOLDER,
                started_at=started_at,
                model=model,
                trials=trials,
                complete=len(results) == total,
            )
    if not results:
        return 1

    minutes, seconds = divmod((datetime.now().astimezone() - started_at).seconds, 60)
    print(f"\n{render(results)}")
    print(f"Finished {len(results)} of {total} trials in {minutes} min {seconds} s")
    print(f"Saved to {path}")
    incomplete = len(results) < total or any(result.status == "error" for result in results)
    return 1 if incomplete else 0


def _show_progress(done: int, total: int) -> None:
    if sys.stderr.isatty():
        end = "\n" if done == total else ""
        print(f"\r{done}/{total}", end=end, file=sys.stderr, flush=True)


def _positive(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def _fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 2
