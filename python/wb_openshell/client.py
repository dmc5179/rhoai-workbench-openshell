"""A bounded, template-constrained wrapper around OpenShell SDK v0.1.3."""

from __future__ import annotations

import math
import os
import re
import secrets
import socket
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from ipaddress import ip_address
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any
from urllib.parse import urlsplit

from .errors import (
    ConfigurationError,
    PythonRuntimeUnavailableError,
    SandboxExecutionError,
    SandboxLifecycleError,
    SandboxTimeoutError,
    TemplateNotAllowedError,
)
from .tracing import finish_sandbox_lifecycle_span, sandbox_lifecycle_span

_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}\Z")
_PROTOCOL_RE = re.compile(r"[a-z][a-z0-9_-]{0,31}\Z")
_ENV_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_DNS_LABEL_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")
_ENFORCEMENT_VALUES = {"enforce", "audit"}
_ACCESS_VALUES = {"read_only", "read_write", "full"}


def _validated_name(value: str, kind: str) -> str:
    if not isinstance(value, str) or not _NAME_RE.fullmatch(value):
        raise ConfigurationError(
            f"{kind} must be 1-63 characters containing only letters, digits, '.', '_' or '-'"
        )
    return value


def _validated_host(host: str) -> str:
    if not isinstance(host, str) or not host or host != host.strip():
        raise ConfigurationError("network endpoint host must not be empty or contain whitespace")
    if any(character in host for character in ("/", "?", "#", "@")) or "://" in host:
        raise ConfigurationError(
            "network endpoint host must not contain a scheme, path or userinfo"
        )
    try:
        address = ip_address(host)
        effective_address = getattr(address, "ipv4_mapped", None) or address
        if (
            effective_address.is_loopback
            or effective_address.is_link_local
            or effective_address.is_unspecified
            or str(effective_address) == "169.254.169.254"
        ):
            raise ConfigurationError(
                "network endpoint host must not be loopback, link-local, unspecified, "
                "or the cloud metadata address"
            )
        return host
    except ValueError:
        pass
    try:
        ascii_host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ConfigurationError("network endpoint host is not valid DNS or an IP address") from exc
    if len(ascii_host) > 253 or any(
        not _DNS_LABEL_RE.fullmatch(label) for label in ascii_host.rstrip(".").split(".")
    ):
        raise ConfigurationError("network endpoint host is not valid DNS or an IP address")
    return ascii_host.rstrip(".")


@dataclass(frozen=True)
class NetworkEndpoint:
    """Allowlisted endpoint fields supported by the OpenShell 0.1.3 policy."""

    host: str
    port: int
    protocol: str
    enforcement: str = "enforce"
    access: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "host", _validated_host(self.host))
        if (
            isinstance(self.port, bool)
            or not isinstance(self.port, int)
            or not 1 <= self.port <= 65535
        ):
            raise ConfigurationError(
                "network endpoint port must be an integer from 1 through 65535"
            )
        if not isinstance(self.protocol, str) or not _PROTOCOL_RE.fullmatch(self.protocol):
            raise ConfigurationError("network endpoint protocol must be a lowercase protocol name")
        if self.enforcement not in _ENFORCEMENT_VALUES:
            raise ConfigurationError("network endpoint enforcement must be 'enforce' or 'audit'")
        if self.access is not None and self.access not in _ACCESS_VALUES:
            raise ConfigurationError(
                "network endpoint access must be 'read_only', 'read_write', 'full' or None"
            )
        if self.protocol == "rest" and self.access is None:
            raise ConfigurationError(
                "network endpoint protocol 'rest' requires an access preset; "
                "raw L7 rules are not exposed"
            )


@dataclass(frozen=True)
class NetworkPolicyRule:
    """One named endpoint rule scoped to explicit absolute-path binaries."""

    name: str
    endpoints: Sequence[NetworkEndpoint]
    binaries: Sequence[str]

    def __post_init__(self) -> None:
        _validated_name(self.name, "network policy rule name")
        endpoints = tuple(self.endpoints)
        binaries = tuple(self.binaries)
        if not endpoints:
            raise ConfigurationError("network policy rule must contain at least one endpoint")
        if not all(isinstance(endpoint, NetworkEndpoint) for endpoint in endpoints):
            raise ConfigurationError("network policy endpoints must be NetworkEndpoint instances")
        if not binaries:
            raise ConfigurationError("network policy rule must contain at least one binary")
        for binary in binaries:
            if not isinstance(binary, str) or not binary.startswith("/"):
                raise ConfigurationError("network policy binary paths must be absolute POSIX paths")
            path = PurePosixPath(binary)
            if ".." in path.parts or str(path) != binary:
                raise ConfigurationError(
                    "network policy binary paths must be normalized absolute paths"
                )
        object.__setattr__(self, "endpoints", endpoints)
        object.__setattr__(self, "binaries", binaries)


@dataclass(frozen=True)
class SandboxSpec:
    """Narrow, validated sandbox creation settings; never accepts raw protobuf dictionaries."""

    providers: Sequence[str] = ()
    environment: Mapping[str, str] = field(default_factory=dict, repr=False)
    network_policies: Sequence[NetworkPolicyRule] = ()

    def __post_init__(self) -> None:
        providers = tuple(self.providers)
        policies = tuple(self.network_policies)
        environment = dict(self.environment)
        for provider in providers:
            _validated_name(provider, "provider name")
        if len(set(providers)) != len(providers):
            raise ConfigurationError("provider names must not be duplicated")
        if not all(isinstance(policy, NetworkPolicyRule) for policy in policies):
            raise ConfigurationError("network policies must be NetworkPolicyRule instances")
        if len({policy.name for policy in policies}) != len(policies):
            raise ConfigurationError("network policy rule names must not be duplicated")
        for name, value in environment.items():
            if not isinstance(name, str) or not _ENV_NAME_RE.fullmatch(name):
                raise ConfigurationError(f"invalid sandbox environment variable name: {name!r}")
            if not isinstance(value, str) or "\x00" in value:
                raise ConfigurationError(
                    f"sandbox environment variable {name!r} must be a NUL-free string"
                )
        object.__setattr__(self, "providers", providers)
        object.__setattr__(self, "environment", MappingProxyType(environment))
        object.__setattr__(self, "network_policies", policies)


def _build_sdk_spec(spec: SandboxSpec) -> Any:
    """Translate the validated public model to lazy-imported v0.1.3 protobufs."""
    try:
        from openshell._proto import openshell_pb2 as pb
        from openshell._proto import sandbox_pb2 as sb
    except ImportError as exc:
        raise ConfigurationError("openshell==0.1.3 is required to build a sandbox spec") from exc

    enforcement_values = {
        "enforce": sb.NETWORK_ENFORCEMENT_MODE_ENFORCE,
        "audit": sb.NETWORK_ENFORCEMENT_MODE_AUDIT,
    }
    access_values = {
        "read_only": sb.NETWORK_ACCESS_PRESET_READ_ONLY,
        "read_write": sb.NETWORK_ACCESS_PRESET_READ_WRITE,
        "full": sb.NETWORK_ACCESS_PRESET_FULL,
    }
    policy = sb.SandboxPolicy(version=1) if spec.network_policies else None
    if policy is not None:
        for configured_rule in spec.network_policies:
            rule = policy.network_policies[configured_rule.name]
            rule.name = configured_rule.name
            for configured_endpoint in configured_rule.endpoints:
                endpoint = rule.endpoints.add(
                    host=configured_endpoint.host,
                    port=configured_endpoint.port,
                    protocol=configured_endpoint.protocol,
                )
                endpoint.enforcement = enforcement_values[configured_endpoint.enforcement]
                if configured_endpoint.access is not None:
                    endpoint.access = access_values[configured_endpoint.access]
            for binary in configured_rule.binaries:
                rule.binaries.add(path=binary)
    sdk_spec = pb.SandboxSpec(
        providers=list(spec.providers),
        environment=dict(spec.environment),
    )
    if policy is not None:
        sdk_spec.policy.CopyFrom(policy)
    return sdk_spec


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
        spec: SandboxSpec | None = None,
        connect_address: str | None = None,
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
        if spec is not None and not isinstance(spec, SandboxSpec):
            raise ConfigurationError("spec must be a wb_openshell.SandboxSpec")
        self.spec = spec
        self.connect_address = connect_address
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
            f"template={self.template!r}, connect_address={self.connect_address!r}, "
            "token_provider=<redacted>)"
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

            tls = TlsConfig(ca_path=self.ca_path)
            if self.connect_address:
                from ._sdk_adapter import create_routed_sandbox_client

                try:
                    self._client = create_routed_sandbox_client(
                        authority=self._sdk_endpoint,
                        connect_address=self.connect_address,
                        tls=tls,
                        bearer_token=self.token_provider,
                        timeout=self.default_timeout,
                    )
                except Exception as exc:
                    raise SandboxLifecycleError(
                        "could not initialize routed OpenShell SDK client"
                    ) from exc
                return self._client
            factory = SandboxClient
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
        sdk_spec = _build_sdk_spec(self.spec) if self.spec is not None else None
        started = time.monotonic()
        with sandbox_lifecycle_span(step="create", sandbox=name, template=self.template) as span:
            exit_code = -1
            try:
                if self.template is None:
                    sandbox = client.create(workspace=self.workspace, name=name, spec=sdk_spec)
                else:
                    sandbox = client.create_from_template(
                        workspace=self.workspace,
                        workload_template=self.template,
                        name=name,
                        spec=sdk_spec,
                    )
                self._sandbox = sandbox
                ready = client.wait_ready(
                    sandbox.name,
                    workspace=self.workspace,
                    timeout_seconds=self.default_timeout,
                )
                self._sandbox = ready
                exit_code = 0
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
            finally:
                finish_sandbox_lifecycle_span(
                    span,
                    exit_code=exit_code,
                    duration_s=time.monotonic() - started,
                    truncated=False,
                )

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
        started = time.monotonic()
        with sandbox_lifecycle_span(
            step="delete", sandbox=sandbox.name, template=self.template
        ) as span:
            exit_code = -1
            try:
                self._get_client().delete(
                    sandbox.name,
                    workspace=self.workspace,
                    allow_missing=True,
                )
                exit_code = 0
            except Exception as exc:
                if _is_timeout(exc):
                    raise SandboxTimeoutError("sandbox deletion exceeded its deadline") from exc
                raise SandboxLifecycleError("sandbox deletion failed") from exc
            finally:
                finish_sandbox_lifecycle_span(
                    span,
                    exit_code=exit_code,
                    duration_s=time.monotonic() - started,
                    truncated=False,
                )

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
                result = self._execute(command, input_data, deadline)
        else:
            result = self._execute(command, input_data, deadline)
        if code is not None and result.exit_code == 127 and re.search(
            r"(?:python3[^\n]*not found|python3: command not found)", result.stderr, re.IGNORECASE
        ):
            raise PythonRuntimeUnavailableError(
                "sandbox image has no python3; select an allowlisted workload template with Python "
                "or use run(argv=[...]) for commands available in the default image"
            )
        return result

    def _execute(self, command: list[str], input_data: bytes, timeout: float) -> RunResult:
        sandbox_name = self._sandbox.name
        started = time.monotonic()
        with sandbox_lifecycle_span(
            step="exec", sandbox=sandbox_name, template=self.template
        ) as span:
            exit_code = -1
            truncated = False
            try:
                raw = self._get_client().exec(
                    sandbox_name,
                    command,
                    workspace=self.workspace,
                    stdin=input_data or None,
                    timeout_seconds=max(1, math.ceil(timeout)),
                    no_login_shell=True,
                )
                exit_code = int(raw.exit_code)
            except Exception as exc:
                if _is_timeout(exc):
                    raise SandboxTimeoutError("sandbox execution exceeded its deadline") from exc
                raise SandboxExecutionError("sandbox execution failed") from exc
            else:
                duration = time.monotonic() - started
                stdout, stderr, truncated = _truncate(
                    str(raw.stdout), str(raw.stderr), self.max_output_bytes
                )
                return RunResult(
                    exit_code=exit_code,
                    stdout=stdout,
                    stderr=stderr,
                    truncated=truncated,
                    duration_s=duration,
                    sandbox=sandbox_name,
                )
            finally:
                finish_sandbox_lifecycle_span(
                    span,
                    exit_code=exit_code,
                    duration_s=time.monotonic() - started,
                    truncated=truncated,
                )
