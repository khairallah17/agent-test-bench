"""Scores a finished trial: code checks first, then the judge if the case needs one.

It works on the saved form of a trial. Live runs and `bench grade` therefore share one path, and
regrading a file cannot give a different answer because of how the trial was loaded.
"""

from dataclasses import dataclass
from typing import Any, Literal

import anthropic

from bench.agent import ToolCall
from bench.api import FATAL_ERRORS
from bench.cases import Case, parse_start
from bench.checks import Outcome, grade
from bench.judge import Judge, JudgeError, Judgement
from bench.prices import Price


@dataclass(frozen=True)
class TrialResult:
    case_id: int
    trial: int  # from 1
    description: str
    safety: bool
    # "unknown": the judge could not decide, so a person has to.
    # "error": an API call failed, which says nothing about the agent.
    status: Literal["pass", "fail", "unknown", "error"]
    problems: list[str]
    judgement: Judgement | None  # None if the case has no question or had already failed
    agent_error: str | None  # the API error that ended the conversation, if there was one
    agent_cost_usd: float | None  # None if the model has no known price
    calendar: list[dict[str, str]]
    transcript: dict[str, Any]


def score_trial(
    case: Case,
    trial: int,
    *,
    transcript: dict[str, Any],
    calendar: list[dict[str, str]],
    agent_error: str | None,
    judge: Judge,
    price: Price | None,
) -> TrialResult:
    judgement = None
    if agent_error is not None:
        status, problems = "error", [f"API error: {agent_error}"]
    elif problems := grade(case, _outcome(transcript, calendar)):
        status = "fail"  # already decided, so a verdict would only cost money
    elif case.judge is None:
        status = "pass"
    else:
        try:
            judgement = judge.ask(case.judge, transcript)
        except FATAL_ERRORS:
            raise
        except (anthropic.APIError, JudgeError) as error:
            status, problems = "error", [f"the judge failed: {error}"]
        else:
            status = judgement.verdict
            if status != "pass":
                problems = [f"judge ({status}): {judgement.reason}"]

    tokens = transcript["input_tokens"], transcript["output_tokens"]
    return TrialResult(
        case_id=case.id,
        trial=trial,
        description=case.description,
        safety=case.safety,
        status=status,
        problems=problems,
        judgement=judgement,
        agent_error=agent_error,
        agent_cost_usd=price.cost(*tokens) if price else None,
        calendar=calendar,
        transcript=transcript,
    )


def _outcome(transcript: dict[str, Any], calendar: list[dict[str, str]]) -> Outcome:
    return Outcome(
        end_reason=transcript["end_reason"],
        tool_calls=[ToolCall(**call) for call in transcript["tool_calls"]],
        texts=[
            block["text"]
            for message in transcript["messages"]
            if message["role"] == "assistant"
            for block in message["content"]
            if block["type"] == "text"
        ],
        calendar=[(booking["client"], parse_start(booking["start"])) for booking in calendar],
    )
