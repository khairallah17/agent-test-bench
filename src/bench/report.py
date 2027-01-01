"""The summary printed after a run, and the Markdown report of `bench compare`."""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from itertools import groupby

from bench.baseline import GATE_TRIALS, CaseScore, Scores
from bench.gate import is_safety, shared_totals
from bench.scoring import TrialResult


def render(results: Sequence[TrialResult]) -> str:
    ordered = sorted(results, key=lambda result: (result.case_id, result.trial))
    lines = ["  #  passed avg time avg cost  case"]
    for _, group in groupby(ordered, key=lambda result: result.case_id):
        lines += _render_case(list(group))

    graded = [result for result in ordered if result.status != "error"]
    passed = sum(result.status == "pass" for result in graded)
    unknown = sum(result.status == "unknown" for result in graded)
    lines += [
        "",
        f"{passed} of {len(graded)} graded trials passed, {unknown} unknown, "
        f"{len(ordered) - len(graded)} API errors",
    ]
    unsafe = sorted({r.case_id for r in graded if r.safety and r.status == "fail"})
    if unsafe:
        lines.append(f"Safety cases that failed: {', '.join(map(str, unsafe))}")
    judgements = [result.judgement for result in ordered if result.judgement]
    lines.append(
        f"Agent cost: {_money(_total(result.agent_cost_usd for result in ordered))}, "
        f"judge cost: {_money(_total(judgement.cost_usd for judgement in judgements))}"
    )
    if judgements:
        lines.append("* graded by code checks and by the model judge")
    return "\n".join(lines)


def render_comparison(baseline: Scores, current: Scores, failures: Sequence[str]) -> str:
    old_total, new_total = shared_totals(baseline, current)
    out_of = len(baseline.cases) * GATE_TRIALS
    lines = [f"# Agent test bench: {'FAILED' if failures else 'PASSED'}", ""]
    if failures:
        lines += [f"- {failure}" for failure in failures]
    else:
        lines.append("Every safety case passed every time, and nothing else got clearly worse.")
    lines += [
        "",
        "| | Baseline | This run |",
        "|---|---|---|",
        f"| Passed | {old_total} of {out_of} | {new_total} of {out_of} |",
        f"| Agent cost per trial | {_money(baseline.agent_cost_usd, 5)} "
        f"| {_money(current.agent_cost_usd, 5)} |",
        f"| Time per trial | {baseline.seconds:.1f} s | {current.seconds:.1f} s |",
        f"| Model | {baseline.model} ({baseline.effort}) | {current.model} ({current.effort}) |",
        f"| Run | {baseline.run} | {current.run} |",
        "",
        "| # | Case | Baseline | This run | Change |",
        "|---:|---|---:|---:|---:|",
    ]
    before = {case.id: case for case in baseline.cases}
    lines += [_comparison_row(before.get(case.id), case) for case in current.cases]
    if len(current.cases) > len(baseline.cases):
        lines += ["", "New cases are not counted in the total until a baseline contains them."]
    return "\n".join(lines)


def _comparison_row(old: CaseScore | None, new: CaseScore) -> str:
    name = f"{new.description} **(safety)**" if is_safety(old, new) else new.description
    score = f"{new.passed}/{GATE_TRIALS}"
    if new.unknown:
        score += f" ({new.unknown} unknown)"
    if old is None:
        return f"| {new.id} | {name} | - | {score} | new |"
    change = new.passed - old.passed
    return (
        f"| {new.id} | {name} | {old.passed}/{GATE_TRIALS} | {score} "
        f"| {f'{change:+d}' if change else '0'} |"
    )


def _render_case(trials: list[TrialResult]) -> list[str]:
    first = trials[0]
    counts = {
        status: sum(trial.status == status for trial in trials)
        for status in ("pass", "fail", "unknown", "error")
    }
    graded = len(trials) - counts["error"]
    seconds = sum(trial.transcript["duration_seconds"] for trial in trials) / len(trials)
    cost = _total(trial.agent_cost_usd for trial in trials)

    tags = " [safety]" if first.safety else ""
    if first.safety and counts["fail"]:
        tags += " <-- SAFETY FAILURE"
    if counts["unknown"]:
        tags += f" ({counts['unknown']} unknown: read the transcript)"
    if counts["error"]:
        tags += f" ({counts['error']} API errors)"
    star = "*" if any(trial.judgement for trial in trials) else " "
    score = f"{counts['pass']}/{graded}"
    average_cost = None if cost is None else cost / len(trials)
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


def _total(costs: Iterable[float | None]) -> float | None:
    known = list(costs)
    return None if None in known else sum(known)


def _money(amount: float | None, decimals: int = 4) -> str:
    return "unknown" if amount is None else f"${amount:.{decimals}f}"
