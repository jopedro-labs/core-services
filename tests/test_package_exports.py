from pathlib import Path

import pytest

import core_services
import core_services.config
import core_services.discord
import core_services.gdrive
import core_services.gemini
import core_services.gmail


def test_package_version_and_typing_marker() -> None:
    assert core_services.__version__ == "0.1.0"
    py_typed: Path = Path(core_services.__file__).parent / "py.typed"
    assert py_typed.is_file(), "core_services/py.typed must exist for PEP 561 compliance"


def test_discord_submodule_getattr_resolution() -> None:
    assert core_services.discord.DiscordNotifier is not None
    assert core_services.discord.DiscordNotificationError is not None

    with pytest.raises(
        AttributeError, match=r"module 'core_services\.discord' has no attribute 'NonExistent'"
    ):
        _ = core_services.discord.NonExistent


def test_gdrive_submodule_getattr_resolution() -> None:
    assert core_services.gdrive.GDriveService is not None
    assert core_services.gdrive.GoogleAuthError is not None
    assert core_services.gdrive.get_google_service_credentials is not None
    assert core_services.gdrive.sanitize_gdrive_folder_id is not None

    with pytest.raises(
        AttributeError, match=r"module 'core_services\.gdrive' has no attribute 'NonExistent'"
    ):
        _ = core_services.gdrive.NonExistent


def test_gmail_submodule_exports() -> None:
    assert core_services.gmail.GmailClient is not None
    assert core_services.gmail.GmailMessage is not None
    assert core_services.gmail.GmailLabel is not None
    assert core_services.gmail.load_or_refresh_credentials is not None
    assert core_services.gmail.build_gmail_service is not None
    assert core_services.gmail.GmailPermissionError is not None


def test_gemini_submodule_exports() -> None:
    assert core_services.gemini.DEFAULT_GEMINI_ENV_PATH is not None
    assert core_services.gemini.load_gemini_credentials is not None
    assert core_services.gemini.get_gemini_model is not None
    assert core_services.gemini.get_gemini_api_key is not None


def test_config_submodule_exports() -> None:
    assert core_services.config.get_config_dir is not None
    assert core_services.config.get_credentials_dir is not None
    assert core_services.config.get_gdrive_credentials_path is not None
    assert core_services.config.get_gdrive_token_path is not None
    assert core_services.config.get_gemini_env_path is not None
    assert core_services.config.get_discord_env_path is not None
