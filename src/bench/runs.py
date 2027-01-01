"""Saved runs: writing them, loading them and grading them again."""

import json
from collections.abc import Iterator, Sequence
from dataclasses import asdict
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any

from bench.agent import EFFORT
from bench.cases import Case
from bench.judge import JUDGE_MODEL, Judge
from bench.prices import Price
from bench.runner import in_parallel
from bench.scoring import TrialResult, score_trial


class RunError(Exception):
    """A saved run cannot be used."""


def save_run(
    results: Sequence[TrialResult],
    folder: Path,
    *,
    started_at: datetime,
    model: str,
    trials: int,
    complete: bool,
) -> Path:
    run = {
        "started_at": started_at.isoformat(timespec="seconds"),
        "model": model,
        "effort": EFFORT,
        "judge_model": JUDGE_MODEL,
        "trials_per_case": trials,
        "complete": complete,  # False if the run was stopped before every trial finished
    }
    return _write(folder / f"{started_at:%Y-%m-%d_%H%M%S}.json", run, results)


def save_regraded(
    run: dict[str, Any],
    results: Sequence[TrialResult],
    original: Path,
    *,
    graded_at: datetime,
    complete: bool,
) -> Path:
    """Save next to the original, which is never changed."""
    regraded = {
        **{key: value for key, value in run.items() if key != "trials"},
        "judge_model": JUDGE_MODEL,
        "graded_from": original.name,
        "graded_at": graded_at.isoformat(timespec="seconds"),
        "complete": run["complete"] and complete,
    }
    path = original.with_name(f"{original.stem}_graded_{graded_at:%Y-%m-%d_%H%M%S}.json")
    return _write(path, regraded, results)


def load_run(path: Path) -> dict[str, Any]:
    try:
        run = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise RunError(f"cannot read {path}: {error.strerror}") from None
    except ValueError:
        raise RunError(f"{path} is not a JSON file") from None
    if not isinstance(run, dict) or not {"model", "complete", "trials"} <= run.keys():
        raise RunError(f"{path} is not a run saved by this version of bench")
    return run


def newest_run(folder: Path) -> Path:
    """The newest run or, if that one was graded again, its latest grading.

    Names start with the time of the run, and a regraded file adds the time of the grading, so
    the last name is the right one.
    """
    paths = sorted(folder.glob("*.json"), key=lambda path: path.stem)
    if not paths:
        raise RunError(f"there are no saved runs in {folder}/")
    return paths[-1]


def regrade(
    trials: Sequence[dict[str, Any]], cases: Sequence[Case], judge: Judge, price: Price | None
) -> Iterator[TrialResult]:
    """Score saved trials again, with the case files as they are now."""
    cases_by_id = {case.id: case for case in cases}
    missing = sorted({trial["case_id"] for trial in trials} - cases_by_id.keys())
    if missing:
        raise RunError(f"the run contains cases that no longer exist: {missing}")
    return in_parallel(
        [
            partial(
                score_trial,
                cases_by_id[trial["case_id"]],
                trial["trial"],
                transcript=trial["transcript"],
                calendar=trial["calendar"],
                agent_error=_agent_error(trial),
                judge=judge,
                price=price,
            )
            for trial in trials
        ]
    )


def _agent_error(trial: dict[str, Any]) -> str | None:
    if "agent_error" in trial:
        return trial["agent_error"]
    # Runs saved before the judge existed: there, every error came from the agent's own calls.
    return trial["problems"][0].removeprefix("API error: ") if trial["status"] == "error" else None


def _write(path: Path, run: dict[str, Any], results: Sequence[TrialResult]) -> Path:
    ordered = sorted(results, key=lambda result: (result.case_id, result.trial))
    run = {**run, "trials": [asdict(result) for result in ordered]}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(run, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path
