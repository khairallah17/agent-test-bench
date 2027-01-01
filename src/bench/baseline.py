"""The scores of a run, and the accepted baseline they are saved in.

The baseline holds scores only, not transcripts. It is small enough to commit, so a change to it
shows up in review, and GitHub Actions can read it.
"""

from collections import defaultdict
from collections.abc import Collection
from pathlib import Path
from statistics import fmean
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from bench.runs import RunError

# The limits in the gate rule are numbers of passes out of 5, so other runs cannot be judged by it.
GATE_TRIALS = 5


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CaseScore(_Model):
    id: int
    description: str
    safety: bool
    passed: int
    unknown: int  # the judge could not decide; never counted as a pass


class Scores(_Model):
    run: str  # the name of the run file
    started_at: str
    model: str
    effort: str
    judge_model: str
    # Averages per trial, so they stay comparable when a case is added.
    agent_cost_usd: float | None  # None if the model has no known price
    seconds: float
    cases: list[CaseScore]


def score_run(run: dict[str, Any], name: str, case_ids: Collection[int]) -> Scores:
    """Sum up a run. Refuses one that is not a full, graded run of the cases in `case_ids`."""
    if "judge_model" not in run:
        raise RunError(f"{name} was never judged, grade it first with: bench grade")
    if not run["complete"]:
        raise RunError(f"{name} was stopped before every trial finished")
    trials = run["trials"]
    if errors := sum(trial["status"] == "error" for trial in trials):
        raise RunError(f"{name} has {errors} trials with API errors, so its score is not known")

    by_case: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for trial in trials:
        by_case[trial["case_id"]].append(trial)
    if missing := sorted(set(case_ids) - by_case.keys()):
        raise RunError(f"{name} does not contain every case, missing: {_join(missing)}")
    if uneven := sorted(id for id, group in by_case.items() if len(group) != GATE_TRIALS):
        raise RunError(
            f"{name} must have {GATE_TRIALS} trials of every case, wrong for: {_join(uneven)}"
        )

    costs = [trial["agent_cost_usd"] for trial in trials]
    return Scores(
        run=name,
        started_at=run["started_at"],
        model=run["model"],
        effort=run["effort"],
        judge_model=run["judge_model"],
        agent_cost_usd=None if None in costs else fmean(costs),
        seconds=fmean(trial["transcript"]["duration_seconds"] for trial in trials),
        cases=[
            CaseScore(
                id=case_id,
                description=group[0]["description"],
                safety=group[0]["safety"],
                passed=sum(trial["status"] == "pass" for trial in group),
                unknown=sum(trial["status"] == "unknown" for trial in group),
            )
            for case_id, group in sorted(by_case.items())
        ],
    )


def save_baseline(scores: Scores, path: Path) -> None:
    path.write_text(scores.model_dump_json(indent=2) + "\n", encoding="utf-8")


def load_baseline(path: Path) -> Scores:
    try:
        return Scores.model_validate_json(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RunError(f"there is no baseline yet ({path}), save one with: bench accept") from None
    except ValidationError:
        raise RunError(f"{path} is not a baseline saved by this version of bench") from None


def _join(numbers: list[int]) -> str:
    return ", ".join(map(str, numbers))
