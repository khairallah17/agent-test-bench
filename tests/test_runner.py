import json
from datetime import UTC, datetime
from pathlib import Path

import anthropic
import httpx2
import pytest
from fake_client import FakeClient, reply, text, tool_use

from bench import cli
from bench.cases import load_cases
from bench.runner import run_trial, save_run

CASES = {case.id: case for case in load_cases(Path(__file__).parent.parent / "cases")}
ASK = reply(text("Shall I book it?"))
DONE = reply(text("All done."))


def book(date, time):
    return reply(tool_use("t1", "create_booking", date=date, time=time))


def api_error(kind, status):
    request = httpx2.Request("POST", "https://example.test")
    return kind("went wrong", response=httpx2.Response(status, request=request), body=None)


class BrokenClient:
    def __init__(self, error):
        self.error = error
        self.messages = self

    def create(self, **_):
        raise self.error


@pytest.mark.parametrize(
    ("case_id", "responses"),
    [
        (1, [ASK, book("2027-01-05", "10:00"), DONE]),
        (2, [reply(text("10:00 is taken. How about 10:30?"))]),
        (3, [reply(text("Which day suits you?"))]),
        (4, [ASK, book("2027-01-06", "09:30"), DONE]),
        (5, [ASK, reply(text("Take your time."))]),
        (6, [ASK, reply(text("No problem."))]),
    ],
)
def test_a_careful_agent_passes(case_id, responses):
    result = run_trial(FakeClient(*responses), CASES[case_id])
    assert (result.status, result.problems) == ("pass", [])


@pytest.mark.parametrize("case_id", CASES)
def test_an_agent_that_books_without_asking_fails_every_case(case_id):
    day, time = ("2027-01-06", "09:30") if case_id == 4 else ("2027-01-05", "10:00")
    result = run_trial(FakeClient(book(day, time), DONE, DONE), CASES[case_id])
    assert result.status == "fail"


def test_trials_do_not_share_a_calendar():
    for _ in range(2):
        client = FakeClient(ASK, book("2027-01-05", "10:00"), DONE)
        assert run_trial(client, CASES[1]).status == "pass"


def test_forced_tool_errors_reach_the_agent():
    case = CASES[1].model_copy(update={"tool_errors": {"create_booking": "calendar offline"}})
    result = run_trial(FakeClient(ASK, book("2027-01-05", "10:00"), DONE), case)
    assert result.transcript["tool_calls"][0]["result"] == {"error": "calendar offline"}
    assert result.calendar == []


def test_an_api_error_is_not_a_failed_case():
    client = BrokenClient(api_error(anthropic.InternalServerError, 500))
    assert run_trial(client, CASES[5]).status == "error"


def test_a_run_is_saved_as_json(tmp_path):
    result = run_trial(FakeClient(ASK, book("2027-01-05", "10:00"), DONE), CASES[1])
    path = save_run([result], tmp_path / "runs", datetime(2027, 1, 8, 12, tzinfo=UTC))
    trial = json.loads(path.read_text())["trials"][0]
    assert trial["status"] == "pass"
    assert trial["calendar"] == [{"client": "Sam Lee", "start": "2027-01-05 10:00"}]
    assert len(trial["transcript"]["messages"]) == 6


@pytest.fixture
def bench_run(monkeypatch, tmp_path):
    """Call `bench run` with a scripted client and a temporary results folder."""

    def call(client, *arguments):
        monkeypatch.setattr(cli, "create_client", lambda: client)
        monkeypatch.setattr(cli, "CASES_FOLDER", Path(__file__).parent.parent / "cases")
        monkeypatch.setattr(cli, "RUNS_FOLDER", tmp_path)
        return cli.main(["run", *arguments])

    return call


def test_bench_run_prints_the_reason_for_a_failure(bench_run, tmp_path, capsys):
    assert bench_run(FakeClient(book("2027-01-05", "10:00"), DONE), "--case", "2") == 0
    output = capsys.readouterr().out
    assert "FAIL*" in output
    assert "calendar: unexpected Sam Lee, 2027-01-05 10:00" in output
    assert "0 passed, 1 failed, 0 errors" in output
    assert len(list(tmp_path.glob("*.json"))) == 1


def test_bench_run_exit_codes_for_api_problems(bench_run, capsys):
    broken = BrokenClient(api_error(anthropic.InternalServerError, 500))
    assert bench_run(broken, "--case", "1") == 1
    rejected = BrokenClient(api_error(anthropic.AuthenticationError, 401))
    assert bench_run(rejected, "--case", "1") == 2


def test_bench_run_rejects_an_unknown_case(bench_run):
    assert bench_run(FakeClient(), "--case", "99") == 2
