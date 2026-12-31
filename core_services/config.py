"""Centralized configuration directory and portable credential path resolution."""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_GDRIVE_ACCOUNT_SUBPATH: str = "gdrive_token.json"


def get_config_dir() -> Path:
    """Return the base configuration directory.

    Resolves CORE_LIB_CONFIG_DIR or CONFIG_DIR environment variables,
    defaulting to '~/.config' expanded to the user's home directory.
    """
    raw_dir: str = os.getenv("CORE_LIB_CONFIG_DIR") or os.getenv("CONFIG_DIR") or "~/.config"
    return Path(raw_dir).expanduser()


def get_credentials_dir() -> Path:
    """Return the base credentials directory (<config_dir>/credentials)."""
    return get_config_dir() / "credentials"


def get_gdrive_credentials_path() -> Path:
    """Return the Google Drive client secrets file path.

    Honors GDRIVE_CREDENTIALS_PATH if set (recommended for per-account layout:
    <config_dir>/credentials/google/<account>/client_secret.json); otherwise
    falls back to <config_dir>/credentials/google/client_secret.json.
    """
    explicit: str | None = os.getenv("GDRIVE_CREDENTIALS_PATH")
    if explicit:
        return Path(explicit).expanduser()
    return get_credentials_dir() / "google" / "client_secret.json"


def get_gdrive_token_path() -> Path:
    """Return the Google Drive OAuth token file path.

    Honors GDRIVE_TOKEN_PATH if set; otherwise joins GDRIVE_ACCOUNT_SUBPATH
    (e.g. '<account>/gdrive_token.json', falling back to 'gdrive_token.json'
    when unset or blank) under <config_dir>/credentials/google/.
    """
    explicit: str | None = os.getenv("GDRIVE_TOKEN_PATH")
    if explicit:
        return Path(explicit).expanduser()
    raw_subpath: str = (os.getenv("GDRIVE_ACCOUNT_SUBPATH") or "").strip()
    account_subpath: str = raw_subpath or DEFAULT_GDRIVE_ACCOUNT_SUBPATH
    return get_credentials_dir() / "google" / account_subpath


def get_gemini_env_path() -> Path:
    """Return the Gemini API environment file path.

    Honors GEMINI_ENV_PATH environment variable if set; otherwise
    defaults to <config_dir>/credentials/api.env.
    """
    explicit: str | None = os.getenv("GEMINI_ENV_PATH")
    if explicit:
        return Path(explicit).expanduser()
    return get_credentials_dir() / "api.env"


def get_discord_env_path() -> Path:
    """Return the Discord environment file path.

    Honors DISCORD_ENV_PATH environment variable if set; otherwise
    defaults to <config_dir>/credentials/discord/discord.env.
    """
    explicit: str | None = os.getenv("DISCORD_ENV_PATH")
    if explicit:
        return Path(explicit).expanduser()
    return get_credentials_dir() / "discord" / "discord.env"
