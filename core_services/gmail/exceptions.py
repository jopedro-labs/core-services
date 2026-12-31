"""Typed exceptions for the reusable Gmail service in core-services."""


class GmailServiceError(Exception):
    """Base exception for Gmail service errors."""


class GmailAuthError(GmailServiceError):
    """Raised when OAuth 2.0 credentials or tokens cannot be loaded or refreshed."""


class GmailApiError(GmailServiceError):
    """Raised when the Gmail API returns an unrecoverable error."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code: int | None = status_code


class GmailNotFoundError(GmailApiError):
    """Raised when a requested Gmail message or label does not exist."""


class GmailPermissionError(GmailApiError):
    """Raised when Gmail API requests lack required permissions or scopes (HTTP 403)."""


class GmailRateLimitError(GmailApiError):
    """Raised when Gmail API rate limits or quotas are exceeded."""
