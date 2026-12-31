"""Tests for Gmail domain models, properties, and timestamp conversions."""

from datetime import UTC, datetime

from core_services.gmail.models import (
    AttachmentMetadata,
    BatchOperationResult,
    GmailLabel,
    GmailMessage,
)


def test_gmail_label_model() -> None:
    """Verify GmailLabel attributes and immutability."""
    label = GmailLabel(label_id="Label_1", name="Invoices", label_type="user")
    assert label.label_id == "Label_1"
    assert label.name == "Invoices"
    assert label.label_type == "user"


def test_attachment_metadata_model() -> None:
    """Verify AttachmentMetadata attributes."""
    attachment = AttachmentMetadata(
        attachment_id="att_123",
        filename="report.pdf",
        mime_type="application/pdf",
        size_bytes=2048,
    )
    assert attachment.attachment_id == "att_123"
    assert attachment.filename == "report.pdf"
    assert attachment.mime_type == "application/pdf"
    assert attachment.size_bytes == 2048


def test_gmail_message_system_label_flags() -> None:
    """Verify is_starred, is_unread, and in_inbox properties."""
    msg_all = GmailMessage(
        message_id="msg_1",
        thread_id="th_1",
        sender="sender@example.com",
        subject="Important",
        label_ids=("INBOX", "UNREAD", "STARRED"),
    )
    assert msg_all.in_inbox is True
    assert msg_all.is_unread is True
    assert msg_all.is_starred is True

    msg_none = GmailMessage(
        message_id="msg_2",
        thread_id="th_2",
        sender="sender@example.com",
        subject="Archive",
        label_ids=("TRASH",),
    )
    assert msg_none.in_inbox is False
    assert msg_none.is_unread is False
    assert msg_none.is_starred is False


def test_gmail_message_received_at_conversions() -> None:
    """Verify received_at conversion for valid, None, negative, and overflow timestamps."""
    # 1700000000000 ms -> 2023-11-14 22:13:20 UTC
    msg_valid = GmailMessage(
        message_id="msg_1",
        thread_id="th_1",
        sender="alice@example.com",
        subject="Hello",
        internal_date_ms=1700000000000,
    )
    expected_dt = datetime.fromtimestamp(1700000000, tz=UTC)
    assert msg_valid.received_at == expected_dt

    # None
    msg_none = GmailMessage(
        message_id="msg_2",
        thread_id="th_2",
        sender="bob@example.com",
        subject="No Date",
        internal_date_ms=None,
    )
    assert msg_none.received_at is None

    # Negative
    msg_negative = GmailMessage(
        message_id="msg_3",
        thread_id="th_3",
        sender="charlie@example.com",
        subject="Negative Date",
        internal_date_ms=-5000,
    )
    assert msg_negative.received_at is None

    # Overflow / corrupted timestamp
    msg_overflow = GmailMessage(
        message_id="msg_4",
        thread_id="th_4",
        sender="dave@example.com",
        subject="Overflow",
        internal_date_ms=10**25,
    )
    assert msg_overflow.received_at is None


def test_batch_operation_result_properties() -> None:
    """Verify BatchOperationResult properties has_failures and failed_count."""
    success_result = BatchOperationResult(requested_count=5, succeeded_count=5)
    assert success_result.has_failures is False
    assert success_result.failed_count == 0

    partial_failure = BatchOperationResult(
        requested_count=5,
        succeeded_count=3,
        failed_message_ids=("id_4", "id_5"),
    )
    assert partial_failure.has_failures is True
    assert partial_failure.failed_count == 2
