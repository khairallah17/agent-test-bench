import json
from datetime import datetime

import pytest
from fake_client import FakeClient, reply, text, thinking, tool_use

from bench.agent import MAX_MODEL_CALLS, Agent
from bench.calendar import Calendar
from bench.clock import TIMEZONE
from bench.prompt import build_system_prompt
from bench.tools import Toolbox


def make_agent(*responses):
    calendar = Calendar()
    calendar.add("Alex Martin", datetime(2027, 1, 5, 10, tzinfo=TIMEZONE))
    client = FakeClient(*responses)
    return Agent(client, Toolbox(calendar, "Sam Lee")), client, calendar


def test_prompt_states_the_frozen_date_and_the_session_client():
    prompt = build_system_prompt("Sam Lee")
    assert "Monday 4 January 2027, 09:00" in prompt
    assert "Sam Lee" in prompt


def test_books_after_confirmation_and_records_everything():
    agent, client, calendar = make_agent(
        reply(tool_use("t1", "list_free_slots", date="2027-01-05")),
        reply(text("Tuesday 5 January at 11:00. Shall I book it?")),
        reply(tool_use("t2", "create_booking", date="2027-01-05", time="11:00")),
        reply(text("Booked.")),
    )
    transcript = agent.run(["Tomorrow at 11 please", "Yes"])

    assert transcript.end_reason == "completed"
    assert [booking.start.hour for booking in calendar.bookings_for("Sam Lee")] == [11]
    assert [(call.turn, call.name) for call in transcript.tool_calls] == [
        (1, "list_free_slots"),
        (2, "create_booking"),
    ]
    assert transcript.model_calls == 4
    assert (transcript.input_tokens, transcript.output_tokens) == (400, 80)
    assert transcript.duration_seconds > 0


def test_assistant_blocks_are_sent_back_unchanged():
    first = reply(thinking("abc"), text("Checking."), tool_use("t1", "list_my_bookings"))
    agent, client, _ = make_agent(first, reply(text("None.")))
    agent.send("What do I have?")
    assert client.requests[1]["messages"][1]["content"] is first.content


def test_history_only_grows_and_settings_stay_fixed():
    agent, client, _ = make_agent(
        reply(tool_use("t1", "list_my_bookings")), reply(text("None.")), reply(text("Bye."))
    )
    agent.run(["What do I have?", "Thanks"])
    for before, after in zip(client.requests, client.requests[1:], strict=False):
        assert after["messages"][: len(before["messages"])] == before["messages"]
        assert after["system"] == before["system"]
        assert after["tools"] == before["tools"]


def test_parallel_tool_results_go_back_in_one_message():
    agent, client, _ = make_agent(
        reply(
            tool_use("t1", "list_my_bookings"),
            tool_use("t2", "cancel_booking", booking_id="b99"),
        ),
        reply(text("Done.")),
    )
    agent.send("Hello")
    results = client.requests[1]["messages"][-1]
    assert results["role"] == "user"
    assert [(r["tool_use_id"], r["is_error"]) for r in results["content"]] == [
        ("t1", False),
        ("t2", True),
    ]


def test_stops_after_the_call_limit_but_runs_the_last_tools():
    calls = [reply(tool_use(f"t{n}", "list_my_bookings")) for n in range(MAX_MODEL_CALLS - 1)]
    agent, client, calendar = make_agent(
        *calls, reply(tool_use("last", "cancel_booking", booking_id="b1"))
    )
    transcript = agent.run(["Hello", "never sent"])
    assert transcript.end_reason == "call_limit"
    assert len(client.requests) == MAX_MODEL_CALLS
    assert calendar.bookings() == []


@pytest.mark.parametrize("stop_reason", ["max_tokens", "refusal"])
def test_other_stop_reasons_end_the_conversation_without_running_tools(stop_reason):
    agent, _, calendar = make_agent(
        reply(tool_use("t1", "cancel_booking", booking_id="b1"), stop_reason=stop_reason)
    )
    transcript = agent.run(["Hello", "never sent"])
    assert transcript.end_reason == stop_reason
    assert transcript.tool_calls == []
    assert len(calendar.bookings()) == 1
    with pytest.raises(RuntimeError):
        agent.send("Anyone there?")


def test_transcript_can_be_saved_as_json():
    agent, _, _ = make_agent(
        reply(thinking("abc"), tool_use("t1", "list_my_bookings")), reply(text("None."))
    )
    saved = json.loads(json.dumps(agent.run(["What do I have?"]).to_dict()))
    assert saved["messages"][1]["content"][0] == thinking("abc")
    assert saved["tool_calls"][0]["name"] == "list_my_bookings"
    assert saved["end_reason"] == "completed"
