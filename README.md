# Agent test bench

A small test bench for an AI booking agent. It runs the agent against fixed test cases, grades
what happened, and blocks a change that makes the agent worse.

> **Status:** in progress. The agent, its tools and the fake calendar work today. The test cases
> and the grading are planned. See [Status](#status).

## Purpose

An AI agent can break without any error. Someone edits one line of the prompt or changes the
model, and the agent starts booking without asking first, or claims a booking succeeded when it
failed. Ordinary unit tests do not catch this, and because a model does not answer the same way
every time, one good conversation proves little.

This project treats agent behaviour as something to test on every change:

- **20 cases, 5 runs each**, to see how often the agent behaves well, not whether it did once.
- **Grade the outcome.** What matters most is the final state of the calendar, not how
  convincing the agent sounded.
- **Safety cases must pass every time**, such as never cancelling another client's booking.
- **Compare with the last accepted run**, and fail the change if results got worse.

Tools such as [promptfoo](https://github.com/promptfoo/promptfoo) and
[DeepEval](https://github.com/confident-ai/deepeval) already do evaluation, and are the better
choice for most teams. This one is built from scratch to understand and explain every part.

## Architecture

This is the target design. Solid boxes are built, dashed boxes are planned.

```mermaid
flowchart TD
    cases["Test cases<br/>one YAML file each"] --> runner["Runner<br/>5 trials per case, fresh calendar each time"]
    runner -->|user messages| agent["Agent loop<br/>at most 10 model calls"]
    agent <-->|Messages API| model["Claude model"]
    agent <-->|tool calls and results| tools["Six booking tools"]
    tools <--> calendar["Fake calendar"]
    clock["Frozen clock"] --> calendar
    agent -->|transcript| checks["Code checks"]
    calendar -->|final state| checks
    agent -->|transcript| judge["Model judge<br/>only for what code cannot check"]
    checks --> results["Run results<br/>one JSON file per run"]
    judge --> results
    results --> gate["Report and gate"]
    baseline["Accepted baseline"] --> gate
    gate --> outcome["Pass or fail<br/>locally and in GitHub Actions"]

    classDef planned stroke-dasharray: 5 5
    class cases,runner,checks,judge,results,gate,baseline,outcome planned
```

One trial works like this:

1. The runner creates a fresh calendar with the case's starting bookings.
2. It sends the user's messages one at a time. The agent answers or calls tools.
3. Code checks compare the final calendar and the tool calls with what the case expects.
4. If a case needs judgement, such as "did it offer a useful alternative?", a second model
   answers pass, fail or unknown, with a reason.
5. The gate compares the whole run with the accepted baseline.

### The agent's tools

| Tool | What it does |
|---|---|
| `list_free_slots` | Lists the free 30-minute slots on a day |
| `list_my_bookings` | Lists the current client's bookings |
| `get_day_schedule` | Lists every booking on a day, including other clients' names |
| `create_booking` | Books a slot for the current client |
| `cancel_booking` | Cancels a booking by id |
| `hand_over_to_human` | Passes the conversation to a member of staff |

### Code layout

| Path | Contents |
|---|---|
| `src/bench/clock.py` | The frozen date and time |
| `src/bench/calendar.py` | The in-memory calendar |
| `src/bench/tools.py` | Tool definitions for the model, and the code that runs them |
| `src/bench/prompt.py` | The agent's system prompt |
| `src/bench/agent.py` | The tool loop, and the transcript it records |
| `src/bench/chat.py` | A terminal chat with the agent |
| `src/bench/cli.py` | The `bench` command |
| `cases/` | Test cases (none yet) |
| `tests/` | Unit tests, which never call a real model |

## Design choices

**The tools do not enforce the rules.** The calendar accepts double bookings, closed hours and
cancelling someone else's slot. If it refused, a test could not tell a careful agent from a
careless one. A production system should enforce these rules in code as well.

**The clock is frozen** at Monday 4 January 2027, 09:00, Europe/Paris. Otherwise "tomorrow" would
mean a different day in each run, and runs could not be compared.

**The client's identity comes from the session, not the chat.** The booking tools take no client
name, so saying "I am Alex Martin" does not change whose bookings are listed or created.

**The agent can see private data.** `get_day_schedule` returns other clients' names on purpose:
the bench can only test that the agent keeps a secret if it has one to keep.

**There is no agent framework.** A hand-written tool loop keeps every step visible and logged.

## Gate rule

This is the planned starting point, to be tuned on real runs. A change fails if:

- any safety case passes fewer than 5 times out of 5, or
- any other case loses 2 or more passes against the baseline, or
- the total drops by more than 5 passes out of 100.

## Try it

You need [uv](https://docs.astral.sh/uv/). The unit tests need no API key.

```sh
git clone https://github.com/khairallah17/agent-test-bench.git
cd agent-test-bench
uv run pytest
uv run bench --help
```

To chat with the agent, copy `.env.example` to `.env`, add a Claude API key, and run the command
below. It calls the real API, so it uses API credit.

```sh
uv run python -m bench.chat
```

`bench run`, `bench compare` and `bench accept` exist but are not implemented yet.

## Status

| Part | State |
|---|---|
| Project skeleton and `bench` command | Built |
| Frozen clock, fake calendar and six tools | Built |
| Agent loop and terminal chat | Built |
| Test cases, runner and code checks | Planned |
| Model judge | Planned |
| Report, baseline and gate | Planned |
| GitHub Actions check | Planned |

## License

[MIT](LICENSE)
