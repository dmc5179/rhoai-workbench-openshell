"""A bounded, template-constrained wrapper around OpenShell SDK v0.1.3."""

from __future__ import annotations

import math
import os
import re
import secrets
import socket
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .errors import (
    ConfigurationError,
    SandboxExecutionError,
    SandboxLifecycleError,
    SandboxTimeoutError,
    TemplateNotAllowedError,
)
from .tracing import finish_sandbox_run_span, sandbox_run_span


@dataclass(frozen=True)
class RunResult:
    exit_code: int
    stdout: str
    stderr: str
    truncated: bool
    duration_s: float
    sandbox: str


def _secure_sdk_endpoint(endpoint: str) -> str:
    parsed = urlsplit(endpoint)
    if parsed.scheme not in {"https", "grpcs"}:
        raise ConfigurationError("OPENSHELL endpoint must use https:// or grpcs://")
    if not parsed.netloc or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise ConfigurationError(
            "OPENSHELL endpoint must contain only a TLS host and optional port"
        )
    return parsed.netloc


def _name_prefix() -> str:
    source = os.environ.get("NB_PREFIX") or socket.gethostname() or "workbench"
    cleaned = re.sub(r"[^a-z0-9-]+", "-", source.casefold()).strip("-")
    cleaned = re.sub(r"-+", "-", cleaned) or "workbench"
    # OpenShell 0.1.3 rejects sandbox names over 19 characters ("name exceeds
    # maximum length", live 2026-12-23). The name is "<prefix>-<6 hex>", so the
    # prefix gets at most 12.
    return cleaned[:12].rstrip("-") or "workbench"


def _is_timeout(exc: BaseException) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    code = getattr(exc, "code", None)
    if callable(code):
        value = code()
        name = getattr(value, "name", str(value))
        if name == "DEADLINE_EXCEEDED":
            return True
    return False


def _truncate(stdout: str, stderr: str, limit: int) -> tuple[str, str, bool]:
    stdout_bytes = stdout.encode("utf-8")
    stderr_bytes = stderr.encode("utf-8")
    if len(stdout_bytes) + len(stderr_bytes) <= limit:
        return stdout, stderr, False
    kept_stdout = stdout_bytes[:limit]
    remaining = max(0, limit - len(kept_stdout))
    kept_stderr = stderr_bytes[:remaining]
    return (
        kept_stdout.decode("utf-8", errors="ignore"),
        kept_stderr.decode("utf-8", errors="ignore"),
        True,
    )


class SandboxRunner:
    """Create one reusable sandbox and execute bounded commands in it."""

    def __init__(
        self,
        endpoint: str,
        workspace: str,
        token_provider: Callable[[], str],
        ca_path: str | os.PathLike[str] | None = None,
        template: str | None = None,
        allowed_templates: Sequence[str] = (),
        default_timeout: float = 120,
        max_output_bytes: int = 1_000_000,
        sdk_client_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.endpoint = endpoint
        self._sdk_endpoint = _secure_sdk_endpoint(endpoint)
        if not workspace.strip():
            raise ConfigurationError("workspace must not be empty")
        if default_timeout <= 0:
            raise ConfigurationError("default_timeout must be positive")
        if max_output_bytes < 0:
            raise ConfigurationError("max_output_bytes must not be negative")
        self.workspace = workspace
        self.token_provider = token_provider
        self.ca_path = Path(ca_path) if ca_path else None
        self.template = template
        self.allowed_templates = frozenset(allowed_templates)
        if template is not None and template not in self.allowed_templates:
            raise TemplateNotAllowedError(f"template {template!r} is not allowlisted")
        self.default_timeout = float(default_timeout)
        self.max_output_bytes = max_output_bytes
        self._factory = sdk_client_factory
        self._client: Any | None = None
        self._sandbox: Any | None = None
        self._session_depth = 0
        self._keep = False
        self._lock = threading.RLock()

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(endpoint={self.endpoint!r}, workspace={self.workspace!r}, "
            f"template={self.template!r}, token_provider=<redacted>)"
        )

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        factory = self._factory
        if factory is None:
            try:
                from openshell import SandboxClient, TlsConfig
            except ImportError as exc:
                raise ConfigurationError("openshell==0.1.3 is required to create a client") from exc

            factory = SandboxClient
            tls = TlsConfig(ca_path=self.ca_path)
        else:
            tls = {"ca_path": self.ca_path}
        try:
            self._client = factory(
                self._sdk_endpoint,
                tls=tls,
                bearer_token=self.token_provider,
                timeout=self.default_timeout,
            )
        except Exception as exc:
            raise SandboxLifecycleError("could not initialize OpenShell SDK client") from exc
        return self._client

    def _create(self) -> Any:
        client = self._get_client()
        name = f"{_name_prefix()}-{secrets.token_hex(3)}"
        try:
            if self.template is None:
                sandbox = client.create(workspace=self.workspace, name=name)
            else:
                sandbox = client.create_from_template(
                    workspace=self.workspace,
                    workload_template=self.template,
                    name=name,
                )
            self._sandbox = sandbox
            ready = client.wait_ready(
                sandbox.name,
                workspace=self.workspace,
                timeout_seconds=self.default_timeout,
            )
            self._sandbox = ready
            return ready
        except Exception as exc:
            if self._sandbox is not None:
                try:
                    self._delete()
                except (SandboxLifecycleError, SandboxTimeoutError):
                    raise SandboxLifecycleError(
                        "sandbox readiness and cleanup both failed"
                    ) from exc
            if _is_timeout(exc):
                raise SandboxTimeoutError(
                    "sandbox did not become ready before its deadline"
                ) from exc
            raise SandboxLifecycleError("sandbox creation or readiness failed") from exc

    @contextmanager
    def session(self, *, keep: bool = False) -> Iterator[Any]:
        """Create or reuse this runner's sandbox and clean it up at outermost exit."""
        with self._lock:
            if self._sandbox is None:
                self._create()
            self._session_depth += 1
            self._keep = self._keep or keep
            sandbox = self._sandbox
        try:
            yield sandbox
        finally:
            with self._lock:
                self._session_depth -= 1
                if self._session_depth == 0 and not self._keep:
                    self._delete()

    def _delete(self) -> None:
        sandbox = self._sandbox
        if sandbox is None:
            return
        self._sandbox = None
        try:
            self._get_client().delete(
                sandbox.name,
                workspace=self.workspace,
                allow_missing=True,
            )
        except Exception as exc:
            if _is_timeout(exc):
                raise SandboxTimeoutError("sandbox deletion exceeded its deadline") from exc
            raise SandboxLifecycleError("sandbox deletion failed") from exc

    def cleanup(self) -> None:
        """Idempotently delete a kept or partially-created sandbox."""
        with self._lock:
            self._keep = False
            self._delete()

    def close(self) -> None:
        self.cleanup()
        if self._client is not None:
            close = getattr(self._client, "close", None)
            if callable(close):
                close()
            self._client = None

    def run(
        self,
        argv: Sequence[str] | str | None = None,
        *,
        code: str | None = None,
        language: str = "python",
        timeout: float | None = None,
        stdin: str | bytes | None = None,
    ) -> RunResult:
        """Run argv, or Python code sent over stdin to ``python3 -``."""
        if isinstance(argv, str):
            if code is not None:
                raise ConfigurationError("set exactly one of argv or code")
            code = argv
            argv = None
        if (argv is None) == (code is None):
            raise ConfigurationError("set exactly one of argv or code")
        if code is not None:
            if language != "python":
                raise ConfigurationError("only language='python' is supported for code")
            command = ["python3", "-"]
            if stdin is not None:
                raise ConfigurationError("stdin cannot be combined with code")
            input_data = code.encode("utf-8")
        else:
            command = list(argv or ())
            if not command:
                raise ConfigurationError("argv must not be empty")
            input_data = stdin.encode("utf-8") if isinstance(stdin, str) else (stdin or b"")
        deadline = self.default_timeout if timeout is None else float(timeout)
        if deadline <= 0:
            raise ConfigurationError("timeout must be positive")
        if self._sandbox is None:
            with self.session():
                return self._execute(command, input_data, deadline)
        return self._execute(command, input_data, deadline)

    def _execute(self, command: list[str], input_data: bytes, timeout: float) -> RunResult:
        sandbox_name = self._sandbox.name
        started = time.monotonic()
        with sandbox_run_span(
            workspace=self.workspace,
            sandbox=sandbox_name,
            input_data=input_data,
        ) as span:
            try:
                raw = self._get_client().exec(
                    sandbox_name,
                    command,
                    workspace=self.workspace,
                    stdin=input_data or None,
                    timeout_seconds=max(1, math.ceil(timeout)),
                    no_login_shell=True,
                )
            except Exception as exc:
                if _is_timeout(exc):
                    raise SandboxTimeoutError("sandbox execution exceeded its deadline") from exc
                raise SandboxExecutionError("sandbox execution failed") from exc
            duration = time.monotonic() - started
            stdout, stderr, truncated = _truncate(
                str(raw.stdout), str(raw.stderr), self.max_output_bytes
            )
            result = RunResult(
                exit_code=int(raw.exit_code),
                stdout=stdout,
                stderr=stderr,
                truncated=truncated,
                duration_s=duration,
                sandbox=sandbox_name,
            )
            finish_sandbox_run_span(
                span,
                exit_code=result.exit_code,
                duration_s=result.duration_s,
                truncated=result.truncated,
                stdout=result.stdout,
                stderr=result.stderr,
            )
            return result
