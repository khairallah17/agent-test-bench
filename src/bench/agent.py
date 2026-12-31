"""The booking agent: a hand-written tool loop around the Messages API."""

import json
import time
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from typing import Any

from anthropic import Anthropic
from anthropic.types import Message, MessageParam, ToolResultBlockParam

from bench.prompt import build_system_prompt
from bench.tools import TOOL_DEFINITIONS, Toolbox

DEFAULT_MODEL = "claude-haiku-5-5"
# Set explicitly, so a change of the API's default cannot change results unnoticed.
EFFORT = "medium"
MAX_TOKENS = 16_000  # per model call, thinking included
MAX_MODEL_CALLS = 10  # per conversation


@dataclass(frozen=True)
class ToolCall:
    turn: int  # which user message it followed, from 1: shows if it came before a "yes"
    name: str
    arguments: dict[str, Any]
    result: dict[str, Any]
    is_error: bool


@dataclass
class Transcript:
    model: str
    system: str
    messages: list[MessageParam] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    duration_seconds: float = 0.0
    # None while the conversation can go on. Then "completed", "call_limit", or the API's own
    # stop reason when it is one the loop cannot continue from, such as "refusal".
    end_reason: str | None = None

    def assistant_texts(self) -> list[str]:
        """Everything the agent wrote, including text next to a tool call."""
        return [
            block.text
            for message in self.messages
            if message["role"] == "assistant"
            for block in message["content"]
            if block.type == "text"
        ]

    def to_dict(self) -> dict[str, Any]:
        """A copy that can be saved as JSON."""
        return {
            **vars(self),
            "messages": [
                {"role": message["role"], "content": _content_to_json(message["content"])}
                for message in self.messages
            ],
            "tool_calls": [asdict(call) for call in self.tool_calls],
        }


class Agent:
    """One conversation with one client."""

    def __init__(self, client: Anthropic, toolbox: Toolbox, model: str = DEFAULT_MODEL) -> None:
        self._client = client
        self._toolbox = toolbox
        self._turn = 0
        self.transcript = Transcript(model=model, system=build_system_prompt(toolbox.client))

    def run(self, user_messages: Iterable[str]) -> Transcript:
        """Send each message once the previous one is answered."""
        for text in user_messages:
            if self.send(text) is None:
                return self.transcript
        self.transcript.end_reason = "completed"
        return self.transcript

    def send(self, text: str) -> str | None:
        """Send one user message. Returns the reply, or None if the conversation had to stop."""
        if self.transcript.end_reason is not None:
            raise RuntimeError(f"conversation is over: {self.transcript.end_reason}")
        started = time.perf_counter()
        try:
            return self._answer(text)
        finally:
            # Measured per message, so time spent typing in the chat is not counted.
            self.transcript.duration_seconds += time.perf_counter() - started

    def _answer(self, text: str) -> str | None:
        self._turn += 1
        self.transcript.messages.append({"role": "user", "content": text})
        while self.transcript.model_calls < MAX_MODEL_CALLS:
            response = self._call_model()
            # Every block goes back exactly as received. Thinking blocks look empty but are
            # signed, and the API can reject a history in which they were changed.
            self.transcript.messages.append({"role": "assistant", "content": response.content})
            if response.stop_reason == "end_turn":
                return "\n".join(block.text for block in response.content if block.type == "text")
            if response.stop_reason != "tool_use":
                # For example "max_tokens": a tool call may be cut off, so none are run.
                self.transcript.end_reason = response.stop_reason or "unknown"
                return None
            # Tools run even on the last allowed call. Otherwise a forbidden action requested
            # there would leave no trace in the calendar.
            self.transcript.messages.append({"role": "user", "content": self._run_tools(response)})
        self.transcript.end_reason = "call_limit"
        return None

    def _call_model(self) -> Message:
        response = self._client.messages.create(
            model=self.transcript.model,
            max_tokens=MAX_TOKENS,
            system=self.transcript.system,
            tools=TOOL_DEFINITIONS,
            output_config={"effort": EFFORT},
            messages=self.transcript.messages,
        )
        self.transcript.model_calls += 1
        self.transcript.input_tokens += response.usage.input_tokens
        self.transcript.output_tokens += response.usage.output_tokens
        return response

    def _run_tools(self, response: Message) -> list[ToolResultBlockParam]:
        """Run every requested tool. All results go back together in one user message."""
        results: list[ToolResultBlockParam] = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            result = self._toolbox.run(block.name, block.input)
            self.transcript.tool_calls.append(
                ToolCall(self._turn, block.name, block.input, result.content, result.is_error)
            )
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": json.dumps(result.content),
                    "is_error": result.is_error,
                }
            )
        return results


def _content_to_json(content: Any) -> Any:
    if isinstance(content, str):
        return content
    return [block if isinstance(block, dict) else block.to_dict() for block in content]
