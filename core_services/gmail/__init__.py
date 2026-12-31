"""Public interface for the Gmail service module in core-services."""

from core_services.gmail.auth import (
    DEFAULT_GMAIL_SCOPES,
    build_gmail_service,
    extract_account_email,
    load_or_refresh_credentials,
)
from core_services.gmail.client import GmailClient
from core_services.gmail.exceptions import (
    GmailApiError,
    GmailAuthError,
    GmailNotFoundError,
    GmailPermissionError,
    GmailRateLimitError,
    GmailServiceError,
)
from core_services.gmail.models import (
    AttachmentMetadata,
    BatchOperationResult,
    GmailLabel,
    GmailMessage,
)

__all__: list[str] = [
    "DEFAULT_GMAIL_SCOPES",
    "AttachmentMetadata",
    "BatchOperationResult",
    "GmailApiError",
    "GmailAuthError",
    "GmailClient",
    "GmailLabel",
    "GmailMessage",
    "GmailNotFoundError",
    "GmailPermissionError",
    "GmailRateLimitError",
    "GmailServiceError",
    "build_gmail_service",
    "extract_account_email",
    "load_or_refresh_credentials",
]
