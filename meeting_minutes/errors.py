"""Domain exceptions shared by the CLI, GUI and tests."""

from __future__ import annotations


class MinutesError(Exception):
    """Base class for expected, user-facing errors."""


class InputError(MinutesError):
    """The transcript or a user-supplied argument is invalid."""


class ClipboardError(MinutesError):
    """The clipboard could not be read."""


class ConfigError(MinutesError):
    """Provider/model/key configuration is missing or invalid."""


class ProviderError(MinutesError):
    """The model endpoint failed."""


class TransientProviderError(ProviderError):
    """A failure that is explicitly allowed to be retried."""


class PermanentProviderError(ProviderError):
    """A failure that must not be retried."""


class ExtractionError(MinutesError):
    """The model response is not valid JSON matching the evidence schema."""


class AIFailure(MinutesError):
    """All model work failed; the caller should emit a fallback document."""

    def __init__(self, reason: str, metadata=None):
        super().__init__(reason)
        self.reason = reason
        self.metadata = metadata
