from __future__ import annotations

import importlib
import sys
from contextlib import contextmanager
from types import SimpleNamespace

from wb_openshell.tracing import (
    finish_sandbox_lifecycle_span,
    notebook_trace,
    sandbox_lifecycle_span,
)


class FakeSpan:
    def __init__(self, name: str, parent: str | None):
        self.name = name
        self.parent = parent
        self.attributes: dict[str, object] = {}

    def set_attributes(self, attributes):
        self.attributes.update(attributes)


def test_tracing_is_noop_without_mlflow_tracking_uri(monkeypatch):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    monkeypatch.delitem(sys.modules, "mlflow", raising=False)
    with notebook_trace() as parent, sandbox_lifecycle_span(
        step="exec", sandbox="box", template=None
    ) as child:
        assert parent is None
        assert child is None


def test_tracing_is_noop_when_mlflow_is_not_installed(monkeypatch):
    real_import = importlib.import_module

    def missing_mlflow(name):
        if name == "mlflow":
            raise ImportError("not installed")
        return real_import(name)

    monkeypatch.setenv("MLFLOW_TRACKING_URI", "https://mlflow.example.test")
    monkeypatch.setattr(importlib, "import_module", missing_mlflow)
    with notebook_trace() as span:
        assert span is None


def test_fake_tracer_builds_parent_and_redacted_child(monkeypatch):
    spans: list[FakeSpan] = []
    active: list[FakeSpan] = []

    @contextmanager
    def start_span(*, name):
        span = FakeSpan(name, active[-1].name if active else None)
        spans.append(span)
        active.append(span)
        try:
            yield span
        finally:
            active.pop()

    marker_key = "MARKER-API-KEY"
    marker_token = "MARKER-SA-TOKEN"
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "https://mlflow.example.test")
    monkeypatch.setenv("OPENAI_API_KEY", marker_key)
    monkeypatch.setenv("OPENSHELL_ACCESS_TOKEN", marker_token)
    monkeypatch.setitem(sys.modules, "mlflow", SimpleNamespace(start_span=start_span))

    with notebook_trace(), sandbox_lifecycle_span(
        step="exec", sandbox="box-a", template="python-safe"
    ) as child:
        finish_sandbox_lifecycle_span(
            child,
            exit_code=2,
            duration_s=1.25,
            truncated=True,
        )

    assert [span.name for span in spans] == [
        "openshell.notebook.cell",
        "openshell.sandbox.exec",
    ]
    assert spans[1].parent == "openshell.notebook.cell"
    assert spans[1].attributes == {
        "sandbox.name": "box-a",
        "sandbox.template": "python-safe",
        "sandbox.step": "exec",
        "exit_code": 2,
        "duration_s": 1.25,
        "truncated": True,
    }
    rendered = repr([span.attributes for span in spans])
    assert marker_key not in rendered
    assert marker_token not in rendered
    assert "MLFLOW_TRACKING_URI" not in rendered
