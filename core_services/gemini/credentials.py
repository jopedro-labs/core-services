"""Centralized loader for Gemini API credentials and model configuration."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

from core_services.config import get_gemini_env_path

DEFAULT_GEMINI_ENV_PATH: Path = get_gemini_env_path()


def parse_env_file(path: Path) -> dict[str, str]:
    """Parse key-value pairs from an env file without external runtime dependencies."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    try:
        content: str = path.read_text(encoding="utf-8")
    except OSError, PermissionError:
        return values

    for raw_line in content.splitlines():
        line: str = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" in line:
            key, val = line.split("=", 1)
            clean_key: str = key.strip()
            clean_val: str = val.strip()
            if (clean_val.startswith('"') and clean_val.endswith('"')) or (
                clean_val.startswith("'") and clean_val.endswith("'")
            ):
                clean_val = clean_val[1:-1]
            values[clean_key] = clean_val
    return values


def load_gemini_credentials(
    env_path: str | Path | None = None,
) -> tuple[str, str | None]:
    """Load Gemini configuration from api.env into os.environ.

    Explicit environment variables already present in os.environ are preserved and take precedence.

    Raises:
        ValueError: If GEMINI_API_KEY is not configured or is empty.
    """
    target_path: Path = (
        Path(env_path).expanduser() if env_path is not None else get_gemini_env_path()
    )

    if not os.environ.get("GEMINI_API_KEY") or not os.environ.get("GEMINI_MODEL"):
        env_vars: dict[str, str] = parse_env_file(target_path)
        for k, v in env_vars.items():
            if k not in os.environ and v:
                os.environ[k] = v

    api_key: str | None = os.environ.get("GEMINI_API_KEY")
    if not api_key or not api_key.strip():
        raise ValueError(
            f"GEMINI_API_KEY environment variable is not configured or is empty in '{target_path}'."
        )

    model: str | None = os.environ.get("GEMINI_MODEL")
    return api_key, model


def get_gemini_model(
    env_path: str | Path | None = None,
    fallback_model: str | None = None,
) -> str:
    """Retrieve the effective Gemini model name, resolving credentials first if unset.

    Raises:
        ValueError: If GEMINI_MODEL is not configured and no fallback_model was provided.
    """
    if not os.environ.get("GEMINI_MODEL"):
        with contextlib.suppress(ValueError):
            load_gemini_credentials(env_path)
    model: str | None = os.environ.get("GEMINI_MODEL") or fallback_model
    if not model or not model.strip():
        raise ValueError("GEMINI_MODEL environment variable is not configured.")
    return model


def get_gemini_api_key(env_path: str | Path | None = None) -> str:
    """Retrieve the Gemini API key, resolving credentials first if unset.

    Raises:
        ValueError: If GEMINI_API_KEY is missing or empty.
    """
    if not os.environ.get("GEMINI_API_KEY"):
        load_gemini_credentials(env_path)
    api_key: str | None = os.environ.get("GEMINI_API_KEY")
    if not api_key or not api_key.strip():
        target: Path = (
            Path(env_path).expanduser() if env_path is not None else get_gemini_env_path()
        )
        raise ValueError(
            f"GEMINI_API_KEY environment variable is not configured or is empty in '{target}'."
        )
    return api_key
