"""Unit tests for scripts/run_gdrive_monitor_local.py."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from core_services.discord.discord_service import DiscordNotificationError
from scripts.run_gdrive_monitor_local import (
    DEFAULT_STATE_DIR,
    append_markdown_log,
    get_default_log_file,
    get_default_state_dir,
    main,
    persist_state_to_bot_state,
    resolve_log_file,
    restore_state_from_git,
    run_discovery_check,
    run_gemini_advisor,
    send_discord_alert,
    sync_github_issue,
)

MOCK_METADATA: dict[str, str] = {
    "name": "drive",
    "version": "v3",
    "revision": "20261114",
    "title": "Google Drive API",
}

MOCK_FULL_DISCOVERY: dict[str, Any] = {
    "name": "drive",
    "version": "v3",
    "revision": "20261114",
    "title": "Google Drive API",
    "resources": {},
}


# ---------------------------------------------------------------------------
# get_default_state_dir
# ---------------------------------------------------------------------------


def test_get_default_state_dir_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GDRIVE_MONITOR_STATE_DIR", raising=False)
    assert get_default_state_dir() == DEFAULT_STATE_DIR


def test_get_default_state_dir_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    custom: Path = tmp_path / "custom-state"
    monkeypatch.setenv("GDRIVE_MONITOR_STATE_DIR", str(custom))
    assert get_default_state_dir() == custom


# ---------------------------------------------------------------------------
# restore_state_from_git
# ---------------------------------------------------------------------------


@patch("scripts.run_gdrive_monitor_local.subprocess.run")
def test_restore_state_from_git_success(
    mock_run: MagicMock,
    tmp_path: Path,
) -> None:
    repo_dir: Path = tmp_path / "repo"
    state_dir: Path = tmp_path / "state"

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        bin_name: str = Path(cmd[0]).name
        if bin_name == "git" and cmd[1] == "fetch":
            return subprocess.CompletedProcess(cmd, 0, stdout="")
        if bin_name == "git" and cmd[1] == "show":
            content: str = json.dumps({"revision": "20261101"})
            return subprocess.CompletedProcess(cmd, 0, stdout=content)
        return subprocess.CompletedProcess(cmd, 0, stdout="")

    mock_run.side_effect = fake_run

    restore_state_from_git(repo_dir=repo_dir, state_dir=state_dir, dry_run=False)

    rev_file: Path = state_dir / "gdrive-revision.json"
    prev_rev_file: Path = state_dir / "gdrive-revision.previous.json"
    disc_file: Path = state_dir / "drive-v3-discovery.json"
    prev_disc_file: Path = state_dir / "drive-v3-discovery.previous.json"

    assert rev_file.exists()
    assert prev_rev_file.exists()
    assert disc_file.exists()
    assert prev_disc_file.exists()
    assert json.loads(rev_file.read_text(encoding="utf-8"))["revision"] == "20261101"


@patch("scripts.run_gdrive_monitor_local.subprocess.run")
def test_restore_state_from_git_dry_run_skips_fetch(
    mock_run: MagicMock,
    tmp_path: Path,
) -> None:
    repo_dir: Path = tmp_path / "repo"
    state_dir: Path = tmp_path / "state"

    mock_run.return_value = subprocess.CompletedProcess(["git"], 1, stdout="", stderr="not found")

    restore_state_from_git(repo_dir=repo_dir, state_dir=state_dir, dry_run=True)

    # Check that git fetch was NOT called
    for call_args in mock_run.call_args_list:
        cmd: list[str] = call_args[0][0]
        assert "fetch" not in cmd


@patch("scripts.run_gdrive_monitor_local.shutil.which", return_value=None)
def test_restore_state_from_git_missing_git(_mock_which: MagicMock, tmp_path: Path) -> None:
    state_dir: Path = tmp_path / "state"
    restore_state_from_git(repo_dir=tmp_path, state_dir=state_dir)
    assert not (state_dir / "gdrive-revision.json").exists()


# ---------------------------------------------------------------------------
# run_discovery_check
# ---------------------------------------------------------------------------


@patch("scripts.run_gdrive_monitor_local.fetch_discovery_data")
def test_run_discovery_check_first_run_ok(
    mock_fetch: MagicMock,
    tmp_path: Path,
) -> None:
    mock_fetch.return_value = (MOCK_METADATA, MOCK_FULL_DISCOVERY)
    state_dir: Path = tmp_path / "state"

    result, prev_rev, curr_rev = run_discovery_check(state_dir=state_dir)

    assert result == "ok"
    assert prev_rev is None
    assert curr_rev == "20261114"
    assert (state_dir / "gdrive-revision.json").exists()
    assert (state_dir / "drive-v3-discovery.json").exists()


@patch("scripts.run_gdrive_monitor_local.fetch_discovery_data")
def test_run_discovery_check_same_revision_ok(
    mock_fetch: MagicMock,
    tmp_path: Path,
) -> None:
    mock_fetch.return_value = (MOCK_METADATA, MOCK_FULL_DISCOVERY)
    state_dir: Path = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "gdrive-revision.json").write_text(json.dumps(MOCK_METADATA), encoding="utf-8")

    result, prev_rev, curr_rev = run_discovery_check(state_dir=state_dir)

    assert result == "ok"
    assert prev_rev == "20261114"
    assert curr_rev == "20261114"


@patch("scripts.run_gdrive_monitor_local.fetch_discovery_data")
def test_run_discovery_check_revision_changed(
    mock_fetch: MagicMock,
    tmp_path: Path,
) -> None:
    old_metadata: dict[str, str] = {**MOCK_METADATA, "revision": "20260101"}
    new_metadata: dict[str, str] = {**MOCK_METADATA, "revision": "20261114"}
    mock_fetch.return_value = (new_metadata, MOCK_FULL_DISCOVERY)

    state_dir: Path = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "gdrive-revision.json").write_text(json.dumps(old_metadata), encoding="utf-8")

    result, prev_rev, curr_rev = run_discovery_check(state_dir=state_dir)

    assert result == "revision_changed"
    assert prev_rev == "20260101"
    assert curr_rev == "20261114"
    assert (state_dir / "gdrive-revision.previous.json").exists()


@patch("scripts.run_gdrive_monitor_local.fetch_discovery_data")
def test_run_discovery_check_fetch_error(
    mock_fetch: MagicMock,
    tmp_path: Path,
) -> None:
    mock_fetch.side_effect = RuntimeError("network down")
    state_dir: Path = tmp_path / "state"

    result, prev_rev, curr_rev = run_discovery_check(state_dir=state_dir)

    assert result == "error"
    assert prev_rev is None
    assert curr_rev == "unknown"


# ---------------------------------------------------------------------------
# run_gemini_advisor
# ---------------------------------------------------------------------------


@patch("scripts.run_gdrive_monitor_local.query_gemini")
def test_run_gemini_advisor_success(
    mock_query: MagicMock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    mock_query.return_value = (
        "MEDIUM",
        "Added optional query param",
        "Analysis: low risk.",
    )

    repo_dir: Path = tmp_path / "repo"
    state_dir: Path = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)

    disc_file: Path = state_dir / "drive-v3-discovery.json"
    prev_disc_file: Path = state_dir / "drive-v3-discovery.previous.json"
    disc_file.write_text(json.dumps(MOCK_FULL_DISCOVERY), encoding="utf-8")
    prev_disc_file.write_text(json.dumps(MOCK_FULL_DISCOVERY), encoding="utf-8")

    impact, summary, report_path, content = run_gemini_advisor(
        repo_dir=repo_dir,
        state_dir=state_dir,
        prev_rev="20260101",
        curr_rev="20261114",
    )

    assert impact == "MEDIUM"
    assert summary == "Added optional query param"
    assert report_path.exists()
    assert "Google Drive API Revision Changed: `20260101` ➔ `20261114`" in content
    assert (repo_dir / "reports" / "gdrive_revision_analysis.md").exists()


@patch("scripts.run_gdrive_monitor_local.query_gemini")
def test_run_gemini_advisor_gemini_failure_fallback(
    mock_query: MagicMock,
    tmp_path: Path,
) -> None:
    mock_query.side_effect = RuntimeError("API key invalid")

    repo_dir: Path = tmp_path / "repo"
    state_dir: Path = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)

    impact, summary, report_path, content = run_gemini_advisor(
        repo_dir=repo_dir,
        state_dir=state_dir,
        prev_rev="20260101",
        curr_rev="20261114",
    )

    assert impact == "LOW"
    assert "Baseline Impact: LOW" in summary
    assert "Fallback (Deterministic Diff Only)" in content
    assert report_path.exists()


# ---------------------------------------------------------------------------
# persist_state_to_bot_state
# ---------------------------------------------------------------------------


@patch("scripts.run_gdrive_monitor_local.subprocess.run")
def test_persist_state_to_bot_state_no_diff(
    mock_run: MagicMock,
    tmp_path: Path,
) -> None:
    repo_dir: Path = tmp_path / "repo"
    state_dir: Path = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[Any]:
        if "rev-parse" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="hash")
        if "worktree" in cmd and "add" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="")
        if "diff" in cmd and "--cached" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=b"")  # no diff
        return subprocess.CompletedProcess(cmd, 0, stdout="")

    mock_run.side_effect = fake_run

    result: bool = persist_state_to_bot_state(
        repo_dir=repo_dir,
        state_dir=state_dir,
        dry_run=False,
    )

    assert result is True


@patch("scripts.run_gdrive_monitor_local.subprocess.run")
def test_persist_state_to_bot_state_commits_and_pushes(
    mock_run: MagicMock,
    tmp_path: Path,
) -> None:
    repo_dir: Path = tmp_path / "repo"
    state_dir: Path = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "gdrive-revision.json").write_text("{}", encoding="utf-8")

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[Any]:
        if "rev-parse" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="hash")
        if "worktree" in cmd and "add" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="")
        if "diff" in cmd and "--cached" in cmd:
            return subprocess.CompletedProcess(cmd, 1, stdout=b"diff")  # has diff
        if "commit" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="[bot-state hash] commit")
        if "push" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="Everything up-to-date")
        return subprocess.CompletedProcess(cmd, 0, stdout="")

    mock_run.side_effect = fake_run

    result: bool = persist_state_to_bot_state(
        repo_dir=repo_dir,
        state_dir=state_dir,
        dry_run=False,
    )

    assert result is True


@patch("scripts.run_gdrive_monitor_local.subprocess.run")
def test_persist_state_to_bot_state_dry_run_skips_git_mutations(
    mock_run: MagicMock,
    tmp_path: Path,
) -> None:
    repo_dir: Path = tmp_path / "repo"
    state_dir: Path = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "gdrive-revision.json").write_text("{}", encoding="utf-8")

    result: bool = persist_state_to_bot_state(
        repo_dir=repo_dir,
        state_dir=state_dir,
        dry_run=True,
    )

    assert result is True
    mock_run.assert_not_called()


def test_run_gemini_advisor_missing_credentials_falls_back(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies run_gemini_advisor falls back cleanly when Gemini credentials are unset."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.setenv("GEMINI_ENV_PATH", str(tmp_path / "missing.env"))

    state_dir: Path = tmp_path / "state"
    state_dir.mkdir(parents=True, exist_ok=True)
    impact, summary, report_path, report_content = run_gemini_advisor(
        repo_dir=tmp_path,
        state_dir=state_dir,
        prev_rev="100",
        curr_rev="101",
    )

    assert impact == "LOW"
    assert "101" in summary
    assert report_path.is_file()
    assert "Fallback (Deterministic Diff Only)" in report_content


@patch("scripts.run_gdrive_monitor_local.shutil.which", return_value=None)
def test_persist_state_to_bot_state_missing_git(_mock_which: MagicMock, tmp_path: Path) -> None:
    assert persist_state_to_bot_state(repo_dir=tmp_path, state_dir=tmp_path) is False


# ---------------------------------------------------------------------------
# sync_github_issue
# ---------------------------------------------------------------------------


def test_sync_github_issue_missing_gh(tmp_path: Path) -> None:
    with patch("scripts.run_gdrive_monitor_local.shutil.which", return_value=None):
        url: str | None = sync_github_issue(
            repo_dir=tmp_path,
            result="revision_changed",
            prev_rev="100",
            curr_rev="101",
            impact_level="LOW",
            report_content="Report",
            dry_run=False,
        )
        assert url is None


@patch("scripts.run_gdrive_monitor_local.shutil.which", return_value="/usr/bin/gh")
@patch("scripts.run_gdrive_monitor_local.subprocess.run")
def test_sync_github_issue_create_new(
    mock_run: MagicMock,
    _mock_which: MagicMock,
    tmp_path: Path,
) -> None:
    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if "issue" in cmd and "list" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="[]")
        if "issue" in cmd and "create" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="https://github.com/repo/issues/42\n")
        return subprocess.CompletedProcess(cmd, 0, stdout="")

    mock_run.side_effect = fake_run

    url: str | None = sync_github_issue(
        repo_dir=tmp_path,
        result="revision_changed",
        prev_rev="100",
        curr_rev="101",
        impact_level="LOW",
        report_content="Report",
        dry_run=False,
    )

    assert url == "https://github.com/repo/issues/42"


@patch("scripts.run_gdrive_monitor_local.shutil.which", return_value="/usr/bin/gh")
@patch("scripts.run_gdrive_monitor_local.subprocess.run")
def test_sync_github_issue_update_existing(
    mock_run: MagicMock,
    _mock_which: MagicMock,
    tmp_path: Path,
) -> None:
    existing: list[dict[str, Any]] = [
        {"number": 15, "title": "Old title", "labels": [{"name": "api-monitor"}]}
    ]

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if "issue" in cmd and "list" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(existing))
        if "issue" in cmd and "view" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="https://github.com/repo/issues/15\n")
        return subprocess.CompletedProcess(cmd, 0, stdout="")

    mock_run.side_effect = fake_run

    url: str | None = sync_github_issue(
        repo_dir=tmp_path,
        result="revision_changed",
        prev_rev="100",
        curr_rev="101",
        impact_level="LOW",
        report_content="Report",
        dry_run=False,
    )

    assert url == "https://github.com/repo/issues/15"


@patch("scripts.run_gdrive_monitor_local.shutil.which", return_value="/usr/bin/gh")
@patch("scripts.run_gdrive_monitor_local.subprocess.run")
def test_sync_github_issue_error_creates_bug(
    mock_run: MagicMock,
    _mock_which: MagicMock,
    tmp_path: Path,
) -> None:
    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if "issue" in cmd and "list" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="[]")
        if "issue" in cmd and "create" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="https://github.com/repo/issues/99\n")
        return subprocess.CompletedProcess(cmd, 0, stdout="")

    mock_run.side_effect = fake_run

    url: str | None = sync_github_issue(
        repo_dir=tmp_path,
        result="error",
        prev_rev=None,
        curr_rev="unknown",
        impact_level="HIGH",
        report_content=None,
        dry_run=False,
    )

    assert url == "https://github.com/repo/issues/99"


# ---------------------------------------------------------------------------
# send_discord_alert
# ---------------------------------------------------------------------------


@patch("scripts.run_gdrive_monitor_local.load_discord_webhook", return_value=None)
def test_send_discord_alert_missing_webhook(
    _mock_webhook: MagicMock,
) -> None:
    # Should safely return without raising
    send_discord_alert(
        result="ok",
        force_advisor=False,
        impact_level="LOW",
        summary="No changes",
        issue_url=None,
        dry_run=False,
    )


@patch(
    "scripts.run_gdrive_monitor_local.load_discord_webhook",
    return_value="https://discord.com/api/webhooks/123/xyz",
)
def test_send_discord_alert_dry_run(
    _mock_webhook: MagicMock,
) -> None:
    with patch("scripts.run_gdrive_monitor_local.DiscordNotifier") as mock_notifier:
        send_discord_alert(
            result="ok",
            force_advisor=False,
            impact_level="LOW",
            summary="No changes",
            issue_url=None,
            dry_run=True,
        )
        mock_notifier.assert_not_called()


@patch(
    "scripts.run_gdrive_monitor_local.load_discord_webhook",
    return_value="https://discord.com/api/webhooks/123/xyz",
)
def test_send_discord_alert_handles_error(
    _mock_webhook: MagicMock,
) -> None:
    with patch("scripts.run_gdrive_monitor_local.DiscordNotifier") as mock_notifier_cls:
        mock_instance = MagicMock()
        mock_instance.__enter__.return_value = mock_instance
        mock_instance.send_message.side_effect = DiscordNotificationError("network error")
        mock_notifier_cls.return_value = mock_instance

        # Should log warning and not raise
        send_discord_alert(
            result="revision_changed",
            force_advisor=False,
            impact_level="MEDIUM",
            summary="Schema modified",
            issue_url="https://github.com/repo/issues/1",
            dry_run=False,
        )


@patch(
    "scripts.run_gdrive_monitor_local.load_discord_webhook",
    return_value="https://discord.com/api/webhooks/123/xyz",
)
def test_send_discord_alert_error_takes_precedence_over_force_advisor(
    _mock_webhook: MagicMock,
) -> None:
    """Verifies error alerts are not misrouted as API change alerts when force_advisor=True."""
    with patch("scripts.run_gdrive_monitor_local.DiscordNotifier") as mock_notifier_cls:
        mock_instance = MagicMock()
        mock_instance.__enter__.return_value = mock_instance
        mock_notifier_cls.return_value = mock_instance

        send_discord_alert(
            result="error",
            force_advisor=True,
            impact_level="HIGH",
            summary="Discovery check failed",
            issue_url=None,
            dry_run=False,
        )

    sent_content: str = mock_instance.send_message.call_args.kwargs["content"]
    assert "Execution failed" in sent_content
    assert "API Changes detected" not in sent_content


# ---------------------------------------------------------------------------
# main() integration
# ---------------------------------------------------------------------------


@patch("scripts.run_gdrive_monitor_local.send_discord_alert")
@patch("scripts.run_gdrive_monitor_local.persist_state_to_bot_state", return_value=True)
@patch("scripts.run_gdrive_monitor_local.run_discovery_check", return_value=("ok", "100", "100"))
@patch("scripts.run_gdrive_monitor_local.restore_state_from_git")
def test_main_ok_flow(
    _mock_restore: MagicMock,
    _mock_check: MagicMock,
    _mock_persist: MagicMock,
    mock_discord: MagicMock,
    tmp_path: Path,
) -> None:
    test_args: list[str] = [
        "run_gdrive_monitor_local.py",
        "--repo-dir",
        str(tmp_path),
        "--state-dir",
        str(tmp_path / "state"),
    ]
    with patch("sys.argv", test_args):
        code: int = main()

    assert code == 0
    mock_discord.assert_called_once()


@patch("scripts.run_gdrive_monitor_local.send_discord_alert")
@patch(
    "scripts.run_gdrive_monitor_local.run_discovery_check",
    return_value=("error", None, "unknown"),
)
@patch("scripts.run_gdrive_monitor_local.restore_state_from_git")
def test_main_discovery_failure(
    _mock_restore: MagicMock,
    _mock_check: MagicMock,
    mock_discord: MagicMock,
    tmp_path: Path,
) -> None:
    test_args: list[str] = [
        "run_gdrive_monitor_local.py",
        "--repo-dir",
        str(tmp_path),
        "--state-dir",
        str(tmp_path / "state"),
    ]
    with patch("sys.argv", test_args):
        code: int = main()

    assert code == 1
    mock_discord.assert_called_once()


# ---------------------------------------------------------------------------
# Markdown Logging (GDRIVE_LOG_FILE / --log-file)
# ---------------------------------------------------------------------------


def test_resolve_log_file_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GDRIVE_LOG_FILE", raising=False)
    assert resolve_log_file() is None

    monkeypatch.setenv("GDRIVE_LOG_FILE", "   ")
    assert resolve_log_file() is None

    monkeypatch.setenv("GDRIVE_LOG_FILE", "~/vault/logs.md")
    expected: Path = Path("~/vault/logs.md").expanduser()
    assert resolve_log_file() == expected


def test_resolve_log_file_cli_argument(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GDRIVE_LOG_FILE", "~/vault/env-log.md")
    custom: Path = tmp_path / "custom.md"

    # CLI arg takes precedence over env var
    assert resolve_log_file(custom) == custom

    # Empty CLI arg disables logging
    assert resolve_log_file(Path("  ")) is None
    assert resolve_log_file("") is None


def test_get_default_log_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("GDRIVE_LOG_FILE", raising=False)
    assert get_default_log_file() is None

    monkeypatch.setenv("GDRIVE_LOG_FILE", "/tmp/monitor.md")
    assert get_default_log_file() == Path("/tmp/monitor.md")


def test_append_markdown_log_noop_when_none(tmp_path: Path) -> None:
    # Must not raise or create files when log_file is None
    append_markdown_log(
        log_file=None,
        result="ok",
        force_advisor=False,
        prev_rev="100",
        curr_rev="100",
        impact_level="LOW",
        summary="No change",
        report_content=None,
        dry_run=False,
    )
    assert list(tmp_path.iterdir()) == []


def test_append_markdown_log_dry_run_skips_write(tmp_path: Path) -> None:
    log_file: Path = tmp_path / "dry_run_log.md"
    append_markdown_log(
        log_file=log_file,
        result="ok",
        force_advisor=False,
        prev_rev="100",
        curr_rev="100",
        impact_level="LOW",
        summary="No change",
        report_content=None,
        dry_run=True,
    )
    assert not log_file.exists()


def test_append_markdown_log_creates_parent_directories(tmp_path: Path) -> None:
    log_file: Path = tmp_path / "nested" / "sub" / "run_log.md"
    assert not log_file.parent.exists()

    append_markdown_log(
        log_file=log_file,
        result="ok",
        force_advisor=False,
        prev_rev="100",
        curr_rev="100",
        impact_level="LOW",
        summary="No change",
        report_content=None,
        dry_run=False,
    )
    assert log_file.exists()
    content: str = log_file.read_text(encoding="utf-8")
    assert content.startswith("# Google Drive API Monitor Logs\n\n")


def test_append_markdown_log_ok_status(tmp_path: Path) -> None:
    log_file: Path = tmp_path / "log_ok.md"
    append_markdown_log(
        log_file=log_file,
        result="ok",
        force_advisor=False,
        prev_rev="20261114",
        curr_rev="20261114",
        impact_level="LOW",
        summary="No API revision change detected.",
        report_content=None,
        dry_run=False,
    )

    content: str = log_file.read_text(encoding="utf-8")
    assert "# Google Drive API Monitor Logs" in content
    assert "— `OK`" in content
    assert "- **Status**: `OK`" in content
    assert "- **Current Revision**: `20261114`" in content
    assert "- **Details**: No API changes detected." in content


def test_append_markdown_log_revision_changed_embeds_report(tmp_path: Path) -> None:
    log_file: Path = tmp_path / "log_changed.md"
    mock_report: str = (
        "## Executive Summary\nRevision updated with new methods.\n- Method: files().generateIds"
    )

    append_markdown_log(
        log_file=log_file,
        result="revision_changed",
        force_advisor=False,
        prev_rev="20260101",
        curr_rev="20261114",
        impact_level="MEDIUM",
        summary="Added optional query param",
        report_content=mock_report,
        dry_run=False,
    )

    content: str = log_file.read_text(encoding="utf-8")
    assert "# Google Drive API Monitor Logs" in content
    assert "— `REVISION_CHANGED`" in content
    assert "- **Status**: `REVISION_CHANGED`" in content
    assert "- **Revision**: `20260101 -> 20261114`" in content
    assert "- **Impact Level**: `MEDIUM`" in content
    assert "- **Summary**: Added optional query param" in content
    assert "<details>" in content
    assert "<summary>Full Gemini Revision Analysis Report</summary>" in content
    assert "files().generateIds" in content
    assert "</details>" in content


def test_append_markdown_log_forced_advisor(tmp_path: Path) -> None:
    log_file: Path = tmp_path / "log_forced.md"
    mock_report: str = "## Forced Advisor Report Content"

    append_markdown_log(
        log_file=log_file,
        result="ok",
        force_advisor=True,
        prev_rev="20261114",
        curr_rev="20261114",
        impact_level="LOW",
        summary="Forced check summary",
        report_content=mock_report,
        dry_run=False,
    )

    content: str = log_file.read_text(encoding="utf-8")
    assert "— `FORCED_ADVISOR`" in content
    assert "- **Status**: `FORCED_ADVISOR`" in content
    assert "- **Revision**: `20261114 -> 20261114`" in content
    assert "<details>" in content
    assert "Forced Advisor Report Content" in content


def test_append_markdown_log_error_status(tmp_path: Path) -> None:
    log_file: Path = tmp_path / "log_error.md"
    append_markdown_log(
        log_file=log_file,
        result="error",
        force_advisor=False,
        prev_rev="20261114",
        curr_rev="unknown",
        impact_level="HIGH",
        summary="Google Drive API discovery fetch failed: 503 Service Unavailable",
        report_content=None,
        dry_run=False,
    )

    content: str = log_file.read_text(encoding="utf-8")
    assert "— `ERROR`" in content
    assert "- **Status**: `ERROR`" in content
    assert "503 Service Unavailable" in content


def test_append_markdown_log_prepends_newest_entry(tmp_path: Path) -> None:
    log_file: Path = tmp_path / "multi_run.md"

    # First run
    append_markdown_log(
        log_file=log_file,
        result="ok",
        force_advisor=False,
        prev_rev="20261114",
        curr_rev="20261114",
        impact_level="LOW",
        summary="First run",
        report_content=None,
        dry_run=False,
    )

    # Second run
    append_markdown_log(
        log_file=log_file,
        result="revision_changed",
        force_advisor=False,
        prev_rev="20261114",
        curr_rev="20261201",
        impact_level="HIGH",
        summary="Second run breaking change",
        report_content="# Revision Report 2",
        dry_run=False,
    )

    content: str = log_file.read_text(encoding="utf-8")
    header_idx: int = content.find("# Google Drive API Monitor Logs")
    run2_idx: int = content.find("`REVISION_CHANGED`")
    run1_idx: int = content.find("`OK`")

    assert header_idx != -1
    assert run2_idx != -1
    assert run1_idx != -1
    # run2 must appear before run1 (prepended right under header)
    assert header_idx < run2_idx < run1_idx


@patch("scripts.run_gdrive_monitor_local.send_discord_alert")
@patch("scripts.run_gdrive_monitor_local.persist_state_to_bot_state", return_value=True)
@patch("scripts.run_gdrive_monitor_local.run_discovery_check", return_value=("ok", "100", "100"))
@patch("scripts.run_gdrive_monitor_local.restore_state_from_git")
def test_main_with_log_file_arg(
    _mock_restore: MagicMock,
    _mock_check: MagicMock,
    _mock_persist: MagicMock,
    _mock_discord: MagicMock,
    tmp_path: Path,
) -> None:
    log_path: Path = tmp_path / "main_run_log.md"
    test_args: list[str] = [
        "run_gdrive_monitor_local.py",
        "--repo-dir",
        str(tmp_path),
        "--state-dir",
        str(tmp_path / "state"),
        "--log-file",
        str(log_path),
    ]
    with patch("sys.argv", test_args):
        code: int = main()

    assert code == 0
    assert log_path.exists()
    content: str = log_path.read_text(encoding="utf-8")
    assert "# Google Drive API Monitor Logs" in content
    assert "— `OK`" in content


@patch("scripts.run_gdrive_monitor_local.send_discord_alert")
@patch(
    "scripts.run_gdrive_monitor_local.run_discovery_check",
    return_value=("error", None, "unknown"),
)
@patch("scripts.run_gdrive_monitor_local.restore_state_from_git")
def test_main_error_records_markdown_log(
    _mock_restore: MagicMock,
    _mock_check: MagicMock,
    _mock_discord: MagicMock,
    tmp_path: Path,
) -> None:
    log_path: Path = tmp_path / "main_error_log.md"
    test_args: list[str] = [
        "run_gdrive_monitor_local.py",
        "--repo-dir",
        str(tmp_path),
        "--state-dir",
        str(tmp_path / "state"),
        "--log-file",
        str(log_path),
    ]
    with patch("sys.argv", test_args):
        code: int = main()

    assert code == 1
    assert log_path.exists()
    content: str = log_path.read_text(encoding="utf-8")
    assert "# Google Drive API Monitor Logs" in content
    assert "— `ERROR`" in content
    assert "Discovery check failed" in content
