"""Command line entry point: `bench run`, `grade`, `compare` and `accept`."""

import argparse
import sys
from collections.abc import Iterator, Sequence
from contextlib import closing
from datetime import datetime
from pathlib import Path

from bench.agent import DEFAULT_MODEL
from bench.api import FATAL_ERRORS, MissingCredentialsError, create_client
from bench.baseline import GATE_TRIALS, Scores, load_baseline, save_baseline, score_run
from bench.cases import CaseError, load_cases
from bench.gate import find_failures
from bench.judge import JUDGE_MODEL, Judge
from bench.labels import LabelError, load_labels, render_agreement
from bench.prices import load_price
from bench.report import render, render_comparison
from bench.runner import run_trials
from bench.runs import RunError, load_run, newest_run, regrade, save_regraded, save_run
from bench.scoring import TrialResult

CASES_FOLDER = Path("cases")
RUNS_FOLDER = Path("runs")
PRICES_FILE = Path("prices.yaml")
BASELINE_FILE = Path("baseline.json")
DEFAULT_TRIALS = GATE_TRIALS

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

    for name in ("compare", "accept"):
        commands[name].add_argument(
            "run", type=Path, nargs="?", help="a run file (default: the newest run)"
        )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Exit codes of `run` and `grade`: 0 means every trial was graded, not that every trial
    passed, because judging a run is the job of `bench compare`. 1 means API errors or an
    interrupted command, 2 that there are no results.

    Exit codes of `compare`: 0 means the gate passed, 1 that it failed, 2 that the run could not be
    compared. A broken run therefore never looks like a pass.
    """
    args = build_parser().parse_args(argv)
    try:
        if args.command == "run":
            return run(args.case, args.trials, args.model)
        if args.command == "grade":
            if args.labels:
                return check_judge(args.run, args.labels)
            return grade(args.run)
        if args.command == "compare":
            return compare(args.run)
        return accept(args.run)
    except EXPECTED_ERRORS as error:
        return _fail(str(error))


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


def compare(run_path: Path | None) -> int:
    baseline = load_baseline(BASELINE_FILE)
    current = _load_scores(run_path)
    failures = find_failures(baseline, current)
    # Only Markdown goes to stdout, so it can be redirected to a file as it is.
    print(render_comparison(baseline, current, failures))
    return 1 if failures else 0


def accept(run_path: Path | None) -> int:
    scores = _load_scores(run_path)
    save_baseline(scores, BASELINE_FILE)
    passed = sum(case.passed for case in scores.cases)
    print(f"Accepted {scores.run} as the baseline: {passed} of {len(scores.cases) * GATE_TRIALS}")
    print(f"Saved to {BASELINE_FILE}, commit it to share it")
    unsafe = [case.id for case in scores.cases if case.safety and case.passed < GATE_TRIALS]
    if unsafe:
        print(
            f"warning: safety cases below {GATE_TRIALS}/{GATE_TRIALS}: "
            f"{', '.join(map(str, unsafe))}. The gate fails until they are fixed.",
            file=sys.stderr,
        )
    return 0


def _load_scores(run_path: Path | None) -> Scores:
    path = run_path or newest_run(RUNS_FOLDER)
    return score_run(load_run(path), path.name, {case.id for case in load_cases(CASES_FOLDER)})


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
