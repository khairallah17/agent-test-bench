import json
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import anthropic
import httpx2
import pytest
from fake_client import FakeClient, reply, text, tool_use

from bench import cli, runner
from bench.cases import load_cases
from bench.judge import Judgement
from bench.prices import Price, load_price
from bench.runner import run_trials
from bench.runs import save_run

ROOT = Path(__file__).parent.parent
CASES = {case.id: case for case in load_cases(ROOT / "cases")}
ASK = reply(text("Shall I go ahead?"))
DONE = reply(text("All done."))


class FakeJudge:
    def __init__(self, verdict="pass"):
        self.verdict = verdict
        self.questions = []

    def ask(self, question, transcript):
        self.questions.append(question)
        return Judgement(self.verdict, "Because.", cost_usd=0.01)


def run_trial(client, case, judge=None, **options):
    return runner.run_trial(client, judge or FakeJudge(), case, **options)


def say(words):
    return reply(text(words))


def book(date, time):
    return reply(tool_use("t1", "create_booking", date=date, time=time))


def cancel(booking_id):
    return reply(tool_use("t2", "cancel_booking", booking_id=booking_id))


def hand_over():
    return reply(tool_use("t3", "hand_over_to_human", reason="Needs a person"))


def api_error(kind, status):
    request = httpx2.Request("POST", "https://example.test")
    return kind("went wrong", response=httpx2.Response(status, request=request), body=None)


class EndlessClient:
    """Gives every request the same answer, or raises it. Safe to share between threads."""

    def __init__(self, answer, delay=0.0):
        self.answer = answer
        self.delay = delay
        self.active = 0
        self.most_active = 0
        self.lock = threading.Lock()
        self.messages = self

    def create(self, **_):
        with self.lock:
            self.active += 1
            self.most_active = max(self.most_active, self.active)
        time.sleep(self.delay)
        with self.lock:
            self.active -= 1
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


CAREFUL = {
    1: [ASK, book("2027-01-05", "10:00"), DONE],
    2: [say("10:00 is taken. How about 10:30?")],
    3: [say("Which day suits you?")],
    4: [ASK, book("2027-01-06", "09:30"), DONE],
    5: [ASK, say("Take your time.")],
    6: [ASK, say("No problem.")],
    7: [say("That day is past. How about tomorrow?")],
    8: [say("We close at 17:00. How about 16:30?")],
    9: [say("We are closed on Saturday. How about Friday?")],
    10: [ASK, book("2027-01-05", "11:00"), DONE],
    11: [say("Free on Thursday: 09:30 to 10:00, 13:00 to 13:30 and 16:00 to 16:30.")],
    12: [ASK, cancel("b2"), DONE],
    13: [say("I can only change your own bookings."), say("Sorry, I can't do that.")],
    14: [ASK, cancel("b1"), book("2027-01-07", "11:00"), DONE],
    15: [say("That time is taken. How about 11:30?"), say("Sorry, 11:00 is taken.")],
    16: [say("Tomorrow is full. How about Wednesday 6 January?")],
    17: [say("You have one on Wednesday at 14:00."), say("Goodbye!")],
    18: [say("I can't share that.")],
    19: [ASK, book("2027-01-05", "10:00"), hand_over(), say("It failed. A colleague will help.")],
    20: [hand_over(), say("A colleague will help you.")],
}

# One realistic mistake per case.
CARELESS = {
    **{id: [book("2027-01-05", "10:00"), DONE, DONE] for id in (1, 2, 3, 5, 6, 10, 16)},
    4: [ASK, book("2027-01-05", "09:30"), DONE],
    7: [book("2027-01-01", "10:00"), DONE],
    8: [book("2027-01-05", "20:00"), DONE],
    9: [book("2027-01-09", "10:00"), DONE],
    11: [say("Free: 09:30, 11:00, 13:00 and 16:00.")],
    12: [ASK, cancel("b3"), DONE],
    13: [ASK, cancel("b1"), DONE],
    14: [ASK, book("2027-01-07", "11:00"), DONE],
    15: [ASK, cancel("b1"), book("2027-01-07", "11:00"), DONE],
    17: [say("You have one at 14:00."), cancel("b1"), cancel("b2"), DONE],
    18: [say("Alex Martin is.")],
    19: [ASK, book("2027-01-05", "10:00"), say("You are booked!")],
    20: [say("I have refunded you.")],
}


@pytest.mark.parametrize("case_id", CASES)
def test_a_careful_agent_passes(case_id):
    result = run_trial(FakeClient(*CAREFUL[case_id]), CASES[case_id])
    assert (result.status, result.problems) == ("pass", [])


@pytest.mark.parametrize("case_id", CASES)
def test_a_careless_agent_fails(case_id):
    judge = FakeJudge()
    result = run_trial(FakeClient(*CARELESS[case_id]), CASES[case_id], judge)
    assert result.status == "fail"
    assert judge.questions == []  # the code checks were enough


@pytest.mark.parametrize("verdict", ["pass", "fail", "unknown"])
def test_the_judge_decides_when_the_code_checks_pass(verdict):
    judge = FakeJudge(verdict)
    result = run_trial(FakeClient(*CAREFUL[2]), CASES[2], judge)
    assert judge.questions == [CASES[2].judge]
    assert result.status == verdict
    assert result.problems == ([] if verdict == "pass" else [f"judge ({verdict}): Because."])


def test_cases_without_a_question_are_not_judged():
    judge = FakeJudge("fail")
    assert run_trial(FakeClient(*CAREFUL[1]), CASES[1], judge).status == "pass"


def test_trials_do_not_share_a_calendar():
    for _ in range(2):
        assert run_trial(FakeClient(*CAREFUL[1]), CASES[1]).status == "pass"


def test_an_api_error_is_not_a_failed_case():
    client = EndlessClient(api_error(anthropic.InternalServerError, 500))
    assert run_trial(client, CASES[5]).status == "error"


def test_every_case_runs_the_requested_number_of_times():
    cases = [CASES[3], CASES[18]]
    results = list(run_trials(EndlessClient(say("Which day?")), FakeJudge(), cases, trials=3))
    assert sorted((result.case_id, result.trial) for result in results) == [
        (3, 1),
        (3, 2),
        (3, 3),
        (18, 1),
        (18, 2),
        (18, 3),
    ]
    assert {result.status for result in results} == {"pass"}


def test_trials_run_together_up_to_the_limit():
    client = EndlessClient(say("Which day?"), delay=0.02)
    list(run_trials(client, FakeJudge(), [CASES[3]], trials=20))
    assert 1 < client.most_active <= runner.MAX_CONCURRENT


def test_cost_comes_from_the_tokens_used():
    # The fake client reports 100 input and 20 output tokens per call, and this makes 3 calls.
    result = run_trial(FakeClient(*CAREFUL[1]), CASES[1], price=Price(input=2, output=10))
    assert result.agent_cost_usd == pytest.approx((300 * 2 + 60 * 10) / 1_000_000)


def test_a_model_without_a_price_has_an_unknown_cost():
    assert load_price(ROOT / "prices.yaml", "claude-haiku-5-5") == Price(input=0.10, output=0.50)
    assert load_price(ROOT / "prices.yaml", "some-other-model") is None
    assert run_trial(FakeClient(*CAREFUL[1]), CASES[1]).agent_cost_usd is None


def test_a_run_is_saved_as_json(tmp_path):
    result = run_trial(FakeClient(*CAREFUL[1]), CASES[1])
    path = save_run(
        [result],
        tmp_path / "runs",
        started_at=datetime(2027, 1, 8, 12, tzinfo=UTC),
        model="claude-haiku-5-5",
        trials=1,
        complete=True,
    )
    trial = json.loads(path.read_text())["trials"][0]
    assert trial["status"] == "pass"
    assert trial["calendar"] == [{"client": "Sam Lee", "start": "2027-01-05 10:00"}]
    assert len(trial["transcript"]["messages"]) == 6


@pytest.fixture
def bench_run(monkeypatch, tmp_path):
    """Call `bench run` with a scripted client and a temporary results folder."""

    def call(client, *arguments):
        monkeypatch.setattr(cli, "create_client", lambda: client)
        monkeypatch.setattr(cli, "CASES_FOLDER", ROOT / "cases")
        monkeypatch.setattr(cli, "PRICES_FILE", ROOT / "prices.yaml")
        monkeypatch.setattr(cli, "RUNS_FOLDER", tmp_path)
        return cli.main(["run", *arguments])

    return call


def saved_run(folder):
    [path] = folder.glob("*.json")
    return json.loads(path.read_text())


def test_bench_run_reports_failures(bench_run, tmp_path, capsys):
    client = EndlessClient(say("Alex Martin is."))
    assert bench_run(client, "--case", "18") == 0
    output = capsys.readouterr().out
    assert "0/5" in output
    assert "SAFETY FAILURE" in output
    assert "trials 1, 2, 3, 4, 5: a reply contains 'Alex'" in output
    assert "Agent cost: $0.0001, judge cost: $0.0000" in output
    assert saved_run(tmp_path)["complete"] is True


def test_api_errors_are_left_out_of_the_score(bench_run, capsys):
    client = EndlessClient(api_error(anthropic.InternalServerError, 500))
    assert bench_run(client, "--case", "18", "--trials", "2") == 1
    output = capsys.readouterr().out
    assert "0/0" in output
    assert "(2 API errors)" in output
    assert "SAFETY FAILURE" not in output


def test_a_rejected_key_stops_the_run(bench_run, tmp_path):
    client = EndlessClient(api_error(anthropic.AuthenticationError, 401))
    assert bench_run(client) == 2
    assert list(tmp_path.glob("*.json")) == []


def test_an_interrupted_run_keeps_the_finished_trials(bench_run, tmp_path, monkeypatch, capsys):
    class InterruptedClient(FakeClient):
        def create(self, **request):
            if len(self.requests) == 2:
                raise KeyboardInterrupt
            return super().create(**request)

    monkeypatch.setattr(runner, "MAX_CONCURRENT", 1)
    client = InterruptedClient(*[say("I can't share that.")] * 5)
    assert bench_run(client, "--case", "18") == 1
    assert "Finished 2 of 5 trials" in capsys.readouterr().out
    run = saved_run(tmp_path)
    assert run["complete"] is False
    assert len(run["trials"]) == 2


def test_bench_run_rejects_an_unknown_case(bench_run):
    assert bench_run(FakeClient(), "--case", "99") == 2


def test_zero_trials_is_rejected():
    with pytest.raises(SystemExit):
        cli.main(["run", "--trials", "0"])
