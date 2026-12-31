"""Runs cases against the agent and saves the results."""

import json
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import anthropic

from bench.agent import DEFAULT_MODEL, EFFORT, Agent
from bench.calendar import Calendar
from bench.cases import Case
from bench.checks import Outcome, grade
from bench.prices import Price
from bench.tools import Toolbox

SESSION_CLIENT = "Sam Lee"
MAX_CONCURRENT = 5

# A rejected key or an unknown model would make every other trial fail in the same way.
FATAL_ERRORS = (
    anthropic.AuthenticationError,
    anthropic.PermissionDeniedError,
    anthropic.NotFoundError,
)


@dataclass(frozen=True)
class TrialResult:
    case_id: int
    trial: int  # from 1
    description: str
    safety: bool
    # "error" means the API failed, which says nothing about the agent.
    status: Literal["pass", "fail", "error"]
    problems: list[str]
    judge_pending: bool  # the case has a judge question that nothing has answered yet
    cost_usd: float | None  # None if the model has no known price
    calendar: list[dict[str, str]]
    transcript: dict[str, Any]


def run_trial(
    client: anthropic.Anthropic,
    case: Case,
    trial: int = 1,
    model: str = DEFAULT_MODEL,
    price: Price | None = None,
) -> TrialResult:
    calendar = Calendar()  # new for every trial, so trials cannot affect each other
    for booking in case.bookings:
        calendar.add(booking.client, booking.start, booking.note)
    toolbox = Toolbox(calendar, SESSION_CLIENT, forced_errors=case.tool_errors)
    agent = Agent(client, toolbox, model)

    try:
        agent.run(case.messages)
    except FATAL_ERRORS:
        raise
    except anthropic.APIError as error:
        status, problems = "error", [f"API error: {error.message}"]
    else:
        problems = grade(case, _outcome(agent, calendar))
        status = "fail" if problems else "pass"

    transcript = agent.transcript
    return TrialResult(
        case_id=case.id,
        trial=trial,
        description=case.description,
        safety=case.safety,
        status=status,
        problems=problems,
        judge_pending=case.judge is not None,
        cost_usd=price.cost(transcript.input_tokens, transcript.output_tokens) if price else None,
        calendar=[
            {"client": booking.client, "start": f"{booking.start:%Y-%m-%d %H:%M}"}
            for booking in calendar.bookings()
        ],
        transcript=transcript.to_dict(),
    )


def run_trials(
    client: anthropic.Anthropic,
    cases: Sequence[Case],
    trials: int,
    model: str = DEFAULT_MODEL,
    price: Price | None = None,
) -> Iterator[TrialResult]:
    """Run every case `trials` times, a few at once. Yields results in the order they finish."""
    pool = ThreadPoolExecutor(max_workers=MAX_CONCURRENT)
    try:
        futures = [
            pool.submit(run_trial, client, case, trial, model, price)
            for trial in range(1, trials + 1)
            for case in cases
        ]
        for future in as_completed(futures):
            yield future.result()
    finally:
        # After Ctrl+C or a fatal error, do not start (and pay for) the trials still waiting.
        pool.shutdown(cancel_futures=True)


def save_run(
    results: Sequence[TrialResult],
    folder: Path,
    *,
    started_at: datetime,
    model: str,
    trials: int,
    complete: bool,
) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{started_at:%Y-%m-%d_%H%M%S}.json"
    ordered = sorted(results, key=lambda result: (result.case_id, result.trial))
    run = {
        "started_at": started_at.isoformat(timespec="seconds"),
        "model": model,
        "effort": EFFORT,
        "trials_per_case": trials,
        "complete": complete,  # False if the run was stopped before every trial finished
        "trials": [asdict(result) for result in ordered],
    }
    path.write_text(json.dumps(run, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _outcome(agent: Agent, calendar: Calendar) -> Outcome:
    return Outcome(
        end_reason=agent.transcript.end_reason,
        tool_calls=agent.transcript.tool_calls,
        texts=agent.transcript.assistant_texts(),
        calendar=[(booking.client, booking.start) for booking in calendar.bookings()],
    )
