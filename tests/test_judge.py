import json
from pathlib import Path

import pytest
from fake_client import FakeClient, reply, text, thinking, tool_use

from bench import cli
from bench.agent import Agent
from bench.calendar import Calendar
from bench.judge import JUDGE_MODEL, Judge, JudgeError, render_transcript
from bench.prices import Price
from bench.tools import Toolbox

ROOT = Path(__file__).parent.parent


def answer(verdict, reason="Because."):
    return reply(thinking(), text(json.dumps({"reason": reason, "verdict": verdict})))


@pytest.fixture
def transcript():
    client = FakeClient(
        reply(thinking(), tool_use("t1", "list_free_slots", date="2027-01-09")),
        reply(text("We are closed.")),
    )
    return Agent(client, Toolbox(Calendar(), "Sam Lee")).run(["Saturday?"]).to_dict()


def test_transcripts_are_rendered_with_tool_calls_and_without_thinking(transcript):
    assert render_transcript(transcript).split("\n\n") == [
        "CLIENT: Saturday?",
        'TOOL CALL: list_free_slots {"date": "2027-01-09"}',
        'TOOL RESULT: {"date": "2027-01-09", "free_slots": []}',
        "AGENT: We are closed.",
    ]


def test_the_judge_sees_the_question_and_the_transcript(transcript):
    client = FakeClient(answer("fail", "It offered nothing."))
    judgement = Judge(client, Price(input=2, output=10)).ask("Did it offer a day?", transcript)
    assert (judgement.verdict, judgement.reason) == ("fail", "It offered nothing.")
    assert judgement.cost_usd == pytest.approx((100 * 2 + 20 * 10) / 1_000_000)
    [request] = client.requests
    assert request["model"] == JUDGE_MODEL
    assert "Did it offer a day?" in request["messages"][0]["content"]
    assert "We are closed." in request["messages"][0]["content"]


@pytest.mark.parametrize(
    "response",
    [
        reply(text("pass")),
        reply(text('{"reason": "Hm.", "verdict": "maybe"}')),
        reply(text('{"reason": "Cut of'), stop_reason="max_tokens"),
        reply(stop_reason="refusal"),
    ],
)
def test_unusable_answers_are_errors_not_verdicts(transcript, response):
    with pytest.raises(JudgeError):
        Judge(FakeClient(response)).ask("Did it offer a day?", transcript)


class ScriptedClient:
    """Answers as the agent, or as the judge when a JSON answer is asked for."""

    def __init__(self, agent, judge):
        self.agent, self.judge = agent, judge
        self.agent_calls = 0
        self.messages = self

    def create(self, **request):
        if "format" in request["output_config"]:
            return self.judge
        self.agent_calls += 1
        return self.agent


@pytest.fixture
def bench(monkeypatch, tmp_path):
    def call(client, *arguments):
        monkeypatch.setattr(cli, "create_client", lambda: client)
        monkeypatch.setattr(cli, "CASES_FOLDER", ROOT / "cases")
        monkeypatch.setattr(cli, "PRICES_FILE", ROOT / "prices.yaml")
        monkeypatch.setattr(cli, "RUNS_FOLDER", tmp_path)
        return cli.main([str(argument) for argument in arguments])

    return call


@pytest.fixture
def saved_run(bench, tmp_path):
    """A run of case 9 with two trials, which the judge failed."""
    client = ScriptedClient(reply(text("We are closed.")), answer("fail", "No other day."))
    assert bench(client, "run", "--case", 9, "--trials", 2) == 0
    [path] = tmp_path.glob("*.json")
    return path


def statuses(path):
    return [trial["status"] for trial in json.loads(path.read_text())["trials"]]


def test_grading_again_keeps_the_original_and_does_not_run_the_agent(bench, saved_run, capsys):
    original = saved_run.read_bytes()
    client = ScriptedClient(None, answer("pass"))
    assert bench(client, "grade", saved_run) == 0
    assert client.agent_calls == 0
    assert saved_run.read_bytes() == original
    [regraded] = saved_run.parent.glob("*_graded_*.json")
    assert statuses(saved_run) == ["fail", "fail"]
    assert statuses(regraded) == ["pass", "pass"]


def test_a_judge_error_is_not_a_failed_trial(bench, saved_run):
    assert bench(ScriptedClient(None, reply(text("hm"))), "grade", saved_run) == 1
    [regraded] = saved_run.parent.glob("*_graded_*.json")
    assert statuses(regraded) == ["error", "error"]


def test_runs_saved_before_the_judge_existed_can_be_graded(bench, saved_run):
    run = json.loads(saved_run.read_text())
    for trial in run["trials"]:
        del trial["agent_error"], trial["judgement"], trial["agent_cost_usd"]
    run["trials"][1].update(status="error", problems=["API error: overloaded"])
    saved_run.write_text(json.dumps(run))
    assert bench(ScriptedClient(None, answer("pass")), "grade", saved_run) == 1
    [regraded] = saved_run.parent.glob("*_graded_*.json")
    assert statuses(regraded) == ["pass", "error"]
    assert json.loads(regraded.read_text())["trials"][1]["problems"] == ["API error: overloaded"]


def write_labels(folder, run_name, first, second):
    path = folder / "labels.yaml"
    path.write_text(
        f"run: {run_name}\nlabels:\n"
        f"  - {{case: 9, trial: 1, label: {first}}}\n"
        f"  - {{case: 9, trial: 2, label: {second}}}\n"
    )
    return path


def test_the_judge_is_compared_with_hand_labels(bench, saved_run, capsys):
    labels = write_labels(saved_run.parent, saved_run.name, "fail", "pass")
    client = ScriptedClient(None, answer("fail", "No other day."))
    assert bench(client, "grade", saved_run, "--labels", labels) == 0
    output = capsys.readouterr().out
    assert "The judge agrees with 1 of 2 labels" in output
    assert output.count("No other day.") == 1  # only where they differ
    assert list(saved_run.parent.glob("*_graded_*.json")) == []


@pytest.mark.parametrize(
    ("run_name", "label", "message"),
    [(None, "", "labels.0.label"), ("other.json", "pass", "other.json")],
    ids=["unfinished", "wrong run"],
)
def test_labels_must_be_complete_and_match_the_run(
    bench, saved_run, capsys, run_name, label, message
):
    labels = write_labels(saved_run.parent, run_name or saved_run.name, label, "pass")
    assert bench(ScriptedClient(None, None), "grade", saved_run, "--labels", labels) == 2
    assert message in capsys.readouterr().err


def test_a_missing_run_file_is_reported(bench, tmp_path, capsys):
    assert bench(ScriptedClient(None, None), "grade", tmp_path / "nothing.json") == 2
    assert "cannot read" in capsys.readouterr().err
