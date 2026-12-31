"""Tests for Gmail OAuth 2.0 authentication, scopes, token caching, and profile extraction."""

from pathlib import Path
from stat import S_IMODE
from unittest.mock import MagicMock, patch

import pytest

from core_services.gmail.auth import (
    _write_token_file,
    build_gmail_service,
    extract_account_email,
    load_or_refresh_credentials,
)
from core_services.gmail.exceptions import GmailAuthError


def test_load_credentials_from_valid_token_file(tmp_path: Path) -> None:
    """Verify loading valid credentials directly from an existing token file."""
    token_file = tmp_path / "token.json"
    token_file.write_text('{"token": "valid"}', encoding="utf-8")
    secrets_file = tmp_path / "secrets.json"

    mock_creds = MagicMock()
    mock_creds.valid = True
    mock_creds.expired = False
    mock_creds.has_scopes.return_value = True

    patch_target = "core_services.gmail.auth.Credentials.from_authorized_user_file"
    with patch(patch_target, return_value=mock_creds):
        creds = load_or_refresh_credentials(
            client_secrets_path=secrets_file,
            token_path=token_file,
            allow_interactive_login=False,
        )

    assert creds is mock_creds


def test_load_credentials_refreshes_expired_token(tmp_path: Path) -> None:
    """Verify refreshing expired credentials and persisting the updated token."""
    token_file = tmp_path / "token.json"
    token_file.write_text('{"token": "expired"}', encoding="utf-8")
    secrets_file = tmp_path / "secrets.json"

    mock_creds = MagicMock()
    mock_creds.valid = True
    mock_creds.expired = True
    mock_creds.refresh_token = "valid_refresh_token"  # noqa: S105
    mock_creds.has_scopes.return_value = True
    mock_creds.to_json.return_value = '{"token": "refreshed"}'

    patch_target = "core_services.gmail.auth.Credentials.from_authorized_user_file"
    with patch(patch_target, return_value=mock_creds):
        creds = load_or_refresh_credentials(
            client_secrets_path=secrets_file,
            token_path=token_file,
            allow_interactive_login=False,
        )

    mock_creds.refresh.assert_called_once()
    assert creds is mock_creds
    assert token_file.read_text(encoding="utf-8") == '{"token": "refreshed"}'


def test_load_credentials_scope_mismatch_raises_when_non_interactive(tmp_path: Path) -> None:
    """Verify credentials lacking scopes trigger GmailAuthError when non-interactive."""
    token_file = tmp_path / "token.json"
    token_file.write_text('{"token": "read_only"}', encoding="utf-8")
    secrets_file = tmp_path / "secrets.json"

    mock_creds = MagicMock()
    mock_creds.valid = True
    mock_creds.expired = False
    mock_creds.has_scopes.return_value = False

    patch_target = "core_services.gmail.auth.Credentials.from_authorized_user_file"
    with (
        patch(patch_target, return_value=mock_creds),
        pytest.raises(GmailAuthError, match="Valid OAuth token missing or expired"),
    ):
        load_or_refresh_credentials(
            client_secrets_path=secrets_file,
            token_path=token_file,
            scopes=("https://mail.google.com/",),
            allow_interactive_login=False,
        )


def test_load_credentials_missing_token_raises_when_non_interactive(tmp_path: Path) -> None:
    """Verify that a missing token file raises GmailAuthError if interactive login is disabled."""
    token_file = tmp_path / "missing_token.json"
    secrets_file = tmp_path / "secrets.json"

    with pytest.raises(GmailAuthError, match="Valid OAuth token missing or expired"):
        load_or_refresh_credentials(
            client_secrets_path=secrets_file,
            token_path=token_file,
            allow_interactive_login=False,
        )


def test_load_credentials_interactive_missing_secrets_raises(tmp_path: Path) -> None:
    """Verify that interactive login without client secrets raises GmailAuthError."""
    token_file = tmp_path / "missing_token.json"
    secrets_file = tmp_path / "missing_secrets.json"

    with pytest.raises(GmailAuthError, match="OAuth client secrets file not found"):
        load_or_refresh_credentials(
            client_secrets_path=secrets_file,
            token_path=token_file,
            allow_interactive_login=True,
        )


def test_load_credentials_interactive_flow_success(tmp_path: Path) -> None:
    """Verify interactive OAuth authorization flow via local server."""
    token_file = tmp_path / "token.json"
    secrets_file = tmp_path / "secrets.json"
    secrets_file.write_text('{"installed": {"client_id": "test_id"}}', encoding="utf-8")

    mock_creds = MagicMock()
    mock_creds.valid = True
    mock_creds.to_json.return_value = '{"token": "interactive_token"}'

    mock_flow = MagicMock()
    mock_flow.run_local_server.return_value = mock_creds

    with patch(
        "core_services.gmail.auth.InstalledAppFlow.from_client_secrets_file",
        return_value=mock_flow,
    ) as mock_flow_init:
        creds = load_or_refresh_credentials(
            client_secrets_path=secrets_file,
            token_path=token_file,
            allow_interactive_login=True,
        )

    mock_flow_init.assert_called_once()
    mock_flow.run_local_server.assert_called_once_with(port=0)
    assert creds is mock_creds
    assert token_file.is_file()
    assert token_file.read_text(encoding="utf-8") == '{"token": "interactive_token"}'


def test_write_token_file_permissions(tmp_path: Path) -> None:
    """Verify _write_token_file sets 0600 on the token file and 0700 on created dirs."""
    subdir = tmp_path / "subdir"
    token_file = subdir / "token.json"
    _write_token_file(token_file, '{"token": "secret"}')

    assert token_file.is_file()
    assert token_file.read_text(encoding="utf-8") == '{"token": "secret"}'
    assert S_IMODE(token_file.stat().st_mode) == 0o600
    assert S_IMODE(subdir.stat().st_mode) == 0o700


def test_load_credentials_hardens_permissive_token_file(tmp_path: Path) -> None:
    """Verify loading a valid token tightens permissive 0644 permissions to 0600."""
    token_file = tmp_path / "token.json"
    token_file.write_text('{"token": "valid"}', encoding="utf-8")
    token_file.chmod(0o644)
    secrets_file = tmp_path / "secrets.json"

    mock_creds = MagicMock()
    mock_creds.valid = True
    mock_creds.expired = False
    mock_creds.has_scopes.return_value = True

    patch_target = "core_services.gmail.auth.Credentials.from_authorized_user_file"
    with patch(patch_target, return_value=mock_creds):
        load_or_refresh_credentials(
            client_secrets_path=secrets_file,
            token_path=token_file,
            allow_interactive_login=False,
        )

    assert S_IMODE(token_file.stat().st_mode) == 0o600


def test_build_gmail_service() -> None:
    """Verify build_gmail_service configures discovery and credentials properly."""
    mock_creds = MagicMock()
    mock_built_service = MagicMock()

    with patch("core_services.gmail.auth.build", return_value=mock_built_service) as mock_build:
        service = build_gmail_service(mock_creds)

    mock_build.assert_called_once_with("gmail", "v1", credentials=mock_creds, cache_discovery=False)
    assert service is mock_built_service


def test_extract_account_email_success() -> None:
    """Verify extracting email address from Gmail user profile."""
    mock_service = MagicMock()
    mock_service.users().getProfile(userId="me").execute.return_value = {
        "emailAddress": "testuser@gmail.com",
        "messagesTotal": 100,
    }

    email = extract_account_email(mock_service)
    assert email == "testuser@gmail.com"


def test_extract_account_email_missing_field_raises() -> None:
    """Verify that a profile missing emailAddress raises GmailAuthError."""
    mock_service = MagicMock()
    mock_service.users().getProfile(userId="me").execute.return_value = {"messagesTotal": 0}

    with pytest.raises(GmailAuthError, match="Gmail profile did not return a valid emailAddress"):
        extract_account_email(mock_service)


def test_extract_account_email_api_error_raises() -> None:
    """Verify that an API error during profile retrieval raises GmailAuthError."""
    mock_service = MagicMock()
    mock_service.users().getProfile(userId="me").execute.side_effect = RuntimeError("Network error")

    with pytest.raises(GmailAuthError, match="Failed to fetch Gmail user profile"):
        extract_account_email(mock_service)


def test_extract_account_email_non_dict_profile_raises() -> None:
    """Verify that a non-dict profile payload raises GmailAuthError instead of AttributeError."""
    mock_service = MagicMock()
    mock_service.users().getProfile(userId="me").execute.return_value = ["unexpected"]

    with pytest.raises(GmailAuthError, match="Gmail profile did not return a valid emailAddress"):
        extract_account_email(mock_service)
