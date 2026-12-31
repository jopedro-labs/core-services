"""OAuth 2.0 authentication and token persistence helpers for Gmail."""

import contextlib
import os
from collections.abc import Sequence
from pathlib import Path
from stat import S_IMODE
from typing import Any

from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import Resource, build

from core_services.gmail.exceptions import GmailAuthError

DEFAULT_GMAIL_SCOPES: tuple[str, ...] = ("https://mail.google.com/",)
_TOKEN_FILE_MODE: int = 0o600
_CREDENTIALS_DIR_MODE: int = 0o700


def _ensure_parent_dir(parent_dir: Path) -> None:
    """Create missing parent directories with restrictive permissions (0700)."""
    missing_dirs: list[Path] = []
    current: Path = parent_dir
    while not current.exists():
        missing_dirs.append(current)
        if current.parent == current:
            break
        current = current.parent

    for directory in reversed(missing_dirs):
        directory.mkdir(mode=_CREDENTIALS_DIR_MODE, exist_ok=True)
        with contextlib.suppress(OSError):
            directory.chmod(_CREDENTIALS_DIR_MODE)


def _harden_token_permissions(token_path: Path) -> None:
    """Ensure an existing token file is not group- or world-accessible (0600)."""
    try:
        current_mode: int = S_IMODE(token_path.stat().st_mode)
    except OSError:
        return
    if (current_mode & 0o077) != 0:
        with contextlib.suppress(OSError):
            token_path.chmod(_TOKEN_FILE_MODE)


def load_or_refresh_credentials(
    client_secrets_path: Path,
    token_path: Path,
    scopes: Sequence[str] = DEFAULT_GMAIL_SCOPES,
    allow_interactive_login: bool = False,
) -> Credentials:
    """Load OAuth 2.0 credentials from disk, refreshing or authenticating if needed."""
    resolved_secrets: Path = client_secrets_path.expanduser()
    resolved_token: Path = token_path.expanduser()
    scope_list: list[str] = list(scopes)
    credentials: Credentials | None = None

    try:
        if resolved_token.is_file():
            credentials = Credentials.from_authorized_user_file(str(resolved_token), scope_list)

        if (
            credentials is not None
            and hasattr(credentials, "has_scopes")
            and not credentials.has_scopes(scope_list)
        ):
            credentials = None

        if credentials is not None and credentials.expired and credentials.refresh_token:
            credentials.refresh(Request())
            _write_token_file(resolved_token, credentials.to_json())
        elif credentials is None or not credentials.valid:
            if not allow_interactive_login:
                msg: str = (
                    f"Valid OAuth token missing or expired at '{resolved_token}' "
                    "and interactive login is disabled."
                )
                raise GmailAuthError(msg)
            if not resolved_secrets.is_file():
                msg = f"OAuth client secrets file not found at '{resolved_secrets}'."
                raise GmailAuthError(msg)
            flow: InstalledAppFlow = InstalledAppFlow.from_client_secrets_file(
                str(resolved_secrets),
                scope_list,
            )
            credentials = flow.run_local_server(port=0)
            _write_token_file(resolved_token, credentials.to_json())
    except GmailAuthError:
        raise
    except (OSError, ValueError, GoogleAuthError) as exc:
        msg = f"Failed to authenticate Gmail OAuth credentials: {exc}"
        raise GmailAuthError(msg) from exc

    if credentials is None or not credentials.valid:
        msg = "Unable to obtain valid Gmail OAuth credentials."
        raise GmailAuthError(msg)

    if resolved_token.is_file():
        _harden_token_permissions(resolved_token)

    return credentials


def build_gmail_service(credentials: Credentials) -> Resource:
    """Build an authenticated Gmail API v1 service resource."""
    service: Resource = build("gmail", "v1", credentials=credentials, cache_discovery=False)
    return service


def _write_token_file(token_path: Path, json_payload: str) -> None:
    """Persist serialized OAuth token JSON with restrictive permissions (0600)."""
    _ensure_parent_dir(token_path.parent)
    flags: int = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd: int = os.open(str(token_path), flags, _TOKEN_FILE_MODE)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        if hasattr(os, "fchmod"):
            with contextlib.suppress(OSError):
                os.fchmod(f.fileno(), _TOKEN_FILE_MODE)
        f.write(json_payload)
    with contextlib.suppress(OSError):
        token_path.chmod(_TOKEN_FILE_MODE)


def extract_account_email(service: Resource) -> str:
    """Fetch the authenticated user's email address from the Gmail profile."""
    try:
        profile_raw: object = service.users().getProfile(userId="me").execute()
    except Exception as exc:
        msg: str = f"Failed to fetch Gmail user profile: {exc}"
        raise GmailAuthError(msg) from exc

    profile: dict[str, Any] = profile_raw if isinstance(profile_raw, dict) else {}
    email_address: object = profile.get("emailAddress")
    if not isinstance(email_address, str) or not email_address:
        msg = "Gmail profile did not return a valid emailAddress."
        raise GmailAuthError(msg)
    return email_address
