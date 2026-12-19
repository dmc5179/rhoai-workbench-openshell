"""Optional, content-redacting MLflow tracing."""

from __future__ import annotations

import hashlib
import importlib
import os
from collections.abc import Iterator
from contextlib import contextmanager


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _set_attributes(span: object, attributes: dict[str, object]) -> None:
    setter = getattr(span, "set_attributes", None)
    if callable(setter):
        setter(attributes)
        return
    set_one = getattr(span, "set_attribute", None)
    if callable(set_one):
        for key, value in attributes.items():
            set_one(key, value)


@contextmanager
def sandbox_run_span(*, workspace: str, sandbox: str, input_data: bytes) -> Iterator[object | None]:
    """Create an MLflow span only when both MLflow and its tracking URI are present."""
    if not os.environ.get("MLFLOW_TRACKING_URI"):
        yield None
        return
    try:
        mlflow = importlib.import_module("mlflow")
        start_span = mlflow.start_span
    except (ImportError, AttributeError):
        yield None
        return
    with start_span(name="openshell.sandbox.run") as span:
        attributes: dict[str, object] = {
            "sandbox": sandbox,
            "workspace": workspace,
            "input_bytes": len(input_data),
            "input_sha256": _digest(input_data),
        }
        self_reported = os.environ.get("WB_USER_SELF_REPORTED")
        if self_reported:
            attributes["wb.user.self_reported"] = self_reported
        _set_attributes(span, attributes)
        yield span


def finish_sandbox_run_span(
    span: object | None,
    *,
    exit_code: int,
    duration_s: float,
    truncated: bool,
    stdout: str,
    stderr: str,
) -> None:
    if span is None:
        return
    stdout_bytes = stdout.encode("utf-8")
    stderr_bytes = stderr.encode("utf-8")
    _set_attributes(
        span,
        {
            "exit_code": exit_code,
            "duration_s": duration_s,
            "truncated": truncated,
            "stdout_bytes": len(stdout_bytes),
            "stdout_sha256": _digest(stdout_bytes),
            "stderr_bytes": len(stderr_bytes),
            "stderr_sha256": _digest(stderr_bytes),
        },
    )
