from __future__ import annotations

from contextlib import contextmanager
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("langgraph")

from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolMessage

_EXAMPLE = Path(__file__).parents[1] / "examples" / "langgraph_agent.py"
_SPEC = spec_from_file_location("langgraph_agent", _EXAMPLE)
assert _SPEC is not None and _SPEC.loader is not None
_MODULE = module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)
build_agent = _MODULE.build_agent


class ToolCallingFakeChatModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


class FakeRunner:
    def __init__(self) -> None:
        self.code_calls: list[str] = []
        self.cleaned_up = False

    @contextmanager
    def session(self):
        try:
            yield self
        finally:
            self.cleaned_up = True

    def run(self, *, code: str):
        self.code_calls.append(code)
        return SimpleNamespace(exit_code=0, stdout="sandbox result: 45", stderr="")


def test_agent_calls_openshell_tool_and_uses_its_output():
    code = "print(sum(range(10)))"
    model = ToolCallingFakeChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "run_python_in_openshell",
                        "args": {"code": code},
                        "id": "sandbox-call-1",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content="The final answer is sandbox result: 45."),
        ]
    )
    runner = FakeRunner()
    agent = build_agent(model, runner)

    with runner.session():
        result = agent.invoke(
            {"messages": [("user", "Calculate the sum from 0 through 9.")]}
        )

    tool_messages = [
        message for message in result["messages"] if isinstance(message, ToolMessage)
    ]
    assert runner.code_calls == [code]
    assert runner.cleaned_up
    assert tool_messages[0].content == "sandbox result: 45"
    assert tool_messages[0].content in result["messages"][-1].content
