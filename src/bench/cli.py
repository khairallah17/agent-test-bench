"""Command line entry point: `bench run`, `grade`, `compare` and `accept`."""

import argparse
import sys
from collections.abc import Iterator, Sequence
from contextlib import closing
from datetime import datetime
from pathlib import Path

from bench.agent import DEFAULT_MODEL
from bench.api import FATAL_ERRORS, MissingCredentialsError, create_client
from bench.cases import CaseError, load_cases
from bench.judge import JUDGE_MODEL, Judge
from bench.labels import LabelError, load_labels, render_agreement
from bench.prices import load_price
from bench.report import render
from bench.runner import run_trials
from bench.runs import RunError, load_run, regrade, save_regraded, save_run
from bench.scoring import TrialResult

CASES_FOLDER = Path("cases")
RUNS_FOLDER = Path("runs")
PRICES_FILE = Path("prices.yaml")
DEFAULT_TRIALS = 5

COMMANDS = {
    "run": "run the agent against the test cases",
    "grade": "grade a saved run again, without running the agent",
    "compare": "compare a run with the accepted baseline",
    "accept": "save a run as the new baseline",
}

# Problems the user can fix, reported in one line instead of a traceback.
EXPECTED_ERRORS = (CaseError, LabelError, MissingCredentialsError, OSError, RunError)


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

    grade_parser = commands["grade"]
    grade_parser.add_argument("run", type=Path, help="a run file, for example runs/NAME.json")
    grade_parser.add_argument(
        "--labels",
        type=Path,
        metavar="FILE",
        help="grade only the trials labelled in this file, and compare the judge with the labels",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Exit codes of `run` and `grade`: 0 means every trial was graded, not that every trial
    passed, because judging a run is the job of `bench compare`. 1 means API errors or an
    interrupted command, 2 that there are no results.
    """
    args = build_parser().parse_args(argv)
    try:
        if args.command == "run":
            return run(args.case, args.trials, args.model)
        if args.command == "grade":
            if args.labels:
                return check_judge(args.run, args.labels)
            return grade(args.run)
    except EXPECTED_ERRORS as error:
        return _fail(str(error))
    # Non-zero on purpose: an unfinished command must never look like a passing gate in CI.
    return _fail(f"bench {args.command}: not implemented yet")


def run(case_id: int | None, trials: int, model: str) -> int:
    cases = load_cases(CASES_FOLDER)
    if case_id is not None:
        cases = [case for case in cases if case.id == case_id]
        if not cases:
            return _fail(f"there is no case {case_id}")
    price = load_price(PRICES_FILE, model)
    client = create_client()
    judge = Judge(client, load_price(PRICES_FILE, JUDGE_MODEL))

    started_at = _now()
    total = len(cases) * trials
    results: list[TrialResult] = []
    print(f"Running {total} trials on {model}, judged by {JUDGE_MODEL}")
    try:
        _collect(run_trials(client, judge, cases, trials, model, price), total, results)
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
        return 2
    return _summarise(results, total, started_at, path)


def grade(run_path: Path) -> int:
    saved = load_run(run_path)
    cases = load_cases(CASES_FOLDER)
    price = load_price(PRICES_FILE, saved["model"])
    judge = Judge(create_client(), load_price(PRICES_FILE, JUDGE_MODEL))

    started_at = _now()
    total = len(saved["trials"])
    results: list[TrialResult] = []
    print(f"Grading {total} saved trials, judged by {JUDGE_MODEL}")
    try:
        _collect(regrade(saved["trials"], cases, judge, price), total, results)
    finally:
        if results:
            path = save_regraded(
                saved, results, run_path, graded_at=started_at, complete=len(results) == total
            )
    if not results:
        return 2
    return _summarise(results, total, started_at, path)


def check_judge(run_path: Path, labels_path: Path) -> int:
    saved = load_run(run_path)
    labels = load_labels(labels_path, run_path)
    wanted = {(label.case, label.trial) for label in labels}
    trials = [trial for trial in saved["trials"] if (trial["case_id"], trial["trial"]) in wanted]
    if len(trials) < len(labels):
        return _fail(f"{labels_path} repeats a trial, or names one that is not in the run")
    judge = Judge(create_client(), load_price(PRICES_FILE, JUDGE_MODEL))

    results: list[TrialResult] = []
    print(f"Asking {JUDGE_MODEL} about {len(trials)} labelled trials")
    _collect(regrade(trials, load_cases(CASES_FOLDER), judge, None), len(trials), results)
    if len(results) < len(trials):
        return 2
    print(f"\n{render_agreement(labels, results)}")
    return 1 if any(result.status == "error" for result in results) else 0


def _collect(finished: Iterator[TrialResult], total: int, results: list[TrialResult]) -> None:
    """Add results as they finish. Ctrl+C and fatal API errors stop early, keeping the rest."""
    try:
        with closing(finished):
            for result in finished:
                results.append(result)
                if sys.stderr.isatty():
                    end = "\n" if len(results) == total else ""
                    print(f"\r{len(results)}/{total}", end=end, file=sys.stderr, flush=True)
    except KeyboardInterrupt:
        print("\nStopped early.", file=sys.stderr)
    except FATAL_ERRORS as error:
        _fail(f"the API refused the request, check your key and the model name: {error.message}")


def _summarise(results: list[TrialResult], total: int, started_at: datetime, path: Path) -> int:
    minutes, seconds = divmod((_now() - started_at).seconds, 60)
    print(f"\n{render(results)}")
    print(f"Finished {len(results)} of {total} trials in {minutes} min {seconds} s")
    print(f"Saved to {path}")
    incomplete = len(results) < total or any(result.status == "error" for result in results)
    return 1 if incomplete else 0


def _now() -> datetime:
    return datetime.now().astimezone()


def _positive(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def _fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 2
