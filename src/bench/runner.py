"""Runs trials, several at a time."""

from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import partial

import anthropic

from bench.agent import DEFAULT_MODEL, Agent
from bench.api import FATAL_ERRORS
from bench.calendar import Calendar
from bench.cases import Case
from bench.judge import Judge
from bench.prices import Price
from bench.scoring import TrialResult, score_trial
from bench.tools import Toolbox

SESSION_CLIENT = "Sam Lee"
MAX_CONCURRENT = 5


def run_trial(
    client: anthropic.Anthropic,
    judge: Judge,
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

    agent_error = None
    try:
        agent.run(case.messages)
    except FATAL_ERRORS:
        raise
    except anthropic.APIError as error:
        agent_error = error.message

    return score_trial(
        case,
        trial,
        transcript=agent.transcript.to_dict(),
        calendar=[
            {"client": booking.client, "start": f"{booking.start:%Y-%m-%d %H:%M}"}
            for booking in calendar.bookings()
        ],
        agent_error=agent_error,
        judge=judge,
        price=price,
    )


def run_trials(
    client: anthropic.Anthropic,
    judge: Judge,
    cases: Sequence[Case],
    trials: int,
    model: str = DEFAULT_MODEL,
    price: Price | None = None,
) -> Iterator[TrialResult]:
    """Run every case `trials` times. Yields results in the order they finish."""
    return in_parallel(
        [
            partial(run_trial, client, judge, case, trial, model, price)
            for trial in range(1, trials + 1)
            for case in cases
        ]
    )


def in_parallel(jobs: Sequence[Callable[[], TrialResult]]) -> Iterator[TrialResult]:
    pool = ThreadPoolExecutor(max_workers=MAX_CONCURRENT)
    try:
        for future in as_completed([pool.submit(job) for job in jobs]):
            yield future.result()
    finally:
        # After Ctrl+C or a fatal error, do not start (and pay for) the jobs still waiting.
        pool.shutdown(cancel_futures=True)
