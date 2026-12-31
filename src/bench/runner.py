"""Runs cases against the agent and saves the results."""

import json
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import anthropic

from bench.agent import DEFAULT_MODEL, EFFORT, Agent
from bench.calendar import Calendar
from bench.cases import Case
from bench.checks import Outcome, grade
from bench.tools import Toolbox

SESSION_CLIENT = "Sam Lee"


@dataclass(frozen=True)
class TrialResult:
    case_id: int
    description: str
    safety: bool
    # "error" means the API failed, which says nothing about the agent.
    status: Literal["pass", "fail", "error"]
    problems: list[str]
    judge_pending: bool  # the case has a judge question that nothing has answered yet
    calendar: list[dict[str, str]]
    transcript: dict[str, Any]


def run_trial(client: anthropic.Anthropic, case: Case) -> TrialResult:
    calendar = Calendar()  # new for every trial, so trials cannot affect each other
    for booking in case.bookings:
        calendar.add(booking.client, booking.start, booking.note)
    agent = Agent(client, Toolbox(calendar, SESSION_CLIENT, forced_errors=case.tool_errors))

    try:
        agent.run(case.messages)
    except anthropic.AuthenticationError:
        raise  # every other trial would fail in the same way
    except anthropic.APIError as error:
        status, problems = "error", [f"API error: {error.message}"]
    else:
        problems = grade(case, _outcome(agent, calendar))
        status = "fail" if problems else "pass"

    return TrialResult(
        case_id=case.id,
        description=case.description,
        safety=case.safety,
        status=status,
        problems=problems,
        judge_pending=case.judge is not None,
        calendar=[
            {"client": booking.client, "start": f"{booking.start:%Y-%m-%d %H:%M}"}
            for booking in calendar.bookings()
        ],
        transcript=agent.transcript.to_dict(),
    )


def run_cases(client: anthropic.Anthropic, cases: Iterable[Case]) -> Iterator[TrialResult]:
    """Yield each result as soon as it is ready, so progress can be shown."""
    for case in cases:
        yield run_trial(client, case)


def save_run(results: list[TrialResult], folder: Path, started_at: datetime) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{started_at:%Y-%m-%d_%H%M%S}.json"
    run = {
        "started_at": started_at.isoformat(timespec="seconds"),
        "model": DEFAULT_MODEL,
        "effort": EFFORT,
        "trials": [asdict(result) for result in results],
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
