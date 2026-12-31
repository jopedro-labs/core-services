"""Unit tests for core_services.gemini credentials loader and environment management."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from core_services.gemini.credentials import (
    get_gemini_api_key,
    get_gemini_model,
    load_gemini_credentials,
    parse_env_file,
)


def test_parse_env_file_parses_valid_lines(tmp_path: Path) -> None:
    env_file = tmp_path / "test.env"
    env_file.write_text(
        """
        # Leading comment
        GEMINI_API_KEY=test-key-123
        export GEMINI_MODEL="gemini-3.8-flash"
        OTHER_VAR='single-quoted'
        EMPTY_LINE=
        INVALID_LINE_NO_EQUALS
        """,
        encoding="utf-8",
    )
    parsed = parse_env_file(env_file)
    assert parsed["GEMINI_API_KEY"] == "test-key-123"
    assert parsed["GEMINI_MODEL"] == "gemini-3.8-flash"
    assert parsed["OTHER_VAR"] == "single-quoted"
    assert parsed["EMPTY_LINE"] == ""
    assert "INVALID_LINE_NO_EQUALS" not in parsed


def test_parse_env_file_missing_and_unreadable(tmp_path: Path) -> None:
    non_existent = tmp_path / "does_not_exist.env"
    assert parse_env_file(non_existent) == {}

    with patch.object(Path, "read_text", side_effect=PermissionError("denied")):
        existing = tmp_path / "locked.env"
        existing.write_text("A=B", encoding="utf-8")
        assert parse_env_file(existing) == {}


def test_load_gemini_credentials_prefers_existing_environ(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "env-key")
    monkeypatch.setenv("GEMINI_MODEL", "custom-model")

    env_file = tmp_path / "api.env"
    env_file.write_text(
        "GEMINI_API_KEY=file-key\nGEMINI_MODEL=file-model\n",
        encoding="utf-8",
    )

    api_key, model = load_gemini_credentials(env_file)
    assert api_key == "env-key"
    assert model == "custom-model"


def test_load_gemini_credentials_loads_from_file_when_unset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)

    env_file = tmp_path / "api.env"
    env_file.write_text(
        "GEMINI_API_KEY=from-file-key\nGEMINI_MODEL=custom-file-model\n",
        encoding="utf-8",
    )

    api_key, model = load_gemini_credentials(env_file)
    assert api_key == "from-file-key"
    assert model == "custom-file-model"


def test_get_gemini_model_raises_when_unset_and_no_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)

    empty_env = tmp_path / "empty.env"
    empty_env.write_text("", encoding="utf-8")

    with pytest.raises(ValueError, match="GEMINI_MODEL environment variable is not configured"):
        get_gemini_model(empty_env)

    assert get_gemini_model(empty_env, fallback_model="explicit-model") == "explicit-model"


def test_load_gemini_credentials_raises_when_api_key_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    empty_env = tmp_path / "empty.env"
    empty_env.write_text("", encoding="utf-8")
    with pytest.raises(
        ValueError, match=r"GEMINI_API_KEY environment variable is not configured or is empty"
    ):
        load_gemini_credentials(empty_env)


def test_get_gemini_api_key_resolution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    env_file = tmp_path / "api.env"
    env_file.write_text("GEMINI_API_KEY=my-resolved-key\n", encoding="utf-8")

    assert get_gemini_api_key(env_file) == "my-resolved-key"
