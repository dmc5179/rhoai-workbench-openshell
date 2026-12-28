"""Typed, deliberately non-secret-bearing errors."""


class WbOpenShellError(RuntimeError):
    """Base error for all workbench client failures."""


class ConfigurationError(WbOpenShellError):
    """Configuration is missing or unsafe."""


class AuthenticationError(WbOpenShellError):
    """An access token could not be obtained safely."""


class RefreshTokenRejectedError(AuthenticationError):
    """A static credential appears to be a refresh token."""


class TemplateNotAllowedError(ConfigurationError):
    """The requested gateway-administered template is not allowlisted."""


class SandboxLifecycleError(WbOpenShellError):
    """Sandbox creation, readiness, or deletion failed."""


class SandboxExecutionError(WbOpenShellError):
    """A sandbox command failed before returning an exit result."""


class PythonRuntimeUnavailableError(SandboxExecutionError):
    """A code run selected a sandbox image without a Python runtime."""


class SandboxTimeoutError(SandboxExecutionError):
    """A bounded sandbox operation exceeded its deadline."""
