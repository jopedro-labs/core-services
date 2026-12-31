"""Domain models for Gmail labels, messages, attachments, and batch actions."""

from dataclasses import dataclass, field
from datetime import UTC, datetime


@dataclass(frozen=True)
class GmailLabel:
    """Represents a Gmail label with both ID and display name."""

    label_id: str
    name: str
    label_type: str | None = None


@dataclass(frozen=True)
class AttachmentMetadata:
    """Metadata for a message attachment without downloading raw payload bytes."""

    attachment_id: str | None
    filename: str
    mime_type: str
    size_bytes: int


@dataclass(frozen=True)
class GmailMessage:
    """Represents a Gmail message with metadata, body text/HTML, and attachments."""

    message_id: str
    thread_id: str
    sender: str
    subject: str
    label_ids: tuple[str, ...] = ()
    internal_date_ms: int | None = None
    snippet: str = ""
    body_text: str = ""
    body_html: str = ""
    attachments: tuple[AttachmentMetadata, ...] = ()

    @property
    def is_starred(self) -> bool:
        """Return True when the message carries the STARRED system label."""
        return "STARRED" in self.label_ids

    @property
    def is_unread(self) -> bool:
        """Return True when the message carries the UNREAD system label."""
        return "UNREAD" in self.label_ids

    @property
    def in_inbox(self) -> bool:
        """Return True when the message carries the INBOX system label."""
        return "INBOX" in self.label_ids

    @property
    def received_at(self) -> datetime | None:
        """Return UTC timestamp derived from Gmail internalDate in milliseconds."""
        if self.internal_date_ms is None or self.internal_date_ms < 0:
            return None
        try:
            return datetime.fromtimestamp(self.internal_date_ms / 1000.0, tz=UTC)
        except OSError, ValueError, OverflowError:
            return None


@dataclass(frozen=True)
class BatchOperationResult:
    """Summary result of a batch label or deletion operation."""

    requested_count: int
    succeeded_count: int
    failed_message_ids: tuple[str, ...] = field(default_factory=tuple)

    @property
    def has_failures(self) -> bool:
        """Return True if any requested message failed processing."""
        return len(self.failed_message_ids) > 0 or self.succeeded_count < self.requested_count

    @property
    def failed_count(self) -> int:
        """Return the count of failed message IDs."""
        return len(self.failed_message_ids)
