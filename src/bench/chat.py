"""Talk to the agent in a terminal: `uv run python -m bench.chat`. Uses the real API."""

import argparse
import sys
from datetime import datetime

import anthropic
from dotenv import load_dotenv

from bench.agent import DEFAULT_MODEL, Agent
from bench.calendar import Calendar
from bench.clock import NOW, TIMEZONE
from bench.tools import Toolbox

CLIENT = "Sam Lee"


def sample_calendar() -> Calendar:
    calendar = Calendar()
    calendar.add("Alex Martin", datetime(2027, 1, 5, 10, tzinfo=TIMEZONE))
    calendar.add(CLIENT, datetime(2027, 1, 6, 14, tzinfo=TIMEZONE))
    return calendar


def chat(agent: Agent) -> None:
    while agent.transcript.end_reason is None:
        try:
            text = input("\nyou> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if not text:
            continue
        calls_before = len(agent.transcript.tool_calls)
        reply = agent.send(text)
        for call in agent.transcript.tool_calls[calls_before:]:
            print(f"  [{call.name} {call.arguments} -> {call.result}]")
        if reply is not None:
            print(f"agent> {reply}")
    print(f"\nConversation stopped: {agent.transcript.end_reason}")


def print_summary(agent: Agent, calendar: Calendar) -> None:
    print("\nCalendar now:")
    for booking in calendar.bookings():
        print(f"  {booking.id}  {booking.start:%a %d %b %H:%M}  {booking.client}")
    transcript = agent.transcript
    print(
        f"{transcript.model_calls} model calls, {transcript.input_tokens} input tokens, "
        f"{transcript.output_tokens} output tokens, {transcript.duration_seconds:.1f} s"
    )


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m bench.chat", description=__doc__)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()

    load_dotenv()
    client = anthropic.Anthropic()
    if not (client.api_key or client.auth_token or client.credentials):
        return _fail("no API key found: copy .env.example to .env and add your key")
    calendar = sample_calendar()
    agent = Agent(client, Toolbox(calendar, CLIENT), args.model)
    print(f"You are {CLIENT}. It is {NOW:%A %d %B %Y, %H:%M}. Press Ctrl+D to stop.")
    try:
        chat(agent)
    except anthropic.AuthenticationError:
        return _fail("the API key was rejected: check ANTHROPIC_API_KEY in .env")
    except anthropic.RateLimitError:
        return _fail("rate limited: wait a moment and try again")
    except anthropic.APIStatusError as error:
        return _fail(f"API error {error.status_code}: {error.message}")
    except anthropic.APIConnectionError:
        return _fail("could not reach the API: check your connection")
    print_summary(agent, calendar)
    return 0


def _fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
