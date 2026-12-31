from __future__ import annotations

from pathlib import Path
from stat import S_IMODE
from unittest.mock import MagicMock, patch

import pytest
from google.auth.exceptions import RefreshError

from core_services.gdrive.gdrive_auth import (
    GoogleAuthError,
    _write_token_file,
    get_google_service_credentials,
)


def test_raises_when_token_missing_in_non_interactive_mode(tmp_path: Path) -> None:
    """Verifies non-interactive mode raises FileNotFoundError when token file is missing."""
    creds_file: Path = tmp_path / "creds.json"
    creds_file.write_text('{"installed": {"client_id": "123"}}', encoding="utf-8")

    with pytest.raises(FileNotFoundError, match=r"Missing OAuth2 token file"):
        get_google_service_credentials(
            credentials_path=creds_file,
            token_path=tmp_path / "missing_token.json",
            allow_interactive_login=False,
        )


def test_raises_when_both_credentials_and_token_missing(tmp_path: Path) -> None:
    """Verifies clear error when both client secret and token files are missing."""
    with pytest.raises(FileNotFoundError, match=r"Both OAuth client secret.*token file.*missing"):
        get_google_service_credentials(
            credentials_path=tmp_path / "missing_creds.json",
            token_path=tmp_path / "missing_token.json",
            allow_interactive_login=False,
        )


def test_raises_when_credentials_file_missing(tmp_path: Path) -> None:
    """Verifies FileNotFoundError when client secret file does not exist."""
    with pytest.raises(FileNotFoundError, match=r"Missing OAuth2 client secret file"):
        get_google_service_credentials(
            credentials_path=tmp_path / "missing.json",
            token_path=tmp_path / "token.json",
            allow_interactive_login=True,
        )


def test_loads_existing_valid_token(tmp_path: Path) -> None:
    """Verifies valid cached credentials are returned without refresh or interactive flow."""
    creds_file: Path = tmp_path / "creds.json"
    creds_file.write_text('{"installed": {"client_id": "123"}}', encoding="utf-8")
    token_path: Path = tmp_path / "token.json"
    token_path.write_text("{}", encoding="utf-8")

    mock_creds: MagicMock = MagicMock()
    mock_creds.valid = True

    with patch(
        "core_services.gdrive.gdrive_auth.Credentials.from_authorized_user_file",
        return_value=mock_creds,
    ):
        result = get_google_service_credentials(
            credentials_path=creds_file,
            token_path=token_path,
        )

    assert result is mock_creds


def test_refreshes_expired_token(tmp_path: Path) -> None:
    """Verifies expired token with refresh_token is refreshed and persisted."""
    creds_file: Path = tmp_path / "creds.json"
    creds_file.write_text('{"installed": {"client_id": "123"}}', encoding="utf-8")
    token_path: Path = tmp_path / "token.json"
    token_path.write_text("{}", encoding="utf-8")

    mock_creds: MagicMock = MagicMock()
    mock_creds.valid = False
    mock_creds.expired = True
    mock_creds.refresh_token = "refresh"  # noqa: S105
    mock_creds.to_json.return_value = "{}"

    def _mark_valid(_request: object) -> None:
        mock_creds.valid = True

    mock_creds.refresh.side_effect = _mark_valid

    with patch(
        "core_services.gdrive.gdrive_auth.Credentials.from_authorized_user_file",
        return_value=mock_creds,
    ):
        result = get_google_service_credentials(
            credentials_path=creds_file,
            token_path=token_path,
        )

    mock_creds.refresh.assert_called_once()
    assert result is mock_creds


def test_raises_google_auth_error_on_expired_or_revoked_refresh(tmp_path: Path) -> None:
    """Verifies RefreshError (e.g. invalid_grant) raises GoogleAuthError clearly."""
    creds_file: Path = tmp_path / "creds.json"
    creds_file.write_text('{"installed": {"client_id": "123"}}', encoding="utf-8")
    token_path: Path = tmp_path / "token.json"
    token_path.write_text("{}", encoding="utf-8")

    mock_creds: MagicMock = MagicMock()
    mock_creds.valid = False
    mock_creds.expired = True
    mock_creds.refresh_token = "refresh"  # noqa: S105
    mock_creds.refresh.side_effect = RefreshError(
        "invalid_grant: Token has been expired or revoked."
    )  # type: ignore[no-untyped-call]

    with (
        patch(
            "core_services.gdrive.gdrive_auth.Credentials.from_authorized_user_file",
            return_value=mock_creds,
        ),
        pytest.raises(GoogleAuthError, match=r"expired or revoked"),
    ):
        get_google_service_credentials(
            credentials_path=creds_file,
            token_path=token_path,
        )


def test_raises_google_auth_error_when_token_unusable_without_expiry(tmp_path: Path) -> None:
    """Verifies non-interactive failure when token exists but is not valid or refreshable."""
    creds_file: Path = tmp_path / "creds.json"
    creds_file.write_text('{"installed": {"client_id": "123"}}', encoding="utf-8")
    token_path: Path = tmp_path / "token.json"
    token_path.write_text("{}", encoding="utf-8")

    mock_creds: MagicMock = MagicMock()
    mock_creds.valid = False
    mock_creds.expired = False
    mock_creds.refresh_token = None

    with (
        patch(
            "core_services.gdrive.gdrive_auth.Credentials.from_authorized_user_file",
            return_value=mock_creds,
        ),
        pytest.raises(GoogleAuthError, match=r"Authentication failed for token"),
    ):
        get_google_service_credentials(
            credentials_path=creds_file,
            token_path=token_path,
            allow_interactive_login=False,
        )


def test_uses_env_var_for_credentials_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifies GDRIVE_CREDENTIALS_PATH and GDRIVE_TOKEN_PATH environment overrides."""
    monkeypatch.setenv("GDRIVE_CREDENTIALS_PATH", str(tmp_path / "missing.json"))
    monkeypatch.setenv("GDRIVE_TOKEN_PATH", str(tmp_path / "token.json"))

    with pytest.raises(FileNotFoundError):
        get_google_service_credentials(allow_interactive_login=True)


def test_triggers_browser_flow_when_no_token_exists(tmp_path: Path) -> None:
    """Verifies interactive OAuth flow writes token when allow_interactive_login is True."""
    creds_file: Path = tmp_path / "credentials.json"
    creds_file.write_text('{"installed": {"client_id": "123"}}', encoding="utf-8")
    token_file: Path = tmp_path / "token.json"

    mock_creds: MagicMock = MagicMock()
    mock_creds.valid = True
    mock_creds.to_json.return_value = "{}"

    with patch(
        "core_services.gdrive.gdrive_auth.InstalledAppFlow.from_client_secrets_file"
    ) as mock_flow_cls:
        mock_flow: MagicMock = MagicMock()
        mock_flow.run_local_server.return_value = mock_creds
        mock_flow_cls.return_value = mock_flow

        res = get_google_service_credentials(
            credentials_path=creds_file,
            token_path=token_file,
            allow_interactive_login=True,
        )

        assert res is mock_creds
        mock_flow.run_local_server.assert_called_once_with(port=0)
        assert token_file.exists()
        assert S_IMODE(token_file.stat().st_mode) == 0o600


def test_write_token_file_sets_0600_and_0700_for_created_dirs(tmp_path: Path) -> None:
    """Verifies created parent/account directories get 0700 and token file gets 0600."""
    original_tmp_mode: int = S_IMODE(tmp_path.stat().st_mode)
    creds_dir: Path = tmp_path / "credentials"
    google_dir: Path = creds_dir / "google"
    account_dir: Path = google_dir / "example-account"
    token_file: Path = account_dir / "gdrive_token.json"

    _write_token_file(token_file, '{"token": "secret"}')

    assert token_file.is_file()
    assert token_file.read_text(encoding="utf-8") == '{"token": "secret"}'
    assert S_IMODE(token_file.stat().st_mode) == 0o600
    assert S_IMODE(account_dir.stat().st_mode) == 0o700
    assert S_IMODE(google_dir.stat().st_mode) == 0o700
    assert S_IMODE(creds_dir.stat().st_mode) == 0o700
    assert S_IMODE(tmp_path.stat().st_mode) == original_tmp_mode


def test_write_token_file_hardens_existing_permissive_file(tmp_path: Path) -> None:
    """Verifies overwriting a permissive token file tightens permissions to 0600."""
    token_file: Path = tmp_path / "gdrive_token.json"
    token_file.write_text('{"token": "old"}', encoding="utf-8")
    token_file.chmod(0o644)

    _write_token_file(token_file, '{"token": "new"}')

    assert token_file.read_text(encoding="utf-8") == '{"token": "new"}'
    assert S_IMODE(token_file.stat().st_mode) == 0o600


def test_loads_existing_valid_token_hardens_permissive_permissions(tmp_path: Path) -> None:
    """Verifies loading an existing valid token tightens permissive 0644 mode to 0600."""
    creds_file: Path = tmp_path / "creds.json"
    creds_file.write_text('{"installed": {"client_id": "123"}}', encoding="utf-8")
    token_path: Path = tmp_path / "token.json"
    token_path.write_text("{}", encoding="utf-8")
    token_path.chmod(0o644)

    mock_creds: MagicMock = MagicMock()
    mock_creds.valid = True

    with patch(
        "core_services.gdrive.gdrive_auth.Credentials.from_authorized_user_file",
        return_value=mock_creds,
    ):
        result = get_google_service_credentials(
            credentials_path=creds_file,
            token_path=token_path,
        )

    assert result is mock_creds
    assert S_IMODE(token_path.stat().st_mode) == 0o600


def test_refreshed_token_enforces_0600_permissions(tmp_path: Path) -> None:
    """Verifies refreshing an expired token persists it with 0600 permissions."""
    creds_file: Path = tmp_path / "creds.json"
    creds_file.write_text('{"installed": {"client_id": "123"}}', encoding="utf-8")
    token_path: Path = tmp_path / "token.json"
    token_path.write_text("{}", encoding="utf-8")
    token_path.chmod(0o644)

    mock_creds: MagicMock = MagicMock()
    mock_creds.valid = False
    mock_creds.expired = True
    mock_creds.refresh_token = "refresh"  # noqa: S105
    mock_creds.to_json.return_value = '{"token": "refreshed"}'

    def _mark_valid(_request: object) -> None:
        mock_creds.valid = True

    mock_creds.refresh.side_effect = _mark_valid

    with patch(
        "core_services.gdrive.gdrive_auth.Credentials.from_authorized_user_file",
        return_value=mock_creds,
    ):
        result = get_google_service_credentials(
            credentials_path=creds_file,
            token_path=token_path,
        )

    assert result is mock_creds
    assert S_IMODE(token_path.stat().st_mode) == 0o600


def test_interactive_login_falls_back_on_revoked_refresh_token(tmp_path: Path) -> None:
    """Verifies interactive renewal falls back to browser flow on RefreshError."""
    creds_file: Path = tmp_path / "client_secret.json"
    creds_file.write_text('{"installed": {"client_id": "123"}}', encoding="utf-8")
    token_file: Path = tmp_path / "gdrive_token.json"
    token_file.write_text('{"token": "expired"}', encoding="utf-8")
    token_file.chmod(0o644)

    expired_creds: MagicMock = MagicMock()
    expired_creds.valid = False
    expired_creds.expired = True
    expired_creds.refresh_token = "revoked_refresh"  # noqa: S105
    expired_creds.refresh.side_effect = RefreshError(
        "invalid_grant: Token has been expired or revoked."
    )  # type: ignore[no-untyped-call]

    fresh_creds: MagicMock = MagicMock()
    fresh_creds.valid = True
    fresh_creds.to_json.return_value = '{"token": "renewed"}'

    mock_flow: MagicMock = MagicMock()
    mock_flow.run_local_server.return_value = fresh_creds

    with (
        patch(
            "core_services.gdrive.gdrive_auth.Credentials.from_authorized_user_file",
            return_value=expired_creds,
        ),
        patch(
            "core_services.gdrive.gdrive_auth.InstalledAppFlow.from_client_secrets_file",
            return_value=mock_flow,
        ) as mock_flow_cls,
    ):
        result = get_google_service_credentials(
            credentials_path=creds_file,
            token_path=token_file,
            allow_interactive_login=True,
        )

    assert result is fresh_creds
    mock_flow_cls.assert_called_once()
    mock_flow.run_local_server.assert_called_once_with(port=0)
    assert token_file.read_text(encoding="utf-8") == '{"token": "renewed"}'
    assert S_IMODE(token_file.stat().st_mode) == 0o600


def test_interactive_login_falls_back_on_corrupt_token_file(tmp_path: Path) -> None:
    """Verifies interactive renewal replaces an unparseable token file."""
    creds_file: Path = tmp_path / "client_secret.json"
    creds_file.write_text('{"installed": {"client_id": "123"}}', encoding="utf-8")
    token_file: Path = tmp_path / "gdrive_token.json"
    token_file.write_text("not-valid-json", encoding="utf-8")

    fresh_creds: MagicMock = MagicMock()
    fresh_creds.valid = True
    fresh_creds.to_json.return_value = '{"token": "recovered"}'

    mock_flow: MagicMock = MagicMock()
    mock_flow.run_local_server.return_value = fresh_creds

    with patch(
        "core_services.gdrive.gdrive_auth.InstalledAppFlow.from_client_secrets_file",
        return_value=mock_flow,
    ):
        result = get_google_service_credentials(
            credentials_path=creds_file,
            token_path=token_file,
            allow_interactive_login=True,
        )

    assert result is fresh_creds
    assert token_file.read_text(encoding="utf-8") == '{"token": "recovered"}'
    assert S_IMODE(token_file.stat().st_mode) == 0o600


def test_interactive_login_falls_back_when_expired_without_refresh_token(tmp_path: Path) -> None:
    """Verifies interactive renewal falls back when expired token lacks refresh_token."""
    creds_file: Path = tmp_path / "client_secret.json"
    creds_file.write_text('{"installed": {"client_id": "123"}}', encoding="utf-8")
    token_file: Path = tmp_path / "gdrive_token.json"
    token_file.write_text('{"token": "expired"}', encoding="utf-8")

    expired_creds: MagicMock = MagicMock()
    expired_creds.valid = False
    expired_creds.expired = True
    expired_creds.refresh_token = None

    fresh_creds: MagicMock = MagicMock()
    fresh_creds.valid = True
    fresh_creds.to_json.return_value = '{"token": "new_interactive"}'

    mock_flow: MagicMock = MagicMock()
    mock_flow.run_local_server.return_value = fresh_creds

    with (
        patch(
            "core_services.gdrive.gdrive_auth.Credentials.from_authorized_user_file",
            return_value=expired_creds,
        ),
        patch(
            "core_services.gdrive.gdrive_auth.InstalledAppFlow.from_client_secrets_file",
            return_value=mock_flow,
        ),
    ):
        result = get_google_service_credentials(
            credentials_path=creds_file,
            token_path=token_file,
            allow_interactive_login=True,
        )

    assert result is fresh_creds
    assert token_file.read_text(encoding="utf-8") == '{"token": "new_interactive"}'
    assert S_IMODE(token_file.stat().st_mode) == 0o600


def test_force_reauth_bypasses_valid_cached_token(tmp_path: Path) -> None:
    """Verifies force_reauth skips valid cached token and runs interactive OAuth2 flow."""
    creds_file: Path = tmp_path / "client_secret.json"
    creds_file.write_text('{"installed": {"client_id": "123"}}', encoding="utf-8")
    token_file: Path = tmp_path / "nested" / "gdrive_token.json"
    token_file.parent.mkdir(mode=0o700)
    token_file.write_text('{"token": "old_valid"}', encoding="utf-8")
    token_file.chmod(0o644)

    fresh_creds: MagicMock = MagicMock()
    fresh_creds.valid = True
    fresh_creds.to_json.return_value = '{"token": "forced_new"}'

    mock_flow: MagicMock = MagicMock()
    mock_flow.run_local_server.return_value = fresh_creds

    with (
        patch(
            "core_services.gdrive.gdrive_auth.Credentials.from_authorized_user_file"
        ) as mock_from_file,
        patch(
            "core_services.gdrive.gdrive_auth.InstalledAppFlow.from_client_secrets_file",
            return_value=mock_flow,
        ),
    ):
        result = get_google_service_credentials(
            credentials_path=creds_file,
            token_path=token_file,
            allow_interactive_login=True,
            force_reauth=True,
        )

    mock_from_file.assert_not_called()
    assert result is fresh_creds
    assert token_file.read_text(encoding="utf-8") == '{"token": "forced_new"}'
    assert S_IMODE(token_file.stat().st_mode) == 0o600


def test_force_reauth_without_interactive_login_raises_value_error(tmp_path: Path) -> None:
    """Verifies force_reauth=True raises ValueError when allow_interactive_login=False."""
    with pytest.raises(ValueError, match=r"force_reauth=True requires allow_interactive_login"):
        get_google_service_credentials(
            credentials_path=tmp_path / "client_secret.json",
            token_path=tmp_path / "gdrive_token.json",
            allow_interactive_login=False,
            force_reauth=True,
        )


def test_explicit_args_override_env_and_default_account_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies explicit credentials_path/token_path args override env vars and defaults."""
    monkeypatch.setenv("GDRIVE_CREDENTIALS_PATH", str(tmp_path / "env_secret.json"))
    monkeypatch.setenv("GDRIVE_TOKEN_PATH", str(tmp_path / "env_token.json"))

    explicit_creds: Path = tmp_path / "arg_secret.json"
    explicit_creds.write_text('{"installed": {"client_id": "123"}}', encoding="utf-8")
    explicit_token: Path = tmp_path / "arg_account" / "arg_token.json"

    mock_creds: MagicMock = MagicMock()
    mock_creds.valid = True
    mock_creds.to_json.return_value = '{"token": "arg_override"}'

    mock_flow: MagicMock = MagicMock()
    mock_flow.run_local_server.return_value = mock_creds

    with patch(
        "core_services.gdrive.gdrive_auth.InstalledAppFlow.from_client_secrets_file",
        return_value=mock_flow,
    ) as mock_flow_cls:
        res = get_google_service_credentials(
            credentials_path=explicit_creds,
            token_path=explicit_token,
            allow_interactive_login=True,
        )

    assert res is mock_creds
    mock_flow_cls.assert_called_once_with(
        str(explicit_creds), ["https://www.googleapis.com/auth/drive"]
    )
    assert explicit_token.is_file()
    assert S_IMODE(explicit_token.parent.stat().st_mode) == 0o700
    assert S_IMODE(explicit_token.stat().st_mode) == 0o600
