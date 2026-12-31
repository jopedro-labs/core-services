from pathlib import Path

import pytest

import core_lib
import core_lib.config
import core_lib.discord
import core_lib.gdrive
import core_lib.gemini
import core_lib.gmail


def test_package_version_and_typing_marker() -> None:
    assert core_lib.__version__ == "0.1.0"
    py_typed: Path = Path(core_lib.__file__).parent / "py.typed"
    assert py_typed.is_file(), "core_lib/py.typed must exist for PEP 561 compliance"


def test_discord_submodule_getattr_resolution() -> None:
    assert core_lib.discord.DiscordNotifier is not None
    assert core_lib.discord.DiscordNotificationError is not None

    with pytest.raises(
        AttributeError, match=r"module 'core_lib\.discord' has no attribute 'NonExistent'"
    ):
        _ = core_lib.discord.NonExistent


def test_gdrive_submodule_getattr_resolution() -> None:
    assert core_lib.gdrive.GDriveService is not None
    assert core_lib.gdrive.GoogleAuthError is not None
    assert core_lib.gdrive.get_google_service_credentials is not None
    assert core_lib.gdrive.sanitize_gdrive_folder_id is not None

    with pytest.raises(
        AttributeError, match=r"module 'core_lib\.gdrive' has no attribute 'NonExistent'"
    ):
        _ = core_lib.gdrive.NonExistent


def test_gmail_submodule_exports() -> None:
    assert core_lib.gmail.GmailClient is not None
    assert core_lib.gmail.GmailMessage is not None
    assert core_lib.gmail.GmailLabel is not None
    assert core_lib.gmail.load_or_refresh_credentials is not None
    assert core_lib.gmail.build_gmail_service is not None
    assert core_lib.gmail.GmailPermissionError is not None


def test_gemini_submodule_exports() -> None:
    assert core_lib.gemini.DEFAULT_GEMINI_ENV_PATH is not None
    assert core_lib.gemini.load_gemini_credentials is not None
    assert core_lib.gemini.get_gemini_model is not None
    assert core_lib.gemini.get_gemini_api_key is not None


def test_config_submodule_exports() -> None:
    assert core_lib.config.get_config_dir is not None
    assert core_lib.config.get_credentials_dir is not None
    assert core_lib.config.get_gdrive_credentials_path is not None
    assert core_lib.config.get_gdrive_token_path is not None
    assert core_lib.config.get_gemini_env_path is not None
    assert core_lib.config.get_discord_env_path is not None
