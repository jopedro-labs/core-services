"""Tests for the scripts/gdrive_auth.py interactive OAuth2 token CLI."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from stat import S_IMODE
from unittest.mock import MagicMock, patch

import pytest

from core_services.gdrive.gdrive_auth import GoogleAuthError
from scripts.gdrive_auth import main, run_gdrive_auth


def test_cli_generates_token_using_env_paths_with_restrictive_permissions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies CLI resolves env paths, runs interactive OAuth2, and sets 0700/0600 modes."""
    creds_file: Path = tmp_path / "client_secret.json"
    creds_file.write_text('{"installed": {"client_id": "abc"}}', encoding="utf-8")
    token_dir: Path = tmp_path / "credentials" / "google" / "example-account"
    token_file: Path = token_dir / "gdrive_token.json"

    monkeypatch.setenv("GDRIVE_CREDENTIALS_PATH", str(creds_file))
    monkeypatch.setenv("GDRIVE_TOKEN_PATH", str(token_file))

    mock_creds: MagicMock = MagicMock()
    mock_creds.valid = True
    mock_creds.to_json.return_value = '{"token": "cli_generated"}'

    mock_flow: MagicMock = MagicMock()
    mock_flow.run_local_server.return_value = mock_creds

    with patch(
        "core_services.gdrive.gdrive_auth.InstalledAppFlow.from_client_secrets_file",
        return_value=mock_flow,
    ) as mock_flow_cls:
        exit_code: int = main([])

    assert exit_code == 0
    mock_flow_cls.assert_called_once()
    mock_flow.run_local_server.assert_called_once_with(port=0)
    assert token_file.is_file()
    assert token_file.read_text(encoding="utf-8") == '{"token": "cli_generated"}'
    assert S_IMODE(token_file.stat().st_mode) == 0o600
    assert S_IMODE(token_dir.stat().st_mode) == 0o700


def test_cli_supports_explicit_paths_and_force_flag(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies CLI flags override env vars and forward --force cleanly."""
    monkeypatch.setenv("GDRIVE_CREDENTIALS_PATH", str(tmp_path / "env_secret.json"))
    monkeypatch.setenv("GDRIVE_TOKEN_PATH", str(tmp_path / "env_token.json"))
    creds_file: Path = tmp_path / "custom_secret.json"
    token_file: Path = tmp_path / "custom_token.json"

    with patch("scripts.gdrive_auth.get_google_service_credentials") as mock_get_creds:
        exit_code: int = main(
            [
                "--credentials-path",
                str(creds_file),
                "--token-path",
                str(token_file),
                "--force",
            ]
        )

    assert exit_code == 0
    mock_get_creds.assert_called_once_with(
        credentials_path=creds_file,
        token_path=token_file,
        allow_interactive_login=True,
        force_reauth=True,
    )


def test_cli_returns_nonzero_when_client_secret_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies CLI handles missing client_secret.json gracefully and returns exit code 1."""
    monkeypatch.setenv("GDRIVE_CREDENTIALS_PATH", str(tmp_path / "missing_secret.json"))
    monkeypatch.setenv("GDRIVE_TOKEN_PATH", str(tmp_path / "gdrive_token.json"))

    exit_code: int = main([])
    assert exit_code == 1


def test_cli_returns_nonzero_on_google_auth_error(tmp_path: Path) -> None:
    """Verifies CLI catches GoogleAuthError and returns exit code 1."""
    with patch(
        "scripts.gdrive_auth.get_google_service_credentials",
        side_effect=GoogleAuthError("browser flow failed"),
    ):
        exit_code: int = main(
            [
                "--credentials-path",
                str(tmp_path / "secret.json"),
                "--token-path",
                str(tmp_path / "token.json"),
            ]
        )

    assert exit_code == 1


def test_run_gdrive_auth_resolves_default_config_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies run_gdrive_auth uses CORE_LIB_CONFIG_DIR default token path when unset."""
    monkeypatch.delenv("GDRIVE_CREDENTIALS_PATH", raising=False)
    monkeypatch.delenv("GDRIVE_TOKEN_PATH", raising=False)
    monkeypatch.delenv("GDRIVE_ACCOUNT_SUBPATH", raising=False)
    monkeypatch.setenv("CORE_LIB_CONFIG_DIR", str(tmp_path))

    expected_creds: Path = tmp_path / "credentials" / "google" / "client_secret.json"
    expected_token: Path = tmp_path / "credentials" / "google" / "gdrive_token.json"

    with patch("scripts.gdrive_auth.get_google_service_credentials") as mock_get_creds:
        result_path: Path = run_gdrive_auth()

    assert result_path == expected_token
    mock_get_creds.assert_called_once_with(
        credentials_path=expected_creds,
        token_path=expected_token,
        allow_interactive_login=True,
        force_reauth=False,
    )


def test_cli_help_invocation() -> None:
    """Black-box check that scripts/gdrive_auth.py --help executes cleanly."""
    res: subprocess.CompletedProcess[str] = subprocess.run(
        [sys.executable, "scripts/gdrive_auth.py", "--help"],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0
    assert "--force" in res.stdout
    assert "--credentials-path" in res.stdout
    assert "--token-path" in res.stdout
    assert "gdrive_token.json" in res.stdout
