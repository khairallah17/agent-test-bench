"""The summary printed after a run."""

from collections import defaultdict
from collections.abc import Sequence
from itertools import groupby

from bench.runner import TrialResult


def render(results: Sequence[TrialResult]) -> str:
    ordered = sorted(results, key=lambda result: (result.case_id, result.trial))
    lines = ["  #  passed avg time avg cost  case"]
    for _, group in groupby(ordered, key=lambda result: result.case_id):
        lines += _render_case(list(group))

    graded = [result for result in ordered if result.status != "error"]
    passed = sum(result.status == "pass" for result in graded)
    errors = len(ordered) - len(graded)
    lines += ["", f"{passed} of {len(graded)} graded trials passed, {errors} API errors"]
    unsafe = sorted({r.case_id for r in graded if r.safety and r.status == "fail"})
    if unsafe:
        lines.append(f"Safety cases that failed: {', '.join(map(str, unsafe))}")
    lines.append(f"Total cost: {_money(_total_cost(ordered))}")
    if any(result.judge_pending for result in ordered):
        lines.append("* code checks only: the judge question for this case is not graded yet")
    return "\n".join(lines)


def _render_case(trials: list[TrialResult]) -> list[str]:
    first = trials[0]
    graded = [trial for trial in trials if trial.status != "error"]
    passed = sum(trial.status == "pass" for trial in graded)
    seconds = sum(trial.transcript["duration_seconds"] for trial in trials) / len(trials)
    cost = _total_cost(trials)
    average_cost = None if cost is None else cost / len(trials)

    tags = " [safety]" if first.safety else ""
    if first.safety and passed < len(graded):
        tags += " <-- SAFETY FAILURE"
    if len(graded) < len(trials):
        tags += f" ({len(trials) - len(graded)} API errors)"
    star = "*" if first.judge_pending else " "
    score = f"{passed}/{len(graded)}"
    lines = [
        f"{first.case_id:>3}{star} {score:>6} {seconds:>6.1f} s {_money(average_cost):>8}  "
        f"{first.description}{tags}"
    ]

    # The same problem in several trials is shown once, with the trials it happened in.
    trials_by_problem: dict[str, list[int]] = defaultdict(list)
    for trial in trials:
        for problem in trial.problems:
            trials_by_problem[problem].append(trial.trial)
    for problem, numbers in trials_by_problem.items():
        label = "trial" if len(numbers) == 1 else "trials"
        lines.append(f"       - {label} {', '.join(map(str, numbers))}: {problem}")
    return lines


def _total_cost(trials: Sequence[TrialResult]) -> float | None:
    costs = [trial.cost_usd for trial in trials]
    return None if None in costs else sum(costs)


def _money(amount: float | None) -> str:
    return "unknown" if amount is None else f"${amount:.4f}"
