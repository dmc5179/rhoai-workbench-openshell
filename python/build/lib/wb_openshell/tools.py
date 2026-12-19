"""Small tool adapters; framework packages remain optional."""

from __future__ import annotations

from typing import Any

from .client import RunResult, SandboxRunner
from .config import from_env


def run_python(code: str, runner: SandboxRunner | None = None) -> RunResult:
    """Run Python code in a bounded sandbox, creating a runner from env if needed."""
    active_runner = runner or from_env()
    return active_runner.run(code=code)


def langchain_tool(runner: SandboxRunner) -> Any:
    """Return a LangChain/LangGraph-compatible tool without requiring that dependency."""
    try:
        from langchain_core.tools import StructuredTool
    except ImportError as exc:
        raise ImportError("install langchain-core to use langchain_tool()") from exc

    def invoke(code: str) -> str:
        result = run_python(code, runner=runner)
        return result.stdout if result.exit_code == 0 else result.stderr

    return StructuredTool.from_function(
        func=invoke,
        name="run_python_in_openshell",
        description="Run Python code inside an OpenShell sandbox under its configured policy.",
    )
