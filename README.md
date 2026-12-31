# core-services

![Python 3.14+](https://img.shields.io/badge/python-3.14+-3776AB?style=flat-square&logo=python&logoColor=white)
![Version](https://img.shields.io/badge/version-0.1.0-58a6ff?style=flat-square)
![CI](https://github.com/jopedro-labs/core-services/actions/workflows/ci.yml/badge.svg?branch=main)
![License](https://img.shields.io/badge/license-MIT-607D8B?style=flat-square)
<br />
![Linter](https://img.shields.io/badge/linter-Ruff-000000?style=flat-square&logo=ruff&logoColor=white)
![Type Check](https://img.shields.io/badge/types-mypy%20strict-2A6DB2?style=flat-square&logo=python&logoColor=white)
![Tests](https://img.shields.io/badge/tests-pytest-0A9EDC?style=flat-square&logo=pytest&logoColor=white)
![GNU Make](https://img.shields.io/badge/env-GNU%20Make-active?style=flat-square&logo=gnu-make&logoColor=white)
![Gemini AI](https://img.shields.io/badge/Gemini_AI-8E75B2?style=flat-square&logo=googlegemini&logoColor=white)
<br />
![Security](https://img.shields.io/badge/security-Bandit-D97706?style=flat-square&logo=python&logoColor=white)
![Dependencies](https://img.shields.io/badge/deps-pip--audit-2563EB?style=flat-square&logo=pypi&logoColor=white)
![Secrets](https://img.shields.io/badge/secrets-Gitleaks-DC2626?style=flat-square&logo=git&logoColor=white)

Shared Python support library. Provides common utilities (logging, file I/O) and service integrations for internal projects.

---

## Installation

Add to your project's `requirements.txt` / `pyproject.toml` via Git reference (with any optional extras you need: `gdrive`, `gmail`, `discord`, `dev`, `audit`):

```text
core-services @ git+https://github.com/jopedro-labs/core-services.git@v0.1.0
# Or with optional extras:
core-services[gdrive,gmail,discord] @ git+https://github.com/jopedro-labs/core-services.git@v0.1.0
```

> **Breaking Migration Note:** The importable Python package is `core_services` (renamed from
> `core_lib`). External consumers importing `core_lib.*` must update imports to `core_services.*`
> and re-install the package (e.g. `make install` for local editable checkouts).

---

## Modules & Tools

### `core_services.logger`

ANSI-colored terminal logger. Outputs to stdout (or stderr for errors) with timestamps. No file persistence.

```python
from core_services.logger import get_logger, logger

# Use the pre-instantiated singleton
logger.info("Starting job")
logger.success("Job completed")
logger.warning("Retrying...")
logger.error("Something failed", exception=ValueError("details"))
logger.exception("Operation failed", exception=RuntimeError("connection dropped"))
logger.section("Phase 1")  # bold header
logger.subsection("Step 1.1")  # bold subheader
logger.print("raw output")

# Or obtain the singleton via get_logger()
log = get_logger()
log.info("Operational message")
```

You can also instantiate `Logger` directly if you need an isolated instance:

```python
from core_services.logger import Logger

my_logger = Logger()
```

#### Operational Logging Convention

* **Standardized Logging**: All operational updates, progress logs, and errors across
  `core_services/` and automation scripts in `scripts/` MUST use `core_services.logger`
  (`get_logger()` or `logger`) with proper log levels (`info`, `success`, `warning`, `error`,
  `exception`).
* **CLI Exception**: `print()` is strictly reserved for scripts whose primary interface contract is explicit CLI stdout/piping output (e.g., `scripts/gdrive_diff.py` outputting JSON for shell pipes such as `python scripts/gdrive_diff.py | jq .`). Operational messages in CLI tools use `logger`.

### `core_services.file_utils`

Safe file reading utilities. Always returns a string — never raises.

```python
from core_services.file_utils import load_file_content

content = load_file_content("/path/to/file.txt")  # "" if missing or unreadable
```

---

### `core_services.gdrive`

Google Drive client using OAuth2 and the **Google Drive API v3**. Requires the `[gdrive]` extra.

**Underlying API & Dependencies:**
* **API Version:** Google Drive API v3 (`https://www.googleapis.com/discovery/v1/apis/drive/v3/rest`)
* **Python Client Library:** `google-api-python-client >= 2.0`
* **Authentication:** `google-auth >= 2.0`, `google-auth-oauthlib >= 1.0`
* **Scopes:** `https://www.googleapis.com/auth/drive`

**Automated API Monitoring & Gemini Revision Advisor (systemd & Local Runner):**
* **Local systemd Service & Timer:** Configured under `systemd/` for autonomous local execution without CI dependency:
  - `systemd/gdrive-monitor-local.service`: Oneshot service running
    `.venv/bin/python3 scripts/run_gdrive_monitor_local.py` with `CONFIG_DIR=%h/.config` and
    `GDRIVE_LOG_FILE=%h/.local/state/core-services/gdrive-monitor/gdrive-monitor-bot-logs.md`.
  - `systemd/gdrive-monitor-local.timer`: Scheduled to trigger every Monday and Thursday at 20:00 UTC (`OnCalendar=Mon,Thu *-*-* 20:00:00 UTC`, `RandomizedDelaySec=2m`, `Persistent=true`).

* **Makefile systemd Targets:**
  ```bash
  make systemd-install  # Deploy units to ~/.config/systemd/user/ and daemon-reload
  make systemd-enable   # Enable and start the gdrive-monitor-local timer
  make systemd-status   # Check status of the timer and service
  make systemd-disable  # Disable and stop the timer
  make systemd-check    # Verify local systemd unit files exist
  ```

* **Deterministic Structural Diff First:** Compares full Discovery JSON documents (`scripts/gdrive_diff.py`), calculating exact deltas across methods, parameters, types, enums, and schemas to establish an authoritative baseline impact level (`LOW`, `MEDIUM`, `HIGH`).
* **Gemini AI Revision Advisor:** When an API revision change is detected, the agent
  (`scripts/gemini_gdrive_advisor.py`) analyzes the deterministic delta against the active methods
  in `core_services/gdrive/` using the official `google-genai` SDK and the configured
  `GEMINI_MODEL`, enforcing anti-hallucination guardrails and authority ceiling rules.
* **Refined GitHub Issues & Aligned Discord Alerts:** Generates an actionable, structured Markdown report directly in the GitHub Issue and sends aligned Discord notifications sharing the same severity and executive summary.
* **State Persistence & Resilience:** Persists Discovery states and revision numbers in the `bot-state` branch with automated rebase-retry loops via ephemeral git worktrees before issue creation. Can also be executed directly:

  ```bash
  python scripts/gdrive_update_bot.py
  python scripts/gemini_gdrive_advisor.py
  ```

**Authentication, Error Handling & Credential Hygiene:**
* **Fail-Fast Client Initialization (`_get_service()`):** In non-interactive mode (`allow_interactive_login=False`, the default), `_get_service()` logs diagnostic context and propagates initialization and authentication failures instead of silently returning `None`:
  * `FileNotFoundError`: OAuth2 client secret and/or token file is missing.
  * `GoogleAuthError` (exported via `core_services.gdrive`): token cannot be parsed, is expired
    without a refresh token, fails refresh (`RefreshError` / `invalid_grant` or
    `google.auth.exceptions.GoogleAuthError`), or no valid credentials are available.
  * `RuntimeError`: building the Google Drive API v3 client via `build("drive", "v3", ...)` fails.
* **Upload Contract (`upload_file()`):**
  * Validates local file existence (`path.is_file()`) **before** initializing the Drive client; missing paths or directories log a warning and return `None` without triggering or conflating auth errors.
  * Calls `_get_service()` outside the upload exception handler and promotes mid-request `RefreshError`/`GoogleAuthError` failures to `GoogleAuthError`, so auth/init errors are never masked as generic upload errors.
  * Validates that the Drive API create/update response contains a non-empty file `"id"` before logging success; returns the Drive file ID (`str`) on success or `None` for missing local files or non-auth Drive API errors.
* **Interactive Token Generation & Renewal (`make gdrive-auth`):** Generate or renew the OAuth2
  token cleanly via `scripts/gdrive_auth.py` (reusing
  `get_google_service_credentials(..., allow_interactive_login=True)`). Writes the token to
  `GDRIVE_TOKEN_PATH` or `<config_dir>/credentials/google/<account>/gdrive_token.json`
  (via `GDRIVE_ACCOUNT_SUBPATH`, falling back to `<config_dir>/credentials/google/gdrive_token.json`
  when unset) with restrictive permissions (`0600` on the token file; `0700` on newly created
  parent/account directories):
  ```bash
  make gdrive-auth                      # Generate or renew token (refreshes or runs browser flow)
  make gdrive-auth ARGS="--force"       # Force interactive OAuth2 browser re-authentication
  make gdrive-auth ARGS="--token-path /path/to/gdrive_token.json"
  ```
* **Credential Hygiene:** Store OAuth2 client secrets (`client_secret.json`) and tokens
  (`gdrive_token.json`) strictly outside the repository under
  `<config_dir>/credentials/google/<account>/` with restrictive permissions (`0600` on files,
  `0700` on newly created account/credential directories — enforced automatically by
  `core_services.gdrive.gdrive_auth`). Store concrete account identifiers in local ignored `.env`
  overrides or GitHub Actions secrets/variables (repository or organization scope), never as
  tracked literals in source code or public docs. Never commit credentials, tokens, or `.env`.

* **Local Python Runner (`scripts/run_gdrive_monitor_local.py`)** - Full end-to-end local runner:
  * **Isolated State Directory:** Restores and preserves state artifacts under
    `~/.local/state/core-services/gdrive-monitor` (or `GDRIVE_MONITOR_STATE_DIR` / `--state-dir`),
    keeping the main working tree clean.
  * **Deterministic Diff & Gemini Advisor:** Invokes Gemini (`GEMINI_MODEL`) semantic reasoning
    when revisions change or when `--force-advisor` is passed, loading credentials from
    `<config_dir>/credentials/api.env` (or `GEMINI_ENV_PATH`, via `core_services.gemini`).
  * **Safe Git Persistence via Temporary Worktree:** Sets up an ephemeral git worktree in `/tmp` tracking `origin/bot-state`, commits updated state (`chore(monitor): update Google Drive API revision state [skip ci]`), pushes with backoff retries (up to 3 attempts), and guarantees worktree cleanup in a `finally` block without ever dirtying or switching branches in the local repository.
  * **GitHub Issue Synchronization (`gh` CLI):** Searches and updates existing open tracking issues or creates new issues labeled `api-monitor`, `needs-review`, and `impact-<level>`. On network/parse failure, opens or comments on `api-monitor,bug` issues.
  * **Discord Operational Notifications:** Dispatches aligned status alerts via
    `core_services.discord` loading `${CONFIG_DIR}/credentials/discord/discord.env`.
  * **Markdown Execution Logging:** Chronologically records run summaries into a Markdown log
    file (e.g. `~/.local/state/core-services/gdrive-monitor/gdrive-monitor-bot-logs.md`),
    configured via `--log-file` or `GDRIVE_LOG_FILE`. Prepends newest entries right under the
    `# Google Drive API Monitor Logs` header, embedding full Gemini Revision Advisor reports in
    collapsible `<details>` blocks upon revision changes. Skipped automatically in `--dry-run`.
  * **CLI Usage:**
    ```bash
    # Standard check against Google Drive API v3
    python scripts/run_gdrive_monitor_local.py

    # Record execution summary to a Markdown log file (or via GDRIVE_LOG_FILE)
    python scripts/run_gdrive_monitor_local.py \
      --log-file ~/.local/state/core-services/gdrive-monitor/gdrive-monitor-bot-logs.md

    # Force Gemini Revision Advisor execution (testing/debugging)
    python scripts/run_gdrive_monitor_local.py --force-advisor

    # Dry-run mode (safely simulates git worktree, gh issue management, and Discord alerts)
    python scripts/run_gdrive_monitor_local.py --dry-run

    # Custom state directory and repository path
    python scripts/run_gdrive_monitor_local.py --state-dir /tmp/my-state --repo-dir .
    ```

**Environment variables (optional — can be overridden per instance):**

| Variable                   | Default                                              | Description                                                 |
|----------------------------|------------------------------------------------------|-------------------------------------------------------------|
| `CORE_LIB_CONFIG_DIR`      | *(unset)*                                            | Highest-priority override for base configuration directory  |
| `CONFIG_DIR`               | `~/.config`                                          | Base user configuration directory (used if `CORE_LIB_CONFIG_DIR` is unset) |
| `GDRIVE_CREDENTIALS_PATH` | `.../google/<account>/client_secret.json` | Client secret path |
| `GDRIVE_TOKEN_PATH` | `.../google/<account>/gdrive_token.json` | Token path override |
| `GDRIVE_ACCOUNT_SUBPATH` | `<account>/gdrive_token.json` | Token subpath under `google/` |
| `GDRIVE_DATA_FOLDER_ID`    | `None`                                               | Default target folder ID                                    |
| `GDRIVE_MONITOR_STATE_DIR` | `~/.local/state/core-services/gdrive-monitor` | Monitor state dir |
| `GDRIVE_LOG_FILE`          | `None`                                               | Optional Markdown log file path for execution history       |

```python
from core_services.config import get_gdrive_credentials_path, get_gdrive_token_path
from core_services.gdrive import GDriveService, GoogleAuthError

# uses env vars or defaults (derived from CORE_LIB_CONFIG_DIR / CONFIG_DIR / ~/.config)
drive = GDriveService()

# or inject explicitly
drive = GDriveService(
    credentials_path=get_gdrive_credentials_path(),
    token_path=get_gdrive_token_path(),
    folder_id="1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs",
)

try:
    drive.verify_folder_access()
    file_id: str | None = drive.upload_file("report.csv", overwrite=True)
    if file_id is None:
        raise RuntimeError("Upload failed or local file is missing.")
except (FileNotFoundError, GoogleAuthError) as exc:
    raise SystemExit(f"Google Drive authentication/setup error: {exc}") from exc

drive.download_file("report.csv", destination_path="/tmp/report.csv")
drive.list_files()
drive.backup_file("data.db")
drive.sync_files(["a.csv", "b.csv"], direction="push")
drive.get_latest_file_id(prefix="finances")
drive.download_latest_file(destination_path="finances.db", prefix="finances")
drive.get_file_modified_time("screenshot.png")
```

---

### `core_services.gmail`

Domain-agnostic Gmail API client using OAuth 2.0. Requires the `[gmail]` extra.

**Key Features:**
* **Authentication & Token Resilience:** OAuth 2.0 credential persistence with strict file permissions (`0600`) and automatic token refresh.
* **Bidirectional Label Mapping:** Dynamic translation between label display names and internal Gmail IDs with local caching.
* **System & Starred Handling:** Seamless inspection and batch modification of `STARRED`, `UNREAD`, `INBOX`, and `TRASH`.
* **MIME Body & Attachment Extraction:** Safe recursive extraction of plain text, HTML bodies, and attachment metadata without heavy in-memory payload downloads.
* **Safe Deletion & Exponential Backoff:** Transient error retries (`429`, `5xx`) and reversible trash operations (`move_to_trash`) vs. permanent batch deletion (`delete_permanently`).

```python
from core_services.config import get_credentials_dir, get_gdrive_credentials_path
from core_services.gmail import GmailClient

# Initialize client with OAuth credentials and a Gmail-scoped token file
client = GmailClient.from_credentials_files(
    client_secrets_path=get_gdrive_credentials_path(),
    token_path=get_credentials_dir() / "google" / "gmail_token.json",
)

# Query unread messages in inbox
message_ids = client.list_message_ids(query="is:unread label:INBOX")

for msg_id in message_ids:
    message = client.get_message(msg_id, include_body=True)
    print(f"Subject: {message.subject} | From: {message.sender} | Date: {message.received_at}")

    # Mark as read and starred
    client.modify_labels(
        message_ids=[msg_id],
        add_labels=["STARRED"],
        remove_labels=["UNREAD"],
    )

    # Soft delete (move to trash)
    client.move_to_trash(message_ids=[msg_id])
```

---

### `core_services.discord`

Discord notification client supporting both Bot API (with dynamic channel targeting) and Webhook URLs. Requires the `[discord]` extra.

**Features:**
* **Dynamic Channel Targeting:** Send messages or embeds to specific channels dynamically using a Discord Bot Token (`channel_id` argument)
* **Webhook Fallback:** Support for traditional fixed-channel Webhook URLs
* **Rate-Limit Awareness:** Explicit handling of HTTP 429 responses with `retry_after` extraction
* **Context Manager Support:** Clean resource management using `with` statements

```python
from core_services.discord import DiscordNotifier, DiscordNotificationError

# Using a Bot Token for dynamic channel targeting
try:
    with DiscordNotifier(bot_token="[REDACTED]") as notifier:
        notifier.send_message(
            content="🚨 **Alert**: Automated job completed successfully.",
            channel_id="123456789012345678",
        )
except DiscordNotificationError as e:
    print(f"Failed to notify: {e}")

# Using a traditional Webhook URL
notifier = DiscordNotifier(webhook_url="https://discord.com/api/webhooks/...")
notifier.send_message(content="Hello from core-services!")
notifier.close()

# Alternatively, load automatically from INFRA_ALERTS_DISCORD_WEBHOOK / DISCORD_WEBHOOK_URL
# or <config_dir>/credentials/discord/discord.env (overrideable via DISCORD_ENV_PATH):
notifier = DiscordNotifier.from_env()
notifier.send_message(content="Alert from centralized credentials!")
notifier.close()
```

---

### `core_services.config`

Centralized configuration directory and portable credential path resolution.

**Features:**
* **Dynamic Base Path:** Resolves `CORE_LIB_CONFIG_DIR` or `CONFIG_DIR`, defaulting to `~/.config` expanded to the user's home directory.
* **Derived Credential Paths:** Standardized discovery with per-path environment overrides for
  Google Drive (`<config_dir>/credentials/google/<account>/client_secret.json` via
  `GDRIVE_CREDENTIALS_PATH`, `<config_dir>/credentials/google/<account>/gdrive_token.json`
  via `GDRIVE_TOKEN_PATH` or `GDRIVE_ACCOUNT_SUBPATH`, falling back to
  `<config_dir>/credentials/google/` when unset), Gemini (`<config_dir>/credentials/api.env`
  via `GEMINI_ENV_PATH`), and Discord (`<config_dir>/credentials/discord/discord.env` via
  `DISCORD_ENV_PATH`).
* **Zero Hardcoded Paths:** Completely portable across environments, users, containers, and CI runners.

```python
from core_services.config import (
    get_config_dir,
    get_credentials_dir,
    get_discord_env_path,
    get_gdrive_credentials_path,
    get_gdrive_token_path,
    get_gemini_env_path,
)

config_dir = get_config_dir()  # Path.home() / ".config"
credentials_dir = get_credentials_dir()  # <config_dir> / "credentials"
gemini_env = get_gemini_env_path()  # <config_dir> / "credentials/api.env"
```

---

### `core_services.gemini`

Centralized configuration and credential resolution for Google Gemini AI.

**Features:**
* **Zero External Dependencies:** Built with pure Python standard library (`pathlib`, `os`).
* **Strict Credential Resolution:** Loads `GEMINI_API_KEY` and `GEMINI_MODEL` without hardcoded model fallbacks; `load_gemini_credentials()` requires `GEMINI_API_KEY` (returning `(api_key, model)` where `model` may be `None`), while `get_gemini_model()` raises `ValueError` unless `GEMINI_MODEL` or `fallback_model` is provided.
* **Centralized Local Credentials:** Reads configuration from `<config_dir>/credentials/api.env` (overrideable via `GEMINI_ENV_PATH` or an explicit `env_path` argument).

```python
from core_services.gemini import get_gemini_api_key, get_gemini_model, load_gemini_credentials

# Load credentials strictly from local configuration or environment
api_key, model_name = load_gemini_credentials()
```

---

## Requirements

- Python >= 3.14
- Core utilities (logging, file I/O, config, gemini credential loader): No external dependencies.
- Google Drive extra (`[gdrive]`): Requires Google API client libraries (`google-api-python-client`, `google-auth`, `google-auth-oauthlib`).
- Gmail extra (`[gmail]`): Requires Google API client libraries (`google-api-python-client`, `google-auth`, `google-auth-oauthlib`).
- Discord extra (`[discord]`): Requires `requests`.
- Development extra (`[dev]`): Requires `ruff`, `mypy`, `pytest`, `pytest-cov`, `bandit`, `pip-audit`, `types-requests`, `google-genai`, and `python-dotenv`.
- Audit extra (`[audit]`): Requires internal/private `repo-sentinel` (not published on public
  PyPI; omit this extra for external installations).
- Gemini AI Revision Advisor: Requires `google-genai` and configured `GEMINI_API_KEY` / `GEMINI_MODEL`.

---

## Development & Verification

This repository targets **Python >= 3.14** (`requires-python = ">=3.14"`, Ruff `target-version = "py314"`, Mypy `python_version = "3.14"` in strict mode) inside a local `.venv`.

```bash
git clone https://github.com/jopedro-labs/core-services.git
cd core-services
make install
```

`make check` is the deterministic verification gate (`lint`, `typecheck`, `test`, and `validate-audit`). Test coverage and suppression reviews (such as `# type: ignore`, `# noqa`, and skipped tests) are performed manually with real tool output outside any separate report runner:

```bash
make check
```

Run security and full baseline audit checks (requires `repo-sentinel` installed in `.venv` for audit commands):

```bash
make security                            # bandit + pip-audit (fails non-zero on findings)
.venv/bin/repo-sentinel audit . --mode audit
make audit-with-report                   # writes audit-report.json and audit-report.md
```

Direct `.venv` verification commands (matching `Makefile` and `pyproject.toml`):

```bash
.venv/bin/ruff check core_services scripts tests
.venv/bin/ruff format --check core_services scripts tests
.venv/bin/mypy core_services scripts tests
.venv/bin/python3 -m bandit -c pyproject.toml -r core_services/ scripts/ -ll
.venv/bin/python3 -m pip_audit --desc --local
.venv/bin/python3 scripts/validate_audit_sync.py
.venv/bin/pytest --tb=short
```

Quality, security, and audit tooling:

| Tool | Purpose | Invocation / Config |
| :--- | :--- | :--- |
| `pytest` | Unit & integration test suite (`tests/`) | `make test` / `pyproject.toml` |
| `ruff` | Linting, import sorting, and formatting (`py314`, 100 chars) | `make lint` / `make format` / `pyproject.toml` |
| `mypy` | Strict static type checking (Python `3.14`) | `make typecheck` / `pyproject.toml` |
| `bandit` | Static security scan (`core_services/`, `scripts/`) | `make security` / `pyproject.toml` |
| `pip-audit` | Local environment dependency vulnerability scan | `make security` / `repo-sentinel` |
| `gitleaks` | Working-tree and Git history secret scanning | Executed via `repo-sentinel` baseline audit |
| `validate_audit_sync.py` | Validates `AUDIT.md` structure and change-sync | `make validate-audit` / CI (`--enforce-sync`) |
| `repo-sentinel` | Unified `baseline-v1` gate (`drift`, `ruff`, `mypy`, `bandit`, `pip-audit`, `gitleaks`) | `make audit-with-report` / `pyproject.toml` |

Individual Makefile targets:

| Target | Description |
| :--- | :--- |
| `make venv` | Create Python 3.14 virtual environment (`.venv`) and upgrade packaging tools |
| `make install` | Install package in editable mode with `dev`, `gdrive`, `gmail`, and `discord` extras |
| `make lint` | Run Ruff lint and format checks across `core_services`, `scripts`, and `tests` |
| `make format` | Auto-fix lint issues and format code with Ruff across `core_services`, `scripts`, and `tests` |
| `make typecheck` | Run `mypy` static type checks across `core_services`, `scripts`, and `tests` |
| `make security` | Run `bandit` (using `pyproject.toml` on `core_services/` and `scripts/`) and `pip-audit` |
| `make test` | Execute test suite with `pytest --tb=short` |
| `make validate-audit` | Validate `AUDIT.md` structure and checklist syntax (`scripts/validate_audit_sync.py`) |
| `make audit-with-report` | Run `repo-sentinel` audit and generate `audit-report.json` and `audit-report.md` |
| `make check` | Run full verification gate (`lint`, `typecheck`, `test`, and `validate-audit`) |
| `make gdrive-auth` | Generate or renew the Google Drive OAuth2 token with `0600` permissions (`ARGS=...`) |
| `make gdrive-monitor-bot` | Run local Google Drive monitor bot (`ARGS=...`) |
| `make systemd-install` | Install `systemd` user service and timer units to `~/.config/systemd/user/` |
| `make systemd-enable` | Enable and start `gdrive-monitor-local.timer` |
| `make systemd-disable` | Disable and stop `gdrive-monitor-local.timer` |
| `make systemd-status` | Check status of `gdrive-monitor-local` timer and service units |
| `make systemd-check` | Verify local `systemd` unit files exist |
| `make clean` | Remove cache and build artifacts (`.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `build`, `dist`, `*.egg-info`) |
| `make clean-venv` | Remove `.venv` directory |

---

## Continuous Integration (CI)

The repository uses GitHub Actions configured in `.github/workflows/`:

* **`ci.yml`**: Runs on push and pull requests targeting `main` with Python `3.14`
  (`fetch-depth: 0`) using SHA-pinned GitHub Actions, installing `.[gdrive,gmail,discord,dev]` and
  running `ruff format --check`, `ruff check`, `mypy`, `bandit`, `pip-audit`, `pytest --tb=short`,
  and `python scripts/validate_audit_sync.py --enforce-sync`.

---

## License & Security

Distributed under the MIT License. Standalone `LICENSE` and `SECURITY.md` files are inherited from
the `jopedro-labs` organization profile (`.github`) rather than duplicated per repository.

Developed and maintained by **João Pedro** ([@JoPedro15](https://github.com/JoPedro15)).

> *Fueled by Espresso, CrossFit WODs, and powered by Gemini AI.* ☕🏋️‍♂️🤖
