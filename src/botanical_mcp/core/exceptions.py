"""Exception hierarchy. Provider errors carry the provider name so failures stay visible."""

from __future__ import annotations


class BotanicalError(Exception):
    """Base class for all errors raised by this package."""


class ConfigurationError(BotanicalError):
    pass


class ValidationError(BotanicalError):
    """User input (image, coordinates, names) failed validation."""


class UnsafeURLError(ValidationError):
    """A user-supplied URL points to a forbidden destination (SSRF protection)."""


class ProviderError(BotanicalError):
    def __init__(self, provider: str, message: str, *, status_code: int | None = None) -> None:
        super().__init__(f"[{provider}] {message}")
        self.provider = provider
        self.message = message
        self.status_code = status_code


class ProviderNotConfigured(ProviderError):
    """The provider needs an API key that is not set."""


class ProviderAuthError(ProviderError):
    pass


class ProviderRateLimited(ProviderError):
    pass


class ProviderUnavailable(ProviderError):
    """Network failure, timeout, 5xx or blocked access."""


class ProviderNotFound(ProviderError):
    pass


class ProviderResponseError(ProviderError):
    """The provider answered with something we could not interpret."""


class HerbariumError(BotanicalError):
    pass
