"""Tests for typed Gmail service exceptions."""

from core_services.gmail.exceptions import (
    GmailApiError,
    GmailAuthError,
    GmailNotFoundError,
    GmailPermissionError,
    GmailRateLimitError,
    GmailServiceError,
)


def test_exception_hierarchy() -> None:
    """Verify that all custom Gmail exceptions inherit from GmailServiceError."""
    assert issubclass(GmailAuthError, GmailServiceError)
    assert issubclass(GmailApiError, GmailServiceError)
    assert issubclass(GmailNotFoundError, GmailApiError)
    assert issubclass(GmailPermissionError, GmailApiError)
    assert issubclass(GmailRateLimitError, GmailApiError)


def test_gmail_api_error_status_code() -> None:
    """Verify that status_code is properly assigned and defaults to None."""
    err_default = GmailApiError("API failure")
    assert err_default.status_code is None
    assert str(err_default) == "API failure"

    err_with_code = GmailApiError("Server error", status_code=500)
    assert err_with_code.status_code == 500


def test_subclass_status_code_preservation() -> None:
    """Verify that specialized API errors retain their HTTP status codes."""
    not_found = GmailNotFoundError("Label missing", status_code=404)
    assert not_found.status_code == 404

    permission_denied = GmailPermissionError("Access forbidden", status_code=403)
    assert permission_denied.status_code == 403

    rate_limit = GmailRateLimitError("Quota exceeded", status_code=429)
    assert rate_limit.status_code == 429
