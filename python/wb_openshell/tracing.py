"""Optional, content-redacting MLflow tracing."""

from __future__ import annotations

import importlib
import os
import re
from collections.abc import Iterator, Mapping
from contextlib import contextmanager

_SPAN_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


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
    # MLflow records the message and stacktrace of any exception that leaves
    # start_span(). Exceptions here can carry caller secrets, so keep them
    # inside this frame, mark the span with the exception type only, and
    # re-raise after the MLflow span has closed.
    error: BaseException | None = None
    with start_span(name=name) as span:
        _set_attributes(span, attributes)
        try:
            yield span
        except BaseException as exc:
            error = exc
            _mark_error(span, exc)
    if error is not None:
        raise error


def _mark_error(span: object, exc: BaseException) -> None:
    try:
        _set_attributes(span, {"error.type": type(exc).__name__})
        set_status = getattr(span, "set_status", None)
        if callable(set_status):
            set_status("ERROR")
    except Exception:
        pass


def _check_span_name(name: str) -> str:
    if not isinstance(name, str) or not _SPAN_NAME_RE.fullmatch(name):
        raise ValueError(
            "trace name must be 1-128 characters of letters, digits, '.', '_' or '-'"
        )
    return name


@contextmanager
def notebook_trace(*, name: str = "openshell.notebook.cell") -> Iterator[object | None]:
    """Create the parent trace for one notebook cell, or no-op without MLflow."""
    _check_span_name(name)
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
