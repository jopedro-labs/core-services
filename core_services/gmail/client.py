"""Reusable Gmail client for labels, message inspection, starring, and deletion."""

import base64
import binascii
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, TypeVar

from googleapiclient.discovery import Resource
from googleapiclient.errors import HttpError

from core_services.gmail.auth import build_gmail_service, load_or_refresh_credentials
from core_services.gmail.exceptions import (
    GmailApiError,
    GmailNotFoundError,
    GmailPermissionError,
    GmailRateLimitError,
)
from core_services.gmail.models import (
    AttachmentMetadata,
    BatchOperationResult,
    GmailLabel,
    GmailMessage,
)

T = TypeVar("T")

_SYSTEM_LABEL_IDS: frozenset[str] = frozenset(
    {
        "INBOX",
        "STARRED",
        "UNREAD",
        "IMPORTANT",
        "TRASH",
        "SPAM",
        "SENT",
        "DRAFT",
        "CHAT",
        "CATEGORY_PERSONAL",
        "CATEGORY_SOCIAL",
        "CATEGORY_PROMOTIONS",
        "CATEGORY_UPDATES",
        "CATEGORY_FORUMS",
    }
)


class GmailClient:
    """High-level, domain-agnostic Gmail API client."""

    def __init__(
        self,
        service: Resource,
        user_id: str = "me",
        max_retries: int = 3,
        base_backoff_seconds: float = 1.0,
        batch_size: int = 500,
    ) -> None:
        if batch_size <= 0 or batch_size > 1000:
            msg: str = "batch_size must be a positive integer between 1 and 1000."
            raise ValueError(msg)
        if max_retries < 0:
            msg = "max_retries must be a non-negative integer."
            raise ValueError(msg)
        if base_backoff_seconds < 0:
            msg = "base_backoff_seconds must be non-negative."
            raise ValueError(msg)

        self._service: Resource = service
        self._user_id: str = user_id
        self._max_retries: int = max_retries
        self._base_backoff_seconds: float = base_backoff_seconds
        self._batch_size: int = batch_size
        self._labels_by_name: dict[str, GmailLabel] = {}
        self._labels_by_id: dict[str, GmailLabel] = {}

    @classmethod
    def from_credentials_files(
        cls,
        client_secrets_path: Path,
        token_path: Path,
        scopes: Sequence[str] = ("https://mail.google.com/",),
        allow_interactive_login: bool = False,
        user_id: str = "me",
    ) -> GmailClient:
        """Instantiate a GmailClient from OAuth client secrets and token paths."""
        credentials = load_or_refresh_credentials(
            client_secrets_path=client_secrets_path,
            token_path=token_path,
            scopes=scopes,
            allow_interactive_login=allow_interactive_login,
        )
        service: Any = build_gmail_service(credentials)
        return cls(service=service, user_id=user_id)

    def _execute_with_retry(self, operation: Callable[[], T]) -> T:
        """Execute a Gmail API call with retry and exponential backoff on transient errors."""
        attempt: int = 0
        while True:
            try:
                return operation()
            except HttpError as exc:
                status_code: int | None = None
                if getattr(exc, "resp", None) is not None and getattr(exc.resp, "status", None):
                    try:
                        status_code = int(exc.resp.status)
                    except TypeError, ValueError:
                        status_code = None

                if status_code == 404:
                    msg: str = f"Gmail resource not found: {exc}"
                    raise GmailNotFoundError(msg, status_code=status_code) from exc

                is_rate_limit: bool = status_code in (403, 429) and (
                    "rateLimitExceeded" in str(exc)
                    or "userRateLimitExceeded" in str(exc)
                    or status_code == 429
                )
                is_transient: bool = is_rate_limit or (
                    status_code is not None and 500 <= status_code < 600
                )

                if is_transient and attempt < self._max_retries:
                    sleep_seconds: float = self._base_backoff_seconds * (2**attempt)
                    time.sleep(sleep_seconds)
                    attempt += 1
                    continue

                if is_rate_limit:
                    msg = f"Gmail API rate limit exceeded: {exc}"
                    raise GmailRateLimitError(msg, status_code=status_code) from exc

                if status_code == 403:
                    msg = f"Gmail API permission denied: {exc}"
                    raise GmailPermissionError(msg, status_code=status_code) from exc

                msg = f"Gmail API error ({status_code}): {exc}"
                raise GmailApiError(msg, status_code=status_code) from exc

    # --- Label management ---

    def list_labels(self, refresh: bool = False) -> list[GmailLabel]:
        """List all labels in the account and refresh internal name/ID caches."""
        if not refresh and self._labels_by_name:
            return sorted(self._labels_by_name.values(), key=lambda lbl: lbl.name)

        def _fetch_labels() -> object:
            return self._service.users().labels().list(userId=self._user_id).execute()

        raw_response: Any = self._execute_with_retry(_fetch_labels)
        response: dict[str, Any] = raw_response if isinstance(raw_response, dict) else {}
        raw_labels_any: Any = response.get("labels", [])
        raw_labels: list[Any] = raw_labels_any if isinstance(raw_labels_any, list) else []

        by_name: dict[str, GmailLabel] = {}
        by_id: dict[str, GmailLabel] = {}

        for item in raw_labels:
            label_id_val: Any = item.get("id")
            name_val: Any = item.get("name")
            label_type_val: Any = item.get("type")
            if isinstance(label_id_val, str) and isinstance(name_val, str):
                lbl = GmailLabel(
                    label_id=label_id_val,
                    name=name_val,
                    label_type=label_type_val if isinstance(label_type_val, str) else None,
                )
                by_name[name_val] = lbl
                by_id[label_id_val] = lbl

        self._labels_by_name = by_name
        self._labels_by_id = by_id
        return sorted(by_name.values(), key=lambda lbl: lbl.name)

    def get_label(self, name_or_id: str) -> GmailLabel | None:
        """Retrieve a label by display name or label ID, returning None if absent."""
        self.list_labels(refresh=False)
        if name_or_id in self._labels_by_name:
            return self._labels_by_name[name_or_id]
        if name_or_id in self._labels_by_id:
            return self._labels_by_id[name_or_id]

        self.list_labels(refresh=True)
        if name_or_id in self._labels_by_name:
            return self._labels_by_name[name_or_id]
        if name_or_id in self._labels_by_id:
            return self._labels_by_id[name_or_id]
        return None

    def ensure_label(self, name: str) -> GmailLabel:
        """Return an existing label by name or create it if it does not exist."""
        existing: GmailLabel | None = self.get_label(name)
        if existing is not None:
            return existing

        body: dict[str, Any] = {
            "name": name,
            "labelListVisibility": "labelShow",
            "messageListVisibility": "show",
        }

        def _create_label() -> object:
            return self._service.users().labels().create(userId=self._user_id, body=body).execute()

        try:
            created_raw: Any = self._execute_with_retry(_create_label)
        except GmailApiError as exc:
            if exc.status_code == 409:
                refreshed: GmailLabel | None = self.get_label(name)
                if refreshed is not None:
                    return refreshed
            raise

        created: dict[str, Any] = created_raw if isinstance(created_raw, dict) else {}
        raw_label_id: object = created.get("id")
        if not isinstance(raw_label_id, str) or not raw_label_id.strip():
            msg = f"Gmail API create-label response for '{name}' is missing a valid label ID."
            raise GmailApiError(msg)
        label_id: str = raw_label_id
        raw_label_name: object = created.get("name")
        label_name: str = raw_label_name if isinstance(raw_label_name, str) else name
        lbl = GmailLabel(label_id=label_id, name=label_name, label_type="user")
        self._labels_by_name[label_name] = lbl
        self._labels_by_id[label_id] = lbl
        return lbl

    def resolve_label_ids(
        self,
        label_names_or_ids: Sequence[str],
        create_missing: bool = False,
    ) -> list[str]:
        """Translate label names or system label IDs into Gmail API label IDs."""
        if not label_names_or_ids:
            return []

        self.list_labels(refresh=False)
        needs_refresh: bool = any(
            ident not in _SYSTEM_LABEL_IDS
            and ident not in self._labels_by_id
            and ident not in self._labels_by_name
            for ident in label_names_or_ids
        )
        if needs_refresh:
            self.list_labels(refresh=True)

        resolved_ids: list[str] = []

        for identifier in label_names_or_ids:
            if identifier in _SYSTEM_LABEL_IDS or identifier in self._labels_by_id:
                resolved_ids.append(identifier)
            elif identifier in self._labels_by_name:
                resolved_ids.append(self._labels_by_name[identifier].label_id)
            elif create_missing:
                created: GmailLabel = self.ensure_label(identifier)
                resolved_ids.append(created.label_id)
            else:
                msg: str = f"Unknown Gmail label: '{identifier}'"
                raise GmailNotFoundError(msg)

        return list(dict.fromkeys(resolved_ids))

    def modify_labels(
        self,
        message_ids: Sequence[str],
        add_labels: Sequence[str] = (),
        remove_labels: Sequence[str] = (),
        create_missing_labels: bool = False,
    ) -> BatchOperationResult:
        """Add and/or remove labels on one or more messages in batches."""
        ids: list[str] = list(dict.fromkeys(message_ids))
        if not ids:
            return BatchOperationResult(requested_count=0, succeeded_count=0)

        add_ids: list[str] = self.resolve_label_ids(
            add_labels,
            create_missing=create_missing_labels,
        )
        remove_ids: list[str] = [
            lid
            for lid in self.resolve_label_ids(remove_labels, create_missing=False)
            if lid not in add_ids
        ]

        if not add_ids and not remove_ids:
            return BatchOperationResult(requested_count=len(ids), succeeded_count=len(ids))

        succeeded: int = 0
        failed: list[str] = []

        for index in range(0, len(ids), self._batch_size):
            chunk: list[str] = ids[index : index + self._batch_size]
            body: dict[str, Any] = {
                "ids": chunk,
                "addLabelIds": add_ids,
                "removeLabelIds": remove_ids,
            }

            def _batch_modify(payload: dict[str, Any] = body) -> Any:
                return (
                    self._service.users()
                    .messages()
                    .batchModify(userId=self._user_id, body=payload)
                    .execute()
                )

            try:
                self._execute_with_retry(_batch_modify)
                succeeded += len(chunk)
            except GmailApiError:
                failed.extend(chunk)

        return BatchOperationResult(
            requested_count=len(ids),
            succeeded_count=succeeded,
            failed_message_ids=tuple(failed),
        )

    def add_labels(
        self,
        message_ids: Sequence[str],
        labels: Sequence[str],
        create_missing_labels: bool = False,
    ) -> BatchOperationResult:
        """Add labels to messages."""
        return self.modify_labels(
            message_ids=message_ids,
            add_labels=labels,
            remove_labels=(),
            create_missing_labels=create_missing_labels,
        )

    def remove_labels(
        self,
        message_ids: Sequence[str],
        labels: Sequence[str],
    ) -> BatchOperationResult:
        """Remove labels from messages."""
        return self.modify_labels(
            message_ids=message_ids,
            add_labels=(),
            remove_labels=labels,
            create_missing_labels=False,
        )

    # --- Starred helpers ---

    def is_starred(self, message_id: str) -> bool:
        """Return True if the specified message has the STARRED label."""
        message: GmailMessage = self.get_message(message_id, include_body=False)
        return message.is_starred

    def set_starred(self, message_ids: Sequence[str], starred: bool) -> BatchOperationResult:
        """Apply or remove the STARRED label on the given message IDs."""
        if starred:
            return self.add_labels(message_ids=message_ids, labels=("STARRED",))
        return self.remove_labels(message_ids=message_ids, labels=("STARRED",))

    # --- Message listing and reading ---

    def list_message_ids(
        self,
        query: str = "",
        label_ids: Sequence[str] = (),
        include_spam_trash: bool = False,
    ) -> list[str]:
        """List all message IDs matching a Gmail search query and optional label IDs."""
        collected_ids: list[str] = []
        page_token: str | None = None
        resolved_label_ids: list[str] = (
            self.resolve_label_ids(label_ids, create_missing=False) if label_ids else []
        )

        while True:
            params: dict[str, Any] = {
                "userId": self._user_id,
                "includeSpamTrash": include_spam_trash,
            }
            if query:
                params["q"] = query
            if resolved_label_ids:
                params["labelIds"] = resolved_label_ids
            if page_token is not None:
                params["pageToken"] = page_token

            def _list_call(req_params: dict[str, Any] = params) -> Any:
                return self._service.users().messages().list(**req_params).execute()

            raw_response: Any = self._execute_with_retry(_list_call)
            response: dict[str, Any] = raw_response if isinstance(raw_response, dict) else {}
            messages_any: Any = response.get("messages", [])
            messages: list[Any] = messages_any if isinstance(messages_any, list) else []
            for msg_item in messages:
                if isinstance(msg_item, dict):
                    msg_id: Any = msg_item.get("id")
                    if isinstance(msg_id, str):
                        collected_ids.append(msg_id)

            next_token: Any = response.get("nextPageToken")
            if isinstance(next_token, str) and next_token:
                page_token = next_token
            else:
                break

        return collected_ids

    def get_message(self, message_id: str, include_body: bool = True) -> GmailMessage:
        """Fetch a message with headers, labels, attachment metadata, and optional body."""
        msg_format: str = "full" if include_body else "metadata"
        params: dict[str, Any] = {
            "userId": self._user_id,
            "id": message_id,
            "format": msg_format,
        }
        if not include_body:
            params["metadataHeaders"] = ["From", "Subject"]

        def _get_call() -> object:
            return self._service.users().messages().get(**params).execute()

        raw_msg_any: Any = self._execute_with_retry(_get_call)
        raw_msg: dict[str, Any] = raw_msg_any if isinstance(raw_msg_any, dict) else {}
        return self._parse_message(raw_msg, include_body=include_body)

    # --- Deletion ---

    def move_to_trash(self, message_ids: Sequence[str]) -> BatchOperationResult:
        """Move messages to TRASH (reversible in Gmail)."""
        return self.modify_labels(
            message_ids=message_ids,
            add_labels=("TRASH",),
            remove_labels=("INBOX",),
        )

    def delete_permanently(self, message_ids: Sequence[str]) -> BatchOperationResult:
        """Permanently delete messages without sending them to TRASH."""
        ids: list[str] = list(dict.fromkeys(message_ids))
        if not ids:
            return BatchOperationResult(requested_count=0, succeeded_count=0)

        succeeded: int = 0
        failed: list[str] = []

        for index in range(0, len(ids), self._batch_size):
            chunk: list[str] = ids[index : index + self._batch_size]

            def _batch_delete(del_chunk: list[str] = chunk) -> Any:
                return (
                    self._service.users()
                    .messages()
                    .batchDelete(userId=self._user_id, body={"ids": del_chunk})
                    .execute()
                )

            try:
                self._execute_with_retry(_batch_delete)
                succeeded += len(chunk)
            except GmailApiError:
                failed.extend(chunk)

        return BatchOperationResult(
            requested_count=len(ids),
            succeeded_count=succeeded,
            failed_message_ids=tuple(failed),
        )

    # --- Internal payload parsing ---

    def _parse_message(self, raw_msg: dict[str, Any], include_body: bool) -> GmailMessage:
        """Convert a raw Gmail API message dictionary into a GmailMessage model."""
        message_id: str = str(raw_msg.get("id", ""))
        thread_id: str = str(raw_msg.get("threadId", ""))
        snippet: str = str(raw_msg.get("snippet", ""))

        raw_labels: object = raw_msg.get("labelIds", [])
        label_ids: tuple[str, ...] = (
            tuple(item for item in raw_labels if isinstance(item, str))
            if isinstance(raw_labels, list)
            else ()
        )

        internal_date_ms: int | None = None
        raw_internal_date: Any = raw_msg.get("internalDate")
        if raw_internal_date is not None:
            try:
                internal_date_ms = int(raw_internal_date)
            except TypeError, ValueError:
                internal_date_ms = None

        payload: dict[str, Any] = (
            raw_msg.get("payload", {}) if isinstance(raw_msg.get("payload"), dict) else {}
        )
        headers: dict[str, str] = _extract_headers(payload.get("headers", []))
        sender: str = headers.get("from", "")
        subject: str = headers.get("subject", "")

        text_parts: list[str] = []
        html_parts: list[str] = []
        attachments: list[AttachmentMetadata] = []

        if include_body and payload:
            _walk_payload_parts(
                part=payload,
                text_parts=text_parts,
                html_parts=html_parts,
                attachments=attachments,
            )

        return GmailMessage(
            message_id=message_id,
            thread_id=thread_id,
            sender=sender,
            subject=subject,
            label_ids=label_ids,
            internal_date_ms=internal_date_ms,
            snippet=snippet,
            body_text="\n".join(text_parts),
            body_html="\n".join(html_parts),
            attachments=tuple(attachments),
        )


def _extract_headers(raw_headers: object) -> dict[str, str]:
    """Extract lowercase header name -> value mapping from Gmail message headers."""
    result: dict[str, str] = {}
    if not isinstance(raw_headers, list):
        return result
    for entry in raw_headers:
        if isinstance(entry, dict):
            name: Any = entry.get("name")
            value: Any = entry.get("value")
            if isinstance(name, str) and isinstance(value, str):
                result[name.lower()] = value
    return result


def _decode_base64url(data: str) -> str:
    """Decode Gmail URL-safe base64 payload data as UTF-8 text."""
    try:
        padded: str = data + ("=" * ((4 - len(data) % 4) % 4))
        raw_bytes: bytes = base64.urlsafe_b64decode(padded.encode("utf-8"))
        return raw_bytes.decode("utf-8", errors="replace")
    except ValueError, binascii.Error, UnicodeDecodeError:
        return ""


def _walk_payload_parts(
    part: dict[str, Any],
    text_parts: list[str],
    html_parts: list[str],
    attachments: list[AttachmentMetadata],
) -> None:
    """Recursively collect body text/HTML and attachment metadata from MIME parts."""
    raw_mime: object = part.get("mimeType")
    mime_type: str = raw_mime.lower().split(";")[0].strip() if isinstance(raw_mime, str) else ""
    raw_filename: object = part.get("filename")
    filename: str = raw_filename.strip() if isinstance(raw_filename, str) else ""
    body: dict[str, Any] = part.get("body", {}) if isinstance(part.get("body"), dict) else {}

    raw_size: Any = body.get("size")
    size_bytes: int = 0
    if isinstance(raw_size, int):
        size_bytes = raw_size
    elif isinstance(raw_size, str):
        try:
            size_bytes = int(raw_size)
        except ValueError:
            size_bytes = 0

    attachment_id_raw: Any = body.get("attachmentId")
    attachment_id: str | None = (
        attachment_id_raw if isinstance(attachment_id_raw, str) and attachment_id_raw else None
    )

    if filename or attachment_id is not None:
        attachments.append(
            AttachmentMetadata(
                attachment_id=attachment_id,
                filename=filename or "unnamed_attachment",
                mime_type=mime_type or "application/octet-stream",
                size_bytes=size_bytes,
            )
        )
    else:
        raw_data: Any = body.get("data")
        if isinstance(raw_data, str) and raw_data:
            decoded: str = _decode_base64url(raw_data)
            if mime_type == "text/plain":
                text_parts.append(decoded)
            elif mime_type == "text/html":
                html_parts.append(decoded)

    parts: Any = part.get("parts")
    if isinstance(parts, list):
        for child in parts:
            if isinstance(child, dict):
                _walk_payload_parts(
                    part=child,
                    text_parts=text_parts,
                    html_parts=html_parts,
                    attachments=attachments,
                )
