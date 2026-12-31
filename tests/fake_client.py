"""A stand-in for the Anthropic client that replays scripted responses."""

from typing import Any

from anthropic.types import Message


def text(value: str) -> dict[str, Any]:
    return {"type": "text", "text": value}


def thinking(signature: str = "signed") -> dict[str, Any]:
    return {"type": "thinking", "thinking": "", "signature": signature}


def tool_use(id: str, name: str, **arguments: Any) -> dict[str, Any]:
    return {"type": "tool_use", "id": id, "name": name, "input": arguments}


def reply(*content: dict[str, Any], stop_reason: str | None = None) -> Message:
    """Build a real SDK message. Each one costs 100 input and 20 output tokens."""
    if stop_reason is None:
        uses_tool = any(block["type"] == "tool_use" for block in content)
        stop_reason = "tool_use" if uses_tool else "end_turn"
    return Message.model_validate(
        {
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": "fake",
            "content": list(content),
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 100, "output_tokens": 20},
        }
    )


class FakeClient:
    def __init__(self, *responses: Message) -> None:
        self._responses = list(responses)
        self.requests: list[dict[str, Any]] = []
        self.messages = self  # so that client.messages.create(...) works

    def create(self, **request: Any) -> Message:
        # Copy the list: the agent keeps appending to the original.
        self.requests.append({**request, "messages": list(request["messages"])})
        return self._responses.pop(0)
