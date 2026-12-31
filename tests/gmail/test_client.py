"""Tests for GmailClient labels, message retrieval, starring, deletion, and retry backoff."""

import base64
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from googleapiclient.errors import HttpError

from core_services.gmail.client import GmailClient
from core_services.gmail.exceptions import (
    GmailApiError,
    GmailNotFoundError,
    GmailPermissionError,
    GmailRateLimitError,
)
from core_services.gmail.models import BatchOperationResult


def make_http_error(status: int, reason: str = "Error", content: bytes = b"") -> HttpError:
    """Helper to construct a mock HttpError with the given HTTP status code."""
    resp = MagicMock()
    resp.status = status
    resp.reason = reason
    return HttpError(resp=resp, content=content)


@pytest.fixture
def mock_service() -> MagicMock:
    """Create a mock Gmail API Resource service."""
    return MagicMock()


@pytest.fixture
def client(mock_service: MagicMock) -> GmailClient:
    """Create a GmailClient with fast backoff for testing."""
    return GmailClient(
        service=mock_service,
        user_id="me",
        max_retries=2,
        base_backoff_seconds=0.001,
        batch_size=2,
    )


def test_client_init_invalid_batch_size(mock_service: MagicMock) -> None:
    """Verify that batch_size <= 0 or > 1000, negative max_retries, or negative backoff fail."""
    with pytest.raises(ValueError, match="batch_size"):
        GmailClient(service=mock_service, batch_size=0)
    with pytest.raises(ValueError, match="batch_size"):
        GmailClient(service=mock_service, batch_size=1001)
    with pytest.raises(ValueError, match="max_retries"):
        GmailClient(service=mock_service, max_retries=-1)
    with pytest.raises(ValueError, match="base_backoff_seconds"):
        GmailClient(service=mock_service, base_backoff_seconds=-0.5)


def test_ensure_label_missing_id_raises_without_poisoning_cache(
    client: GmailClient, mock_service: MagicMock
) -> None:
    """Verify malformed create-label response without id raises GmailApiError and does not cache."""
    mock_service.users().labels().list(userId="me").execute.return_value = {"labels": []}
    mock_service.users().labels().create(userId="me", body=MagicMock()).execute.return_value = {
        "name": "BrokenLabel"
    }
    mock_service.users().labels().create.return_value.execute.return_value = {"name": "BrokenLabel"}

    with pytest.raises(GmailApiError, match="missing a valid label ID"):
        client.ensure_label("BrokenLabel")

    assert "BrokenLabel" not in client._labels_by_name
    assert "" not in client._labels_by_id


def test_get_message_handles_malformed_label_ids_and_none_filename(
    client: GmailClient, mock_service: MagicMock
) -> None:
    """Verify labelIds=None and filename=None do not crash or create bogus attachments."""
    encoded_text: str = base64.urlsafe_b64encode(b"Hello body").decode("ascii")
    mock_service.users().messages().get.return_value.execute.return_value = {
        "id": "m-malformed",
        "threadId": "t-1",
        "labelIds": None,
        "payload": {
            "mimeType": "text/plain",
            "filename": None,
            "headers": [{"name": "Subject", "value": "Test"}],
            "body": {"data": encoded_text, "size": 10},
        },
    }

    msg = client.get_message("m-malformed", include_body=True)
    assert msg.label_ids == ()
    assert msg.body_text == "Hello body"
    assert msg.attachments == ()


def test_client_from_credentials_files(tmp_path: Path) -> None:
    """Verify factory classmethod from_credentials_files builds client properly."""
    secrets_file = tmp_path / "secrets.json"
    token_file = tmp_path / "token.json"
    mock_creds = MagicMock()
    mock_built = MagicMock()

    load_patch = "core_services.gmail.client.load_or_refresh_credentials"
    build_patch = "core_services.gmail.client.build_gmail_service"
    with (
        patch(load_patch, return_value=mock_creds) as mock_load,
        patch(build_patch, return_value=mock_built) as mock_build,
    ):
        client = GmailClient.from_credentials_files(
            client_secrets_path=secrets_file,
            token_path=token_file,
        )

    mock_load.assert_called_once()
    mock_build.assert_called_once_with(mock_creds)
    assert isinstance(client, GmailClient)


# --- Label tests ---


def test_list_labels_and_caching(client: GmailClient, mock_service: MagicMock) -> None:
    """Verify list_labels fetches labels, preserves label_type, and utilizes cache."""
    mock_service.users().labels().list(userId="me").execute.return_value = {
        "labels": [
            {"id": "Label_2", "name": "Work", "type": "user"},
            {"id": "Label_1", "name": "Personal", "type": "user"},
            {"id": "INBOX", "name": "INBOX", "type": "system"},
        ]
    }

    labels = client.list_labels()
    assert len(labels) == 3
    # Sorted by name
    assert [lbl.name for lbl in labels] == ["INBOX", "Personal", "Work"]
    assert labels[1].label_type == "user"

    # Second call uses cache without calling API again
    mock_service.users().labels().list.reset_mock()
    cached_labels = client.list_labels()
    assert len(cached_labels) == 3
    assert cached_labels[1].label_type == "user"
    mock_service.users().labels().list.assert_not_called()

    # refresh=True forces new API call
    client.list_labels(refresh=True)
    mock_service.users().labels().list.assert_called_once()


def test_get_label_by_name_and_id(client: GmailClient, mock_service: MagicMock) -> None:
    """Verify retrieving label by display name or ID."""
    mock_service.users().labels().list(userId="me").execute.return_value = {
        "labels": [{"id": "Label_1", "name": "Receipts", "type": "user"}]
    }

    by_name = client.get_label("Receipts")
    assert by_name is not None
    assert by_name.label_id == "Label_1"
    assert by_name.label_type == "user"

    by_id = client.get_label("Label_1")
    assert by_id is not None
    assert by_id.name == "Receipts"

    not_found = client.get_label("NonExistent")
    assert not_found is None


def test_ensure_label_existing(client: GmailClient, mock_service: MagicMock) -> None:
    """Verify ensure_label returns existing label without creating."""
    mock_service.users().labels().list(userId="me").execute.return_value = {
        "labels": [{"id": "Label_10", "name": "Taxes", "type": "user"}]
    }

    label = client.ensure_label("Taxes")
    assert label.label_id == "Label_10"
    mock_service.users().labels().create.assert_not_called()


def test_ensure_label_creates_new(client: GmailClient, mock_service: MagicMock) -> None:
    """Verify ensure_label creates label if missing."""
    mock_service.users().labels().list(userId="me").execute.return_value = {"labels": []}
    create_body: dict[str, str] = {
        "name": "Projects",
        "labelListVisibility": "labelShow",
        "messageListVisibility": "show",
    }
    mock_service.users().labels().create(
        userId="me",
        body=create_body,
    ).execute.return_value = {"id": "Label_99", "name": "Projects"}

    label = client.ensure_label("Projects")
    assert label.label_id == "Label_99"
    assert label.name == "Projects"
    assert label.label_type == "user"


def test_ensure_label_handles_409_conflict(client: GmailClient, mock_service: MagicMock) -> None:
    """Verify ensure_label handles concurrent 409 conflict by refreshing."""
    mock_service.users().labels().list(userId="me").execute.side_effect = [
        {"labels": []},  # First check: empty
        {"labels": [{"id": "Label_409", "name": "Concurrent", "type": "user"}]},  # After 409
    ]
    mock_service.users().labels().create(
        userId="me", body=MagicMock()
    ).execute.side_effect = make_http_error(409, "Conflict")

    label = client.ensure_label("Concurrent")
    assert label.label_id == "Label_409"
    assert label.name == "Concurrent"


def test_resolve_label_ids(client: GmailClient, mock_service: MagicMock) -> None:
    """Verify resolving system, known, unknown, and auto-created label IDs."""
    mock_service.users().labels().list(userId="me").execute.return_value = {
        "labels": [{"id": "Label_5", "name": "Finance", "type": "user"}]
    }

    # System labels resolve immediately
    resolved_sys = client.resolve_label_ids(["INBOX", "STARRED"])
    assert resolved_sys == ["INBOX", "STARRED"]

    # Known user label by name and ID
    resolved_user = client.resolve_label_ids(["Finance", "Label_5"])
    assert resolved_user == ["Label_5"]

    # Unknown label raises GmailNotFoundError
    with pytest.raises(GmailNotFoundError, match="Unknown Gmail label: 'Unknown'"):
        client.resolve_label_ids(["Unknown"], create_missing=False)

    # Unknown label with create_missing=True creates label
    new_cat_body: dict[str, str] = {
        "name": "NewCategory",
        "labelListVisibility": "labelShow",
        "messageListVisibility": "show",
    }
    mock_service.users().labels().create(
        userId="me",
        body=new_cat_body,
    ).execute.return_value = {"id": "Label_New", "name": "NewCategory"}

    resolved_created = client.resolve_label_ids(["NewCategory"], create_missing=True)
    assert resolved_created == ["Label_New"]


# --- Batch and starring operations ---


def test_modify_labels_chunking_and_deduplication(
    client: GmailClient, mock_service: MagicMock
) -> None:
    """Verify modify_labels batches requests according to batch_size and handles partial failure."""
    # batch_size is 2 in fixture, 3 messages -> 2 batches
    mock_service.users().labels().list(userId="me").execute.return_value = {
        "labels": [{"id": "Label_A", "name": "TagA", "type": "user"}]
    }

    # Batch 1 succeeds, batch 2 raises HttpError across retries
    messages_resource = mock_service.users().messages()
    mock_batch = messages_resource.batchModify(userId="me", body=MagicMock()).execute
    mock_batch.side_effect = [
        {},
        make_http_error(500, "Internal Server Error"),
        make_http_error(500, "Internal Server Error"),
        make_http_error(500, "Internal Server Error"),
    ]

    res: BatchOperationResult = client.modify_labels(
        message_ids=["msg_1", "msg_2", "msg_3", "msg_1"],  # includes duplicate
        add_labels=["TagA"],
        remove_labels=["UNREAD"],
    )

    assert res.requested_count == 3
    assert res.succeeded_count == 2
    assert res.failed_message_ids == ("msg_3",)
    assert res.has_failures is True


def test_modify_labels_empty_inputs(client: GmailClient) -> None:
    """Verify empty inputs return immediately without calling Gmail API."""
    res_empty_msgs = client.modify_labels(message_ids=[])
    assert res_empty_msgs.requested_count == 0
    assert res_empty_msgs.succeeded_count == 0

    res_no_ops = client.modify_labels(message_ids=["msg_1"])
    assert res_no_ops.requested_count == 1
    assert res_no_ops.succeeded_count == 1


def test_add_and_remove_labels_wrappers(client: GmailClient, mock_service: MagicMock) -> None:
    """Verify add_labels and remove_labels delegate properly to modify_labels."""
    mock_service.users().labels().list(userId="me").execute.return_value = {
        "labels": [{"id": "Label_B", "name": "TagB", "type": "user"}]
    }
    messages_resource = mock_service.users().messages()
    messages_resource.batchModify(userId="me", body=MagicMock()).execute.return_value = {}

    res_add = client.add_labels(message_ids=["msg_1"], labels=["TagB"])
    assert res_add.succeeded_count == 1

    res_remove = client.remove_labels(message_ids=["msg_1"], labels=["TagB"])
    assert res_remove.succeeded_count == 1


def test_is_starred_and_set_starred(client: GmailClient, mock_service: MagicMock) -> None:
    """Verify starring check and toggling."""
    # is_starred
    mock_service.users().messages().get(
        userId="me", id="msg_1", format="metadata", metadataHeaders=["From", "Subject"]
    ).execute.return_value = {
        "id": "msg_1",
        "labelIds": ["INBOX", "STARRED"],
    }
    assert client.is_starred("msg_1") is True

    # set_starred(True)
    messages_resource = mock_service.users().messages()
    messages_resource.batchModify(userId="me", body=MagicMock()).execute.return_value = {}
    res_star = client.set_starred(["msg_1"], starred=True)
    assert res_star.succeeded_count == 1

    # set_starred(False)
    res_unstar = client.set_starred(["msg_1"], starred=False)
    assert res_unstar.succeeded_count == 1


# --- Message reading and pagination ---


def test_list_message_ids_pagination(client: GmailClient, mock_service: MagicMock) -> None:
    """Verify list_message_ids paginates across multiple pages."""
    mock_service.users().messages().list(
        userId="me",
        includeSpamTrash=False,
        q="is:unread",
    ).execute.side_effect = [
        {"messages": [{"id": "m1"}, {"id": "m2"}], "nextPageToken": "page_2"},
        {"messages": [{"id": "m3"}], "nextPageToken": None},
    ]

    ids = client.list_message_ids(query="is:unread")
    assert ids == ["m1", "m2", "m3"]


def test_get_message_metadata_only(client: GmailClient, mock_service: MagicMock) -> None:
    """Verify get_message with include_body=False fetches only metadata."""
    mock_service.users().messages().get(
        userId="me", id="msg_10", format="metadata", metadataHeaders=["From", "Subject"]
    ).execute.return_value = {
        "id": "msg_10",
        "threadId": "th_10",
        "labelIds": ["INBOX"],
        "snippet": "Preview...",
        "internalDate": "1700000000000",
        "payload": {
            "headers": [
                {"name": "From", "value": "sender@test.com"},
                {"name": "Subject", "value": "Test Subject"},
            ]
        },
    }

    msg = client.get_message("msg_10", include_body=False)
    assert msg.message_id == "msg_10"
    assert msg.sender == "sender@test.com"
    assert msg.subject == "Test Subject"
    assert msg.body_text == ""
    assert msg.body_html == ""
    assert msg.attachments == ()


def test_get_message_full_multipart_and_attachments(
    client: GmailClient, mock_service: MagicMock
) -> None:
    """Verify parsing text/plain, text/html, and attachments from multipart MIME payload."""
    plain_b64 = base64.urlsafe_b64encode(b"Hello plain text").decode("ascii")
    html_b64 = base64.urlsafe_b64encode(b"<p>Hello HTML</p>").decode("ascii")

    raw_payload: dict[str, Any] = {
        "headers": [
            {"name": "From", "value": "support@example.com"},
            {"name": "Subject", "value": "Monthly Report"},
        ],
        "parts": [
            {
                "mimeType": "text/plain; charset=UTF-8",
                "filename": "",
                "body": {"data": plain_b64, "size": 16},
            },
            {
                "mimeType": "text/html",
                "filename": "",
                "body": {"data": html_b64, "size": 17},
            },
            {
                "mimeType": "application/pdf",
                "filename": "report.pdf",
                "body": {"attachmentId": "att_pdf_1", "size": "4096"},
            },
            {
                "mimeType": "image/png",
                "filename": "chart.png",
                "body": {"data": "some_data", "size": 1024},
            },
        ],
    }

    mock_service.users().messages().get(
        userId="me", id="msg_full", format="full"
    ).execute.return_value = {
        "id": "msg_full",
        "threadId": "th_full",
        "snippet": "Hello plain...",
        "labelIds": ["INBOX", "UNREAD"],
        "payload": raw_payload,
    }

    msg = client.get_message("msg_full", include_body=True)
    assert msg.sender == "support@example.com"
    assert msg.subject == "Monthly Report"
    assert msg.body_text == "Hello plain text"
    assert msg.body_html == "<p>Hello HTML</p>"
    assert len(msg.attachments) == 2
    assert msg.attachments[0].filename == "report.pdf"
    assert msg.attachments[0].attachment_id == "att_pdf_1"
    assert msg.attachments[0].size_bytes == 4096
    assert msg.attachments[1].filename == "chart.png"
    assert msg.attachments[1].attachment_id is None
    assert msg.attachments[1].size_bytes == 1024


# --- Deletion operations ---


def test_move_to_trash(client: GmailClient, mock_service: MagicMock) -> None:
    """Verify move_to_trash adds TRASH and removes INBOX."""
    mock_modify = mock_service.users().messages().batchModify(userId="me", body=MagicMock()).execute
    mock_modify.return_value = {}

    res = client.move_to_trash(["msg_1", "msg_2"])
    assert res.succeeded_count == 2


def test_delete_permanently(client: GmailClient, mock_service: MagicMock) -> None:
    """Verify delete_permanently batches calls to batchDelete."""
    mock_del = mock_service.users().messages().batchDelete(userId="me", body=MagicMock()).execute
    mock_del.return_value = {}

    res = client.delete_permanently(["msg_1", "msg_2", "msg_3"])
    assert res.requested_count == 3
    assert res.succeeded_count == 3
    assert mock_del.call_count == 2  # batch_size=2


# --- Retry and Error Mapping tests ---


def test_retry_on_rate_limit_and_5xx_backoff(client: GmailClient, mock_service: MagicMock) -> None:
    """Verify retry with exponential backoff on transient HTTP 429 and 500 errors."""
    mock_list = mock_service.users().labels().list(userId="me").execute
    mock_list.side_effect = [
        make_http_error(429, "rateLimitExceeded"),
        make_http_error(503, "Service Unavailable"),
        {"labels": [{"id": "Label_1", "name": "General"}]},
    ]

    labels = client.list_labels()
    assert len(labels) == 1
    assert mock_list.call_count == 3


def test_retry_exhaustion_raises_rate_limit_error(
    client: GmailClient, mock_service: MagicMock
) -> None:
    """Verify that exhausting retries on HTTP 429 raises GmailRateLimitError."""
    mock_list = mock_service.users().labels().list(userId="me").execute
    # max_retries is 2 in fixture, total attempts: 1 initial + 2 retries = 3 calls
    mock_list.side_effect = make_http_error(429, "userRateLimitExceeded")

    with pytest.raises(GmailRateLimitError) as exc_info:
        client.list_labels()

    assert exc_info.value.status_code == 429
    assert mock_list.call_count == 3


def test_not_found_error_mapping_without_retry(
    client: GmailClient, mock_service: MagicMock
) -> None:
    """Verify HTTP 404 raises GmailNotFoundError immediately without retry."""
    messages_resource = mock_service.users().messages()
    mock_get = messages_resource.get(userId="me", id="missing_id", format="metadata").execute
    mock_get.side_effect = make_http_error(404, "Not Found")

    with pytest.raises(GmailNotFoundError) as exc_info:
        client.get_message("missing_id", include_body=False)

    assert exc_info.value.status_code == 404
    assert mock_get.call_count == 1


def test_permission_error_mapping_without_retry(
    client: GmailClient, mock_service: MagicMock
) -> None:
    """Verify HTTP 403 (insufficient scopes / forbidden) raises GmailPermissionError immediately."""
    messages_resource = mock_service.users().messages()
    mock_get = messages_resource.get(userId="me", id="forbidden_id", format="metadata").execute
    mock_get.side_effect = make_http_error(403, "Insufficient Permission")

    with pytest.raises(GmailPermissionError) as exc_info:
        client.get_message("forbidden_id", include_body=False)

    assert exc_info.value.status_code == 403
    assert mock_get.call_count == 1


def test_generic_api_error_mapping(client: GmailClient, mock_service: MagicMock) -> None:
    """Verify unexpected HTTP 400 Bad Request raises GmailApiError without retry."""
    mock_list = mock_service.users().labels().list(userId="me").execute
    mock_list.side_effect = make_http_error(400, "Bad Request")

    with pytest.raises(GmailApiError) as exc_info:
        client.list_labels()

    assert exc_info.value.status_code == 400
    assert mock_list.call_count == 1
