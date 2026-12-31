"""Local Python runner for Google Drive API discovery monitoring and Gemini Revision Advisor.

Orchestrates Google Drive API discovery monitoring, structural diffing, Gemini revision
advising, isolated state management, git worktree persistence to bot-state, GitHub Issue
synchronization via gh CLI, and Discord alert dispatching.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

# Ensure workspace root is in sys.path when invoked directly
WORKSPACE_ROOT: Path = Path(__file__).resolve().parent.parent
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from core_services.config import get_config_dir  # noqa: E402
from core_services.discord.discord_service import (  # noqa: E402
    DiscordNotificationError,
    DiscordNotifier,
    load_discord_webhook,
)
from core_services.gemini import (  # noqa: E402
    get_gemini_model,
    load_gemini_credentials,
)
from core_services.logger import logger  # noqa: E402
from scripts.gdrive_diff import compare_discovery_docs, format_markdown_diff  # noqa: E402
from scripts.gdrive_update_bot import fetch_discovery_data  # noqa: E402
from scripts.gemini_gdrive_advisor import (  # noqa: E402
    build_markdown_report,
    query_gemini,
    resolve_impact_level,
    scan_local_gdrive_usage,
)

DEFAULT_STATE_DIR: Path = Path.home() / ".local" / "state" / "core-services" / "gdrive-monitor"
MAX_PUSH_RETRIES: int = 3
PUSH_RETRY_DELAY: float = 3.0
SUBPROCESS_TIMEOUT: int = 60


def get_default_state_dir() -> Path:
    """Returns the default isolated state directory, honoring env var override."""
    env_dir: str | None = os.getenv("GDRIVE_MONITOR_STATE_DIR")
    if env_dir:
        return Path(env_dir).expanduser()
    return DEFAULT_STATE_DIR


def _resolve_git_executable() -> str | None:
    """Resolve the git binary path from PATH."""
    return shutil.which("git")


def _resolve_gh_executable() -> str | None:
    """Resolve the gh CLI binary path from PATH."""
    return shutil.which("gh")


def restore_state_from_git(
    repo_dir: Path,
    state_dir: Path,
    dry_run: bool = False,
) -> None:
    """Restores previous revision files from origin/bot-state into isolated state dir.

    Fetches origin/bot-state when possible and extracts gdrive-revision.json and
    drive-v3-discovery.json into both active and .previous.json copies in state_dir.
    """
    state_dir.mkdir(parents=True, exist_ok=True)
    logger.info(f"Restoring revision state into isolated directory: {state_dir}")

    git_bin: str | None = _resolve_git_executable()
    if git_bin is None:
        logger.warning("git CLI not found in PATH; skipping state restoration from bot-state.")
        return

    if not dry_run:
        try:
            subprocess.run(
                [git_bin, "fetch", "origin", "bot-state"],
                cwd=repo_dir,
                capture_output=True,
                check=False,
                timeout=SUBPROCESS_TIMEOUT,
            )
        except Exception as e:
            logger.warning(f"Could not fetch origin/bot-state: {e}")

    state_files: list[tuple[str, str]] = [
        (".github/api-revisions/gdrive-revision.json", "gdrive-revision.json"),
        (".github/api-revisions/drive-v3-discovery.json", "drive-v3-discovery.json"),
    ]

    for git_path, local_filename in state_files:
        try:
            res: subprocess.CompletedProcess[str] = subprocess.run(
                [git_bin, "show", f"origin/bot-state:{git_path}"],
                cwd=repo_dir,
                capture_output=True,
                text=True,
                check=False,
                timeout=SUBPROCESS_TIMEOUT,
            )
            if res.returncode == 0 and res.stdout.strip():
                target_current: Path = state_dir / local_filename
                prefix: str = local_filename.replace(".json", "")
                target_prev: Path = state_dir / f"{prefix}.previous.json"

                target_current.write_text(res.stdout, encoding="utf-8")
                target_prev.write_text(res.stdout, encoding="utf-8")
                logger.info(f"Restored {local_filename} from origin/bot-state")
            else:
                logger.info(f"No remote state found on origin/bot-state for {git_path}")
        except Exception as e:
            logger.warning(f"Failed to extract {git_path} from origin/bot-state: {e}")


def run_discovery_check(state_dir: Path) -> tuple[str, str | None, str]:
    """Runs Google Drive API discovery check against state files in state_dir.

    Returns:
        tuple of (result, previous_revision, current_revision)
        where result is one of 'ok', 'revision_changed', or 'error'.
    """
    state_file: Path = state_dir / "gdrive-revision.json"
    prev_state_file: Path = state_dir / "gdrive-revision.previous.json"
    disc_file: Path = state_dir / "drive-v3-discovery.json"
    prev_disc_file: Path = state_dir / "drive-v3-discovery.previous.json"

    prev_rev: str | None = None
    if state_file.exists():
        try:
            data: dict[str, Any] = json.loads(state_file.read_text(encoding="utf-8"))
            prev_rev = str(data.get("revision")) if data.get("revision") is not None else None
        except Exception as e:
            logger.warning(f"Could not parse state file: {e}")
            prev_rev = None

    logger.info(f"Previous recorded revision: {prev_rev or 'none'}")

    try:
        current_metadata, full_discovery = fetch_discovery_data()
        curr_rev: str = current_metadata["revision"]
        logger.info(f"Current fetched revision: {curr_rev}")
    except Exception as e:
        logger.error(f"Google Drive API discovery fetch failed: {e}")
        return ("error", prev_rev, "unknown")

    # Stage active state to previous and save current
    state_dir.mkdir(parents=True, exist_ok=True)
    if disc_file.exists():
        shutil.copyfile(disc_file, prev_disc_file)
    if state_file.exists():
        shutil.copyfile(state_file, prev_state_file)

    disc_file.write_text(json.dumps(full_discovery, indent=2), encoding="utf-8")
    state_file.write_text(json.dumps(current_metadata, indent=2), encoding="utf-8")

    if prev_rev is not None and curr_rev != prev_rev:
        logger.warning(f"Google Drive API revision changed: {prev_rev} -> {curr_rev}")
        return ("revision_changed", prev_rev, curr_rev)

    logger.success("No Google Drive API revision change detected.")
    return ("ok", prev_rev, curr_rev)


def run_gemini_advisor(
    repo_dir: Path,
    state_dir: Path,
    prev_rev: str | None,
    curr_rev: str,
) -> tuple[str, str, Path, str]:
    """Runs deterministic diff and Gemini Revision Advisor using isolated state files.

    Returns:
        tuple of (impact_level, summary, report_path, report_content)
    """
    disc_file: Path = state_dir / "drive-v3-discovery.json"
    prev_disc_file: Path = state_dir / "drive-v3-discovery.previous.json"

    diff_dict: dict[str, Any]
    if disc_file.exists() and prev_disc_file.exists():
        try:
            curr_doc: dict[str, Any] = json.loads(disc_file.read_text(encoding="utf-8"))
            prev_doc: dict[str, Any] = json.loads(prev_disc_file.read_text(encoding="utf-8"))
            diff_dict = dict(compare_discovery_docs(prev_doc, curr_doc))
        except Exception as e:
            logger.warning(f"Failed to compare discovery documents: {e}")
            diff_dict = {"impact_baseline": "LOW"}
    else:
        diff_dict = {
            "impact_baseline": "LOW",
            "methods_added": [],
            "methods_removed": [],
            "parameter_changes": [],
            "schemas_added": [],
            "schemas_removed": [],
            "schema_property_changes": [],
            "note": "Previous discovery document not available for structural diffing.",
        }

    diff_markdown: str = format_markdown_diff(diff_dict)
    baseline_impact: str = str(diff_dict.get("impact_baseline", "LOW"))
    local_methods: list[str] = scan_local_gdrive_usage()

    model_name: str = os.environ.get("GEMINI_MODEL") or "unknown"
    impact_level: str = baseline_impact
    summary: str = f"API revision updated to {curr_rev} (Baseline Impact: {baseline_impact})"
    analysis_status: str = "fallback_diff_only"
    risk_level: str = (
        "High" if baseline_impact == "HIGH" else ("Low" if baseline_impact == "MEDIUM" else "None")
    )
    ai_evaluation: str = f"""- **Monitored Methods Used in Repo**: `{", ".join(local_methods)}`
- **Potential Breaking Risk**: `{risk_level}`
- **Note**: Deterministic fallback used. Please review diff directly.

#### Developer Action Checklist
- [ ] Review Google Drive API official changelog.
- [ ] Run test suite: `pytest tests/test_gdrive*`.
- [ ] Verify existing methods against schema property modifications.
"""

    try:
        load_gemini_credentials()
        model_name = get_gemini_model()
        logger.info(f"Consulting Gemini ({model_name}) for semantic evaluation...")
        gemini_impact, gemini_summary, gemini_eval = query_gemini(
            diff_data=diff_dict,
            local_methods=local_methods,
            prev_rev=prev_rev or "none",
            curr_rev=curr_rev,
        )
        impact_level = resolve_impact_level(baseline_impact, gemini_impact)
        summary = gemini_summary
        ai_evaluation = gemini_eval
        analysis_status = "ok"
        logger.success(
            f"Gemini evaluation resolved impact: {impact_level} (Baseline: {baseline_impact})"
        )
    except Exception as e:
        logger.warning(f"Gemini enrichment failed: {e}. Preserving deterministic fallback.")

    report_content: str = build_markdown_report(
        prev_rev=prev_rev or "none",
        curr_rev=curr_rev,
        impact_level=impact_level,
        summary=summary,
        analysis_status=analysis_status,
        diff_markdown=diff_markdown,
        ai_evaluation=ai_evaluation,
        run_id="local",
        model_name=model_name,
    )

    report_path: Path = state_dir / "gdrive_revision_analysis.md"
    report_path.write_text(report_content, encoding="utf-8")

    # Also persist to repo reports/ if possible for inspection convenience
    repo_report: Path = repo_dir / "reports" / "gdrive_revision_analysis.md"
    with contextlib.suppress(Exception):
        repo_report.parent.mkdir(parents=True, exist_ok=True)
        repo_report.write_text(report_content, encoding="utf-8")

    logger.info(f"Generated analysis report: {report_path}")
    return impact_level, summary, report_path, report_content


def persist_state_to_bot_state(
    repo_dir: Path,
    state_dir: Path,
    dry_run: bool = False,
    max_retries: int = MAX_PUSH_RETRIES,
    retry_delay: float = PUSH_RETRY_DELAY,
) -> bool:
    """Persists updated state to bot-state branch via temporary git worktree.

    Never modifies or switches the active branch in repo_dir working tree.
    """
    if dry_run:
        logger.info(
            "[dry-run] Skipping temporary git worktree, local bot-state commit, and remote push."
        )
        return True

    git_bin: str | None = _resolve_git_executable()
    if git_bin is None:
        logger.error("git CLI not found in PATH; cannot persist state to bot-state.")
        return False

    logger.info("Persisting updated discovery state to bot-state via temporary git worktree...")

    temp_worktree_dir: Path = Path(tempfile.mkdtemp(prefix="gdrive-bot-state-worktree-"))

    try:
        with contextlib.suppress(Exception):
            subprocess.run(
                [git_bin, "fetch", "origin", "bot-state"],
                cwd=repo_dir,
                capture_output=True,
                check=False,
                timeout=SUBPROCESS_TIMEOUT,
            )

        has_origin: bool = (
            subprocess.run(
                [git_bin, "rev-parse", "--verify", "origin/bot-state"],
                cwd=repo_dir,
                capture_output=True,
                check=False,
                timeout=SUBPROCESS_TIMEOUT,
            ).returncode
            == 0
        )
        has_local: bool = (
            subprocess.run(
                [git_bin, "rev-parse", "--verify", "bot-state"],
                cwd=repo_dir,
                capture_output=True,
                check=False,
                timeout=SUBPROCESS_TIMEOUT,
            ).returncode
            == 0
        )

        worktree_created: bool = False
        if has_origin:
            add_res: subprocess.CompletedProcess[str] = subprocess.run(
                [
                    git_bin,
                    "worktree",
                    "add",
                    "-B",
                    "bot-state",
                    str(temp_worktree_dir),
                    "origin/bot-state",
                ],
                cwd=repo_dir,
                capture_output=True,
                text=True,
                check=False,
                timeout=SUBPROCESS_TIMEOUT,
            )
            worktree_created = add_res.returncode == 0
        elif has_local:
            add_res = subprocess.run(
                [git_bin, "worktree", "add", str(temp_worktree_dir), "bot-state"],
                cwd=repo_dir,
                capture_output=True,
                text=True,
                check=False,
                timeout=SUBPROCESS_TIMEOUT,
            )
            worktree_created = add_res.returncode == 0

        if not worktree_created:
            # Fallback to orphan branch worktree creation
            orphan_res: subprocess.CompletedProcess[str] = subprocess.run(
                [
                    git_bin,
                    "worktree",
                    "add",
                    "--orphan",
                    "-b",
                    "bot-state",
                    str(temp_worktree_dir),
                ],
                cwd=repo_dir,
                capture_output=True,
                text=True,
                check=False,
                timeout=SUBPROCESS_TIMEOUT,
            )
            if orphan_res.returncode != 0:
                # Secondary fallback: detached worktree and checkout orphan
                detach_res: subprocess.CompletedProcess[str] = subprocess.run(
                    [git_bin, "worktree", "add", "--detach", str(temp_worktree_dir)],
                    cwd=repo_dir,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=SUBPROCESS_TIMEOUT,
                )
                if detach_res.returncode != 0:
                    logger.error(f"Failed to create temporary worktree: {detach_res.stderr}")
                    return False
                subprocess.run(
                    [git_bin, "checkout", "--orphan", "bot-state"],
                    cwd=temp_worktree_dir,
                    capture_output=True,
                    check=False,
                    timeout=SUBPROCESS_TIMEOUT,
                )
                subprocess.run(
                    [git_bin, "rm", "-rf", "."],
                    cwd=temp_worktree_dir,
                    capture_output=True,
                    check=False,
                    timeout=SUBPROCESS_TIMEOUT,
                )

        # Ensure user identity is configured in temporary worktree
        user_check: subprocess.CompletedProcess[str] = subprocess.run(
            [git_bin, "config", "user.name"],
            cwd=temp_worktree_dir,
            capture_output=True,
            text=True,
            check=False,
            timeout=SUBPROCESS_TIMEOUT,
        )
        if not user_check.stdout.strip():
            subprocess.run(
                [git_bin, "config", "user.name", "core-services-monitor[bot]"],
                cwd=temp_worktree_dir,
                check=False,
                timeout=SUBPROCESS_TIMEOUT,
            )
            bot_email: str = "core-services-monitor[bot]@users.noreply.github.com"
            subprocess.run(
                [git_bin, "config", "user.email", bot_email],
                cwd=temp_worktree_dir,
                check=False,
                timeout=SUBPROCESS_TIMEOUT,
            )

        # Copy state files (excluding *.previous.json)
        dest_revisions_dir: Path = temp_worktree_dir / ".github" / "api-revisions"
        dest_revisions_dir.mkdir(parents=True, exist_ok=True)

        for src_name in ("gdrive-revision.json", "drive-v3-discovery.json"):
            src_file: Path = state_dir / src_name
            if src_file.exists():
                shutil.copyfile(src_file, dest_revisions_dir / src_name)

        subprocess.run(
            [git_bin, "add", ".github/api-revisions/"],
            cwd=temp_worktree_dir,
            check=True,
            timeout=SUBPROCESS_TIMEOUT,
        )

        diff_check: subprocess.CompletedProcess[bytes] = subprocess.run(
            [git_bin, "diff", "--cached", "--quiet"],
            cwd=temp_worktree_dir,
            check=False,
            timeout=SUBPROCESS_TIMEOUT,
        )
        if diff_check.returncode == 0:
            logger.info("No state changes to commit to bot-state.")
            return True

        commit_res: subprocess.CompletedProcess[str] = subprocess.run(
            [
                git_bin,
                "commit",
                "-m",
                "chore(monitor): update Google Drive API revision state [skip ci]",
            ],
            cwd=temp_worktree_dir,
            capture_output=True,
            text=True,
            check=False,
            timeout=SUBPROCESS_TIMEOUT,
        )
        if commit_res.returncode != 0:
            logger.error(f"Failed to commit in worktree: {commit_res.stderr}")
            return False

        # Retry loop for push to origin/bot-state
        for attempt in range(1, max_retries + 1):
            logger.info(f"Pushing state to origin bot-state (attempt {attempt}/{max_retries})...")
            push_res: subprocess.CompletedProcess[str] = subprocess.run(
                [git_bin, "push", "origin", "bot-state"],
                cwd=temp_worktree_dir,
                capture_output=True,
                text=True,
                check=False,
                timeout=SUBPROCESS_TIMEOUT,
            )
            if push_res.returncode == 0:
                logger.success("Successfully pushed state to origin bot-state.")
                return True

            logger.warning(
                f"Push attempt {attempt} failed: {push_res.stderr.strip()}. "
                f"Retrying in {retry_delay}s..."
            )
            if attempt < max_retries:
                time.sleep(retry_delay)
                subprocess.run(
                    [git_bin, "pull", "--rebase", "origin", "bot-state"],
                    cwd=temp_worktree_dir,
                    capture_output=True,
                    check=False,
                    timeout=SUBPROCESS_TIMEOUT,
                )

        logger.error(f"Failed to push state after {max_retries} attempts.")
        return False

    finally:
        subprocess.run(
            [git_bin, "worktree", "remove", "--force", str(temp_worktree_dir)],
            cwd=repo_dir,
            capture_output=True,
            check=False,
            timeout=SUBPROCESS_TIMEOUT,
        )
        shutil.rmtree(temp_worktree_dir, ignore_errors=True)
        subprocess.run(
            [git_bin, "worktree", "prune"],
            cwd=repo_dir,
            capture_output=True,
            check=False,
            timeout=SUBPROCESS_TIMEOUT,
        )


def sync_github_issue(
    repo_dir: Path,
    result: str,
    prev_rev: str | None,
    curr_rev: str,
    impact_level: str,
    report_content: str | None,
    dry_run: bool = False,
) -> str | None:
    """Opens or updates GitHub Issues via the gh CLI tool.

    Returns the HTML URL of the issue or None if gh is missing or execution fails.
    """
    gh_bin: str | None = _resolve_gh_executable()
    if gh_bin is None:
        logger.warning("gh CLI not found in PATH; skipping GitHub issue synchronization.")
        return None

    now_utc: str = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d %H:%M:%S UTC")

    if result == "revision_changed" or report_content is not None:
        title: str = f"📋 [{impact_level}] Google Drive API revision changed ({curr_rev})"
        body: str = (
            report_content
            if report_content
            else (
                f"Google Drive API revision changed from {prev_rev or 'unknown'} to {curr_rev}.\n\n"
                f"Local runner execution at {now_utc}."
            )
        )
        labels: list[str] = ["api-monitor", "needs-review", f"impact-{impact_level.lower()}"]

        list_cmd: list[str] = [
            gh_bin,
            "issue",
            "list",
            "--json",
            "number,title,labels",
            "--state",
            "open",
            "--label",
            "api-monitor",
        ]
        res: subprocess.CompletedProcess[str] = subprocess.run(
            list_cmd,
            cwd=repo_dir,
            capture_output=True,
            text=True,
            check=False,
            timeout=SUBPROCESS_TIMEOUT,
        )
        existing_issue: dict[str, Any] | None = None
        if res.returncode == 0 and res.stdout.strip():
            try:
                items: list[dict[str, Any]] = json.loads(res.stdout)
                for item in items:
                    label_names: list[str] = [lbl.get("name", "") for lbl in item.get("labels", [])]
                    if "bug" not in label_names and not item.get("pull_request"):
                        existing_issue = item
                        break
            except Exception as e:
                logger.warning(f"Could not parse gh issue list output: {e}")

        if existing_issue:
            issue_number: str = str(existing_issue["number"])
            if dry_run:
                logger.info(f"[dry-run] Would update issue #{issue_number} and add comment.")
                return f"https://github.com/dry-run/issues/{issue_number}"

            subprocess.run(
                [gh_bin, "issue", "edit", issue_number, "--title", title, "--body", body],
                cwd=repo_dir,
                capture_output=True,
                check=False,
                timeout=SUBPROCESS_TIMEOUT,
            )
            comment_text: str = (
                f"🔄 Updated on revision check (`{prev_rev or 'unknown'}` ➔ `{curr_rev}`, "
                f"impact: `{impact_level}`).\n🔗 Local runner execution at {now_utc}"
            )
            subprocess.run(
                [gh_bin, "issue", "comment", issue_number, "--body", comment_text],
                cwd=repo_dir,
                capture_output=True,
                check=False,
                timeout=SUBPROCESS_TIMEOUT,
            )
            view_res: subprocess.CompletedProcess[str] = subprocess.run(
                [gh_bin, "issue", "view", issue_number, "--json", "url", "--jq", ".url"],
                cwd=repo_dir,
                capture_output=True,
                text=True,
                check=False,
                timeout=SUBPROCESS_TIMEOUT,
            )
            return view_res.stdout.strip() if view_res.returncode == 0 else None

        if dry_run:
            logger.info(f"[dry-run] Would create issue: {title}")
            return "https://github.com/dry-run/issues/new"

        create_cmd: list[str] = [gh_bin, "issue", "create", "--title", title, "--body", body]
        for lbl in labels:
            create_cmd.extend(["--label", lbl])

        create_res: subprocess.CompletedProcess[str] = subprocess.run(
            create_cmd,
            cwd=repo_dir,
            capture_output=True,
            text=True,
            check=False,
            timeout=SUBPROCESS_TIMEOUT,
        )
        if create_res.returncode != 0:
            err_msg: str = create_res.stderr.strip()
            logger.warning(f"Failed to create issue with labels: {err_msg}. Retrying without.")
            create_res = subprocess.run(
                [gh_bin, "issue", "create", "--title", title, "--body", body],
                cwd=repo_dir,
                capture_output=True,
                text=True,
                check=False,
                timeout=SUBPROCESS_TIMEOUT,
            )

        if create_res.returncode == 0 and create_res.stdout.strip():
            issue_url: str = create_res.stdout.strip()
            logger.success(f"Created GitHub Issue: {issue_url}")
            return issue_url
        return None

    if result == "error":
        title = "🚨 Google Drive API monitor failed (network/parse error)"
        body = (
            "The automated Google Drive API monitor failed due to a **network or parse error**.\n\n"
            f"Local runner execution at {now_utc}."
        )

        res = subprocess.run(
            [
                gh_bin,
                "issue",
                "list",
                "--json",
                "number,title,labels",
                "--state",
                "open",
                "--label",
                "api-monitor",
            ],
            cwd=repo_dir,
            capture_output=True,
            text=True,
            check=False,
            timeout=SUBPROCESS_TIMEOUT,
        )
        existing_bug: dict[str, Any] | None = None
        if res.returncode == 0:
            with contextlib.suppress(Exception):
                bug_items: list[dict[str, Any]] = json.loads(res.stdout)
                for item in bug_items:
                    label_names = [lbl.get("name", "") for lbl in item.get("labels", [])]
                    if "bug" in label_names and not item.get("pull_request"):
                        existing_bug = item
                        break

        if existing_bug:
            bug_number: str = str(existing_bug["number"])
            if dry_run:
                logger.info(f"[dry-run] Would comment on bug issue #{bug_number}.")
                return f"https://github.com/dry-run/issues/{bug_number}"

            comment_msg: str = (
                f"🚨 Monitor failed again due to network/parse error.\n"
                f"🔗 Local runner execution at {now_utc}"
            )
            subprocess.run(
                [gh_bin, "issue", "comment", bug_number, "--body", comment_msg],
                cwd=repo_dir,
                capture_output=True,
                check=False,
                timeout=SUBPROCESS_TIMEOUT,
            )
            view_res = subprocess.run(
                [gh_bin, "issue", "view", bug_number, "--json", "url", "--jq", ".url"],
                cwd=repo_dir,
                capture_output=True,
                text=True,
                check=False,
                timeout=SUBPROCESS_TIMEOUT,
            )
            return view_res.stdout.strip() if view_res.returncode == 0 else None

        if dry_run:
            logger.info(f"[dry-run] Would create bug issue: {title}")
            return "https://github.com/dry-run/issues/new-bug"

        create_bug_res: subprocess.CompletedProcess[str] = subprocess.run(
            [
                gh_bin,
                "issue",
                "create",
                "--title",
                title,
                "--body",
                body,
                "--label",
                "api-monitor",
                "--label",
                "bug",
            ],
            cwd=repo_dir,
            capture_output=True,
            text=True,
            check=False,
            timeout=SUBPROCESS_TIMEOUT,
        )
        if create_bug_res.returncode != 0:
            create_bug_res = subprocess.run(
                [
                    gh_bin,
                    "issue",
                    "create",
                    "--title",
                    title,
                    "--body",
                    f"Monitor failed. Local runner execution at {now_utc}.",
                ],
                cwd=repo_dir,
                capture_output=True,
                text=True,
                check=False,
                timeout=SUBPROCESS_TIMEOUT,
            )

        if create_bug_res.returncode == 0 and create_bug_res.stdout.strip():
            bug_url: str = create_bug_res.stdout.strip()
            logger.success(f"Created GitHub Bug Issue: {bug_url}")
            return bug_url
        return None

    return None


def send_discord_alert(
    result: str,
    force_advisor: bool,
    impact_level: str,
    summary: str,
    issue_url: str | None,
    dry_run: bool = False,
) -> None:
    """Dispatches operational alert via core_services.discord.

    Always attempts notification at end of execution without crashing on failure.
    """
    webhook_url: str | None = load_discord_webhook()
    valid_prefix: tuple[str, ...] = (
        "https://discord.com/api/webhooks/",
        "https://discordapp.com/api/webhooks/",
    )
    if not webhook_url or not any(webhook_url.startswith(p) for p in valid_prefix):
        logger.warning(
            "INFRA_ALERTS_DISCORD_WEBHOOK not set or invalid in "
            f"{get_config_dir()}/credentials/discord/discord.env; skipping Discord notification."
        )
        return

    run_url: str = os.getenv("GITHUB_RUN_URL") or "Local Runner Execution"

    if result == "error":
        issue_part: str = f" | 📋 Issue: {issue_url}" if issue_url else ""
        msg: str = (
            f"🚨 **Google Drive API Monitor**: Execution failed (network/parse error)."
            f"{issue_part} | 🔗 {run_url}"
        )
    elif result == "revision_changed" or force_advisor:
        issue_part = f" | 📋 Issue: {issue_url}" if issue_url else ""
        msg = (
            f"📋 **Google Drive API Monitor**: API Changes detected | "
            f"[Impact: {impact_level}]: {summary}{issue_part} | 🔗 {run_url}"
        )
    elif result == "ok":
        msg = f"✅ **Google Drive API Monitor**: No API changes detected. | 🔗 {run_url}"
    else:
        issue_part = f" | 📋 Issue: {issue_url}" if issue_url else ""
        msg = (
            f"🚨 **Google Drive API Monitor**: Execution failed (network/parse error)."
            f"{issue_part} | 🔗 {run_url}"
        )

    if dry_run:
        logger.info(f"[dry-run] Discord notification preview:\n{msg}")
        return

    try:
        with DiscordNotifier(webhook_url=webhook_url) as notifier:
            notifier.send_message(content=msg)
        logger.success("Discord notification sent successfully.")
    except DiscordNotificationError as e:
        logger.warning(f"Discord notification error: {e}")
    except Exception as e:
        logger.warning(f"Unexpected error while sending Discord notification: {e}")


def resolve_log_file(cli_arg: Path | str | None = None) -> Path | None:
    """Resolves the log file path from CLI argument or GDRIVE_LOG_FILE env var.

    Returns None if unset or empty string. Expands user tilde (~).
    """
    if cli_arg is not None:
        trimmed: str = str(cli_arg).strip()
        if not trimmed:
            return None
        return Path(trimmed).expanduser()

    env_log: str | None = os.getenv("GDRIVE_LOG_FILE")
    if env_log and env_log.strip():
        return Path(env_log.strip()).expanduser()
    return None


def get_default_log_file() -> Path | None:
    """Returns optional Markdown log file path from GDRIVE_LOG_FILE env var."""
    return resolve_log_file(None)


def append_markdown_log(
    log_file: Path | None,
    result: str,
    force_advisor: bool,
    prev_rev: str | None,
    curr_rev: str,
    impact_level: str,
    summary: str,
    report_content: str | None,
    dry_run: bool = False,
) -> None:
    """Prepends an execution record to a Markdown log file under the main header.

    If log_file is None, does nothing. When dry_run is True, logs the target path
    and skips writing.
    """
    if log_file is None:
        return

    if dry_run:
        logger.info(f"[dry-run] Would append execution log to: {log_file}")
        return

    now_utc: str = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d %H:%M:%S UTC")

    status_label: str
    lines: list[str]

    if result == "error":
        status_label = "ERROR"
        lines = [
            f"## {now_utc} — `{status_label}`",
            "",
            f"- **Status**: `{status_label}`",
            f"- **Summary**: {summary}",
        ]
        if curr_rev != "unknown" or prev_rev is not None:
            lines.append(f"- **Revision**: `{prev_rev or 'none'} -> {curr_rev}`")
    elif result == "revision_changed" or force_advisor:
        status_label = "REVISION_CHANGED" if result == "revision_changed" else "FORCED_ADVISOR"
        lines = [
            f"## {now_utc} — `{status_label}`",
            "",
            f"- **Status**: `{status_label}`",
            f"- **Revision**: `{prev_rev or 'none'} -> {curr_rev}`",
            f"- **Impact Level**: `{impact_level}`",
            f"- **Summary**: {summary}",
        ]
        if report_content:
            lines.extend(
                [
                    "",
                    "<details>",
                    "<summary>Full Gemini Revision Analysis Report</summary>",
                    "",
                    report_content.strip(),
                    "",
                    "</details>",
                ]
            )
    else:
        # result == "ok" and not force_advisor
        status_label = "OK"
        lines = [
            f"## {now_utc} — `{status_label}`",
            "",
            f"- **Status**: `{status_label}`",
            f"- **Current Revision**: `{curr_rev}`",
            "- **Details**: No API changes detected.",
        ]

    lines.extend(["", "---"])
    entry: str = "\n".join(lines)
    header: str = "# Google Drive API Monitor Logs\n\n"

    try:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        if not log_file.exists():
            log_file.write_text(f"{header}{entry}\n", encoding="utf-8")
        else:
            existing: str = log_file.read_text(encoding="utf-8")
            marker: str = "# Google Drive API Monitor Logs\n"
            if existing.startswith(marker):
                rest: str = existing[len(marker) :].lstrip("\n")
                updated: str = f"{header}{entry}\n\n{rest}" if rest else f"{header}{entry}\n"
            else:
                rest = existing.lstrip("\n")
                updated = f"{header}{entry}\n\n{rest}" if rest else f"{header}{entry}\n"
            log_file.write_text(updated, encoding="utf-8")
        logger.info(f"Updated Markdown log file: {log_file}")
    except Exception as e:
        logger.warning(f"Failed to write Markdown log file ({log_file}): {e}")


def main() -> int:
    """CLI entry point for running the Google Drive monitor locally."""
    parser: argparse.ArgumentParser = argparse.ArgumentParser(
        description=(
            "Local runner for Google Drive API discovery monitoring and Gemini Revision Advisor."
        )
    )
    parser.add_argument(
        "--force-advisor",
        action="store_true",
        help="Force Gemini Revision Advisor execution even without revision change.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulate execution without modifying origin/bot-state, GitHub Issues, or Discord.",
    )
    parser.add_argument(
        "--state-dir",
        type=Path,
        default=None,
        help="Isolated directory for state and discovery artifacts.",
    )
    parser.add_argument(
        "--repo-dir",
        type=Path,
        default=WORKSPACE_ROOT,
        help="Root path of the repository.",
    )
    parser.add_argument(
        "--log-file",
        type=Path,
        default=None,
        help="Optional path to Markdown log file for recording run summaries.",
    )

    args: argparse.Namespace = parser.parse_args()

    repo_dir: Path = args.repo_dir.resolve()
    state_dir: Path = (
        args.state_dir.resolve() if args.state_dir else get_default_state_dir().resolve()
    )
    dry_run: bool = bool(args.dry_run)
    force_advisor: bool = bool(args.force_advisor)
    log_file: Path | None = resolve_log_file(args.log_file)

    logger.section("Google Drive API Local Monitor")
    logger.info(f"Repository Root: {repo_dir}")
    logger.info(f"State Directory: {state_dir}")
    logger.info(f"Log File: {log_file or 'disabled'}")
    logger.info(f"Dry Run: {dry_run} | Force Advisor: {force_advisor}")

    # 1. Restore state from bot-state
    restore_state_from_git(repo_dir=repo_dir, state_dir=state_dir, dry_run=dry_run)

    # 2. Run GDrive discovery check
    result, prev_rev, curr_rev = run_discovery_check(state_dir=state_dir)

    if result == "error":
        logger.error("Discovery check failed.")
        issue_url: str | None = sync_github_issue(
            repo_dir=repo_dir,
            result="error",
            prev_rev=prev_rev,
            curr_rev=curr_rev,
            impact_level="HIGH",
            report_content=None,
            dry_run=dry_run,
        )
        send_discord_alert(
            result="error",
            force_advisor=force_advisor,
            impact_level="HIGH",
            summary="Discovery check failed",
            issue_url=issue_url,
            dry_run=dry_run,
        )
        append_markdown_log(
            log_file=log_file,
            result="error",
            force_advisor=force_advisor,
            prev_rev=prev_rev,
            curr_rev=curr_rev,
            impact_level="HIGH",
            summary="Discovery check failed",
            report_content=None,
            dry_run=dry_run,
        )
        return 1

    # 3. Gemini Revision Advisor
    impact_level: str = "LOW"
    summary: str = "No API revision change detected."
    report_content: str | None = None

    if result == "revision_changed" or force_advisor:
        logger.section("Running Gemini Revision Advisor")
        impact_level, summary, _, report_content = run_gemini_advisor(
            repo_dir=repo_dir,
            state_dir=state_dir,
            prev_rev=prev_rev,
            curr_rev=curr_rev,
        )

    # 4. Persist updated state to bot-state via temporary git worktree
    persist_success: bool = persist_state_to_bot_state(
        repo_dir=repo_dir,
        state_dir=state_dir,
        dry_run=dry_run,
    )
    if not persist_success:
        logger.error("State persistence to bot-state failed.")
        send_discord_alert(
            result="error",
            force_advisor=force_advisor,
            impact_level="HIGH",
            summary="State persistence to bot-state failed",
            issue_url=None,
            dry_run=dry_run,
        )
        append_markdown_log(
            log_file=log_file,
            result="error",
            force_advisor=force_advisor,
            prev_rev=prev_rev,
            curr_rev=curr_rev,
            impact_level="HIGH",
            summary="State persistence to bot-state failed",
            report_content=None,
            dry_run=dry_run,
        )
        return 1

    # 5. Open or update GitHub Issue
    issue_url = None
    if result == "revision_changed" or force_advisor:
        issue_url = sync_github_issue(
            repo_dir=repo_dir,
            result=result,
            prev_rev=prev_rev,
            curr_rev=curr_rev,
            impact_level=impact_level,
            report_content=report_content,
            dry_run=dry_run,
        )

    # 6. Send Discord Notification
    send_discord_alert(
        result=result,
        force_advisor=force_advisor,
        impact_level=impact_level,
        summary=summary,
        issue_url=issue_url,
        dry_run=dry_run,
    )

    # 7. Record Markdown execution log
    append_markdown_log(
        log_file=log_file,
        result=result,
        force_advisor=force_advisor,
        prev_rev=prev_rev,
        curr_rev=curr_rev,
        impact_level=impact_level,
        summary=summary,
        report_content=report_content,
        dry_run=dry_run,
    )

    logger.success("Google Drive API Local Monitor execution completed successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
