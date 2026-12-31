"""Unit tests for core_services.config portable path and directory resolution."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from core_services.config import (
    get_config_dir,
    get_credentials_dir,
    get_discord_env_path,
    get_gdrive_credentials_path,
    get_gdrive_token_path,
    get_gemini_env_path,
)
from core_services.discord.discord_service import load_discord_webhook
from core_services.gdrive.gdrive_auth import get_google_service_credentials
from core_services.gemini.credentials import load_gemini_credentials


def test_get_config_dir_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CORE_LIB_CONFIG_DIR", raising=False)
    monkeypatch.delenv("CONFIG_DIR", raising=False)
    assert get_config_dir() == Path.home() / ".config"


def test_get_config_dir_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    custom_dir: Path = tmp_path / "custom_config"
    monkeypatch.setenv("CONFIG_DIR", str(custom_dir))
    monkeypatch.delenv("CORE_LIB_CONFIG_DIR", raising=False)
    assert get_config_dir() == custom_dir


def test_core_services_config_dir_precedence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    primary_dir: Path = tmp_path / "primary"
    secondary_dir: Path = tmp_path / "secondary"
    monkeypatch.setenv("CORE_LIB_CONFIG_DIR", str(primary_dir))
    monkeypatch.setenv("CONFIG_DIR", str(secondary_dir))
    assert get_config_dir() == primary_dir


def test_get_credentials_dir_derived(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    custom_dir: Path = tmp_path / "base_cfg"
    monkeypatch.setenv("CONFIG_DIR", str(custom_dir))
    assert get_credentials_dir() == custom_dir / "credentials"


def test_gdrive_paths_derived_and_overridden(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    custom_dir: Path = tmp_path / "my_cfg"
    monkeypatch.setenv("CONFIG_DIR", str(custom_dir))
    monkeypatch.delenv("GDRIVE_CREDENTIALS_PATH", raising=False)
    monkeypatch.delenv("GDRIVE_TOKEN_PATH", raising=False)

    expected_creds: Path = custom_dir / "credentials" / "google" / "client_secret.json"
    expected_token: Path = custom_dir / "credentials" / "google" / "gdrive_token.json"
    assert get_gdrive_credentials_path() == expected_creds
    assert get_gdrive_token_path() == expected_token

    # Test account subpath override
    monkeypatch.setenv("GDRIVE_ACCOUNT_SUBPATH", "account2/token.json")
    assert (
        get_gdrive_token_path() == custom_dir / "credentials" / "google" / "account2" / "token.json"
    )

    # Empty or whitespace GDRIVE_ACCOUNT_SUBPATH falls back to default account subpath
    monkeypatch.setenv("GDRIVE_ACCOUNT_SUBPATH", "")
    assert get_gdrive_token_path() == expected_token
    monkeypatch.setenv("GDRIVE_ACCOUNT_SUBPATH", "   ")
    assert get_gdrive_token_path() == expected_token

    # Test explicit file overrides take precedence over GDRIVE_ACCOUNT_SUBPATH
    monkeypatch.setenv("GDRIVE_ACCOUNT_SUBPATH", "account2/token.json")
    explicit_creds: Path = tmp_path / "explicit" / "secret.json"
    explicit_tok: Path = tmp_path / "explicit" / "token.json"
    monkeypatch.setenv("GDRIVE_CREDENTIALS_PATH", str(explicit_creds))
    monkeypatch.setenv("GDRIVE_TOKEN_PATH", str(explicit_tok))
    assert get_gdrive_credentials_path() == explicit_creds
    assert get_gdrive_token_path() == explicit_tok


def test_gdrive_paths_default_home_account_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifies unset env vars resolve to ~/.config/credentials/google/."""
    monkeypatch.delenv("CORE_LIB_CONFIG_DIR", raising=False)
    monkeypatch.delenv("CONFIG_DIR", raising=False)
    monkeypatch.delenv("GDRIVE_CREDENTIALS_PATH", raising=False)
    monkeypatch.delenv("GDRIVE_TOKEN_PATH", raising=False)
    monkeypatch.delenv("GDRIVE_ACCOUNT_SUBPATH", raising=False)

    google_dir: Path = Path.home() / ".config" / "credentials" / "google"
    assert get_gdrive_credentials_path() == google_dir / "client_secret.json"
    assert get_gdrive_token_path() == google_dir / "gdrive_token.json"


def test_gemini_and_discord_paths_derived_and_overridden(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    custom_dir: Path = tmp_path / "cfg"
    monkeypatch.setenv("CONFIG_DIR", str(custom_dir))
    monkeypatch.delenv("GEMINI_ENV_PATH", raising=False)
    monkeypatch.delenv("DISCORD_ENV_PATH", raising=False)

    assert get_gemini_env_path() == custom_dir / "credentials" / "api.env"
    assert get_discord_env_path() == custom_dir / "credentials" / "discord" / "discord.env"

    explicit_gemini: Path = tmp_path / "gemini.env"
    explicit_discord: Path = tmp_path / "discord.env"
    monkeypatch.setenv("GEMINI_ENV_PATH", str(explicit_gemini))
    monkeypatch.setenv("DISCORD_ENV_PATH", str(explicit_discord))
    assert get_gemini_env_path() == explicit_gemini
    assert get_discord_env_path() == explicit_discord


def test_gemini_loader_resolves_via_config_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    custom_dir: Path = tmp_path / "cfg_root"
    monkeypatch.setenv("CONFIG_DIR", str(custom_dir))
    monkeypatch.delenv("GEMINI_ENV_PATH", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)

    gemini_file: Path = custom_dir / "credentials" / "api.env"
    gemini_file.parent.mkdir(parents=True, exist_ok=True)
    gemini_file.write_text(
        "GEMINI_API_KEY=key-via-config-dir\nGEMINI_MODEL=custom-model\n",
        encoding="utf-8",
    )

    api_key, model = load_gemini_credentials()
    assert api_key == "key-via-config-dir"
    assert model == "custom-model"


def test_discord_loader_resolves_via_config_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    custom_dir: Path = tmp_path / "cfg_root"
    monkeypatch.setenv("CONFIG_DIR", str(custom_dir))
    monkeypatch.delenv("DISCORD_ENV_PATH", raising=False)
    monkeypatch.delenv("INFRA_ALERTS_DISCORD_WEBHOOK", raising=False)

    discord_file: Path = custom_dir / "credentials" / "discord" / "discord.env"
    discord_file.parent.mkdir(parents=True, exist_ok=True)
    discord_file.write_text(
        'INFRA_ALERTS_DISCORD_WEBHOOK="https://discord.com/webhook/via-config-dir"\n',
        encoding="utf-8",
    )

    webhook: str | None = load_discord_webhook()
    assert webhook == "https://discord.com/webhook/via-config-dir"
    assert os.getenv("INFRA_ALERTS_DISCORD_WEBHOOK") == "https://discord.com/webhook/via-config-dir"


def test_gdrive_auth_resolves_via_config_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    custom_dir: Path = tmp_path / "cfg_root"
    monkeypatch.setenv("CONFIG_DIR", str(custom_dir))
    monkeypatch.delenv("GDRIVE_CREDENTIALS_PATH", raising=False)
    monkeypatch.delenv("GDRIVE_TOKEN_PATH", raising=False)

    expected_missing_token: Path = custom_dir / "credentials" / "google" / "gdrive_token.json"

    with pytest.raises(FileNotFoundError) as exc_info:
        get_google_service_credentials(allow_interactive_login=False)

    assert str(expected_missing_token) in str(exc_info.value)
