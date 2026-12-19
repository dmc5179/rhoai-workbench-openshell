from __future__ import annotations

import sys
from contextlib import contextmanager
from types import SimpleNamespace

from wb_openshell.tracing import finish_sandbox_run_span, sandbox_run_span


class FakeSpan:
    def __init__(self):
        self.attributes: dict[str, object] = {}

    def set_attributes(self, attributes):
        self.attributes.update(attributes)


def test_tracing_is_noop_without_mlflow_tracking_uri(monkeypatch):
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    monkeypatch.delitem(sys.modules, "mlflow", raising=False)
    with sandbox_run_span(
        workspace="project-a", sandbox="box", input_data=b"secret"
    ) as span:
        assert span is None


def test_fake_mlflow_span_contains_metadata_but_not_content(monkeypatch):
    spans: list[FakeSpan] = []

    @contextmanager
    def start_span(*, name):
        assert name == "openshell.sandbox.run"
        span = FakeSpan()
        spans.append(span)
        yield span

    monkeypatch.setenv("MLFLOW_TRACKING_URI", "https://mlflow.example.test")
    monkeypatch.setenv("WB_USER_SELF_REPORTED", "user@example.test")
    monkeypatch.setitem(sys.modules, "mlflow", SimpleNamespace(start_span=start_span))
    marker_input = b"MARKER-INPUT-CODE"
    marker_stdout = "MARKER-STDOUT"
    marker_stderr = "MARKER-STDERR"
    with sandbox_run_span(
        workspace="project-a", sandbox="box-a", input_data=marker_input
    ) as span:
        finish_sandbox_run_span(
            span,
            exit_code=2,
            duration_s=1.25,
            truncated=True,
            stdout=marker_stdout,
            stderr=marker_stderr,
        )
    attributes = spans[0].attributes
    assert attributes["sandbox"] == "box-a"
    assert attributes["workspace"] == "project-a"
    assert attributes["exit_code"] == 2
    assert attributes["duration_s"] == 1.25
    assert attributes["truncated"] is True
    assert attributes["wb.user.self_reported"] == "user@example.test"
    rendered = repr(attributes)
    assert marker_input.decode() not in rendered
    assert marker_stdout not in rendered
    assert marker_stderr not in rendered
    assert attributes["input_bytes"] == len(marker_input)
    assert "input_sha256" in attributes
