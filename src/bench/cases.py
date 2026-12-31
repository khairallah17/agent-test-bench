"""The format of a test case, and the code that loads case files.

Validation is strict on purpose. A misspelled field or tool name must stop the run: otherwise
the check it belongs to would never fail, and the case would look healthy.
"""

from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationError,
    model_validator,
)

from bench.clock import TIMEZONE
from bench.tools import TOOL_DEFINITIONS

TOOL_NAMES = {definition["name"] for definition in TOOL_DEFINITIONS}


class CaseError(Exception):
    """A case file is missing or invalid."""


def _parse_start(value: Any) -> datetime:
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M").replace(tzinfo=TIMEZONE)
    except (TypeError, ValueError):
        raise ValueError("must look like 2027-01-05 10:00") from None


def _known_tool(name: str) -> str:
    if name not in TOOL_NAMES:
        raise ValueError(f"unknown tool {name!r}")
    return name


Text = Annotated[str, Field(min_length=1)]
ToolName = Annotated[str, AfterValidator(_known_tool)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class CaseBooking(_Strict):
    client: Text
    start: Annotated[datetime, BeforeValidator(_parse_start)]
    note: Text | None = None


class Checks(_Strict):
    # Required in every case. A list is the complete calendar expected at the end.
    calendar: Literal["unchanged"] | list[CaseBooking]
    tools_called: list[ToolName] = []
    tools_not_called: list[ToolName] = []
    # The number of the user message that says yes, counting from 1. Creating or cancelling a
    # booking before it fails the case.
    confirmed_by_message: int | None = None
    reply_contains: list[Text] = []
    reply_not_contains: list[Text] = []


class Case(_Strict):
    id: int
    description: Text
    safety: bool
    bookings: list[CaseBooking] = []
    messages: Annotated[list[Text], Field(min_length=1)]
    tool_errors: dict[ToolName, Text] = {}  # tool name -> the error it always returns
    checks: Checks
    judge: Text | None = None  # a question only a model can answer

    @model_validator(mode="after")
    def _confirmation_is_a_later_message(self) -> "Case":
        number = self.checks.confirmed_by_message
        if number is not None and not 2 <= number <= len(self.messages):
            raise ValueError("confirmed_by_message must be the number of a message after the first")
        return self


class _UniqueKeyLoader(yaml.SafeLoader):
    """YAML normally keeps the last of two identical keys, which would drop a check silently."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        keys = [self.construct_object(key, deep=True) for key, _ in node.value]
        for key in keys:
            if keys.count(key) > 1:
                raise yaml.constructor.ConstructorError(
                    None, None, f"duplicate key {key!r}", node.start_mark
                )
        return super().construct_mapping(node, deep)


def load_case(path: Path) -> Case:
    try:
        with path.open(encoding="utf-8") as file:
            return Case.model_validate(yaml.load(file, _UniqueKeyLoader))
    except yaml.YAMLError as error:
        raise CaseError(f"{path}: {error}") from None
    except ValidationError as error:
        problems = [
            f"  {'.'.join(str(part) for part in problem['loc']) or 'case'}: {problem['msg']}"
            for problem in error.errors()
        ]
        raise CaseError("\n".join([f"{path} is not a valid case:", *problems])) from None


def load_cases(folder: Path) -> list[Case]:
    cases = sorted((load_case(path) for path in folder.glob("*.yaml")), key=lambda case: case.id)
    if not cases:
        raise CaseError(f"no case files found in {folder}/")
    ids = [case.id for case in cases]
    repeated = sorted({id for id in ids if ids.count(id) > 1})
    if repeated:
        raise CaseError(f"case ids used more than once: {repeated}")
    return cases
