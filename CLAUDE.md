# Agent test bench

Runs a booking agent against 20 test cases, 5 times each, and grades the results.
Reports pass rate, cost and speed, and compares them with the last accepted run.
Blocks a change that makes the agent worse.

## Stack

Python 3.12, `uv`, `pytest`, `ruff`.

- `uv run bench --help`
- `uv run pytest`
- `uv run ruff check . && uv run ruff format --check .`

## Rules

- Propose a plan and wait for my approval before writing code.
- Work on one milestone at a time. Add no features outside the plan; put ideas in `IDEAS.md`.
- Unit tests never call the real API; use a fake model client.
- Never read or print `.env`.
- Never change a test case or a check just to make a run pass.
- Explain non-obvious design choices so I can defend them.
