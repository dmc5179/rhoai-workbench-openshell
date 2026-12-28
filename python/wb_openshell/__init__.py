"""RHOAI workbench client for policy-controlled OpenShell execution."""

from .auth import KubernetesSATokenProvider, StaticAccessTokenProvider
from .client import NetworkEndpoint, NetworkPolicyRule, RunResult, SandboxRunner, SandboxSpec
from .config import from_env
from .errors import (
    AuthenticationError,
    ConfigurationError,
    PythonRuntimeUnavailableError,
    RefreshTokenRejectedError,
    SandboxExecutionError,
    SandboxLifecycleError,
    SandboxTimeoutError,
    TemplateNotAllowedError,
    WbOpenShellError,
)
from .tools import run_python
from .tracing import notebook_trace

__version__ = "0.1.0"

__all__ = [
    "AuthenticationError",
    "ConfigurationError",
    "KubernetesSATokenProvider",
    "NetworkEndpoint",
    "NetworkPolicyRule",
    "PythonRuntimeUnavailableError",
    "RefreshTokenRejectedError",
    "RunResult",
    "SandboxExecutionError",
    "SandboxLifecycleError",
    "SandboxRunner",
    "SandboxSpec",
    "SandboxTimeoutError",
    "StaticAccessTokenProvider",
    "TemplateNotAllowedError",
    "WbOpenShellError",
    "__version__",
    "from_env",
    "notebook_trace",
    "run_python",
]
