"""Optional, content-redacting MLflow tracing."""

from __future__ import annotations

import importlib
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager


def _set_attributes(span: object, attributes: Mapping[str, object]) -> None:
    setter = getattr(span, "set_attributes", None)
    if callable(setter):
        setter(dict(attributes))
        return
    set_one = getattr(span, "set_attribute", None)
    if callable(set_one):
        for key, value in attributes.items():
            set_one(key, value)


@contextmanager
def _optional_span(name: str, attributes: Mapping[str, object]) -> Iterator[object | None]:
    if not os.environ.get("MLFLOW_TRACKING_URI"):
        yield None
        return
    try:
        mlflow = importlib.import_module("mlflow")
        start_span = mlflow.start_span
    except (ImportError, AttributeError):
        yield None
        return
    with start_span(name=name) as span:
        _set_attributes(span, attributes)
        yield span


@contextmanager
def notebook_trace(*, name: str = "openshell.notebook.cell") -> Iterator[object | None]:
    """Create the parent trace for one notebook cell, or no-op without MLflow."""
    with _optional_span(name, {"component": "wb_openshell"}) as span:
        yield span


@contextmanager
def sandbox_lifecycle_span(
    *, step: str, sandbox: str, template: str | None
) -> Iterator[object | None]:
    """Create a child span containing only fixed, non-sensitive lifecycle metadata."""
    with _optional_span(
        f"openshell.sandbox.{step}",
        {
            "sandbox.name": sandbox,
            "sandbox.template": template or "default",
            "sandbox.step": step,
        },
    ) as span:
        yield span


def finish_sandbox_lifecycle_span(
    span: object | None,
    *,
    exit_code: int,
    duration_s: float,
    truncated: bool,
) -> None:
    """Attach bounded result metadata; never attach command, content, tokens, or env values."""
    if span is None:
        return
    _set_attributes(
        span,
        {
            "exit_code": exit_code,
            "duration_s": duration_s,
            "truncated": truncated,
        },
    )
