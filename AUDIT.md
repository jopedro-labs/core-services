# Codebase Audit Report: `core-services`

## Executive Summary
This document provides a factual, read-only comprehensive audit of the `core-services` repository.
It identifies missing runtime and test configurations, local environment dependencies, potential
bugs, type annotations and code fragilities, brittle assumptions, and test coverage gaps across
all modules and automated scripts.

---

## 1. Missing Local Files & Environment Setup
- [x] **Local systemd User Service & Timer**: Added `systemd/gdrive-monitor-local.service` and `systemd/gdrive-monitor-local.timer` along with Makefile orchestration targets (`systemd-install`, `systemd-enable`, `systemd-disable`, `systemd-status`, `systemd-check`) targeting `~/.config/systemd/user/` for scheduled local runs without CI runners.
- [x] **Google Drive OAuth2 Token Helper & Permission Hardening**: Added `scripts/gdrive_auth.py` and the `make gdrive-auth` target for interactive OAuth2 token generation/renewal, enforcing `0600` permissions on token files and `0700` on newly created parent directories in `core_lib/gdrive/gdrive_auth.py`.
- [x] **GDrive Default Account Paths**: Standardized `<config_dir>/credentials/google/`
  for default OAuth2 credentials/token paths while preserving CLI/env overrides
  (`GDRIVE_ACCOUNT_SUBPATH`, `GDRIVE_CREDENTIALS_PATH`, `GDRIVE_TOKEN_PATH`) and
  `0700`/`0600` permissions.

---

## 2. Bugs & Code Fragilities
- [x] **Ad-hoc logging migration**: Replaced operational `print()` calls in `scripts/` with `core_lib.logger` and added `get_logger()` and `exception()` methods.
- [x] **Gmail Service Robustness**: Refactored `core_lib.gmail` with strict type annotations, robust retry/backoff closures, label cache invalidation, edge-case MIME/payload decoding, and comprehensive unit tests.
- [x] **Credentials Migration**: Centralized Google Drive and Discord credential defaults under dynamic `<config_dir>/credentials/` (`~/.config`) and guarded non-interactive OAuth execution.
- [x] **Gemini Model Configuration**: Centralized Gemini configuration via `core_lib.gemini` resolving `GEMINI_API_KEY` and `GEMINI_MODEL` dynamically from `<config_dir>/credentials/api.env` (no hardcoded model fallback).
- [x] **Local GDrive Monitor Runner**: Implemented `scripts/run_gdrive_monitor_local.py` for Google Drive API monitoring with isolated state management, git worktree persistence to `bot-state`, `gh` issue tracking, and Discord alerts.
- [x] **Local GDrive Monitor Markdown Logging**: Added optional chronological Markdown execution logging to `scripts/run_gdrive_monitor_local.py` via `--log-file` and `GDRIVE_LOG_FILE`, embedding Gemini analysis reports and skipping in dry-run mode.
- [x] **Remove Public PyPI & GitHub Actions Automation**: Removed `.github/workflows/publish.yml` and cleaned up references to public PyPI publishing and GitHub Actions scheduled bot workflows across documentation, code, and badges.
- [x] **Security, Identifier & Packaging Hardening**: Created `core_lib/py.typed` (PEP 561),
  added package-data declaration in `pyproject.toml`, removed personal account defaults in favor
  of canonical `credentials/google/gdrive_token.json`, excluded `*.db`, `*.sqlite*`, and `*.log`
  in `.gitignore`, set package name to `core-lib`, and synchronized `__version__ = "0.1.0"`.
- [x] **Drift Baseline & Security Hardening**: Aligned `pyproject.toml` and `Makefile` with baseline-v1 (Python >=3.14, dev dependencies `bandit>=1.8.0`, `pip-audit>=2.7.3`, Ruff rules `W,B,C4,SIM,RUF,S,ANN`), excluded `.venv` and report artifacts from bandit/gitleaks, validated URL scheme in `scripts/gdrive_update_bot.py`, and migrated test temporary directories to `tmp_path`.
- [x] **Core-Lib Audit Remediation (P0/P1)**: Fixed `google-genai` millisecond timeout and non-dict JSON handling in `scripts/gemini_gdrive_advisor.py`; enabled `POST` retries on `5xx` in `core_lib.discord`; standardized mid-request auth propagation, `direction` validation, tilde expansion, and atomic downloads in `core_lib.gdrive`; hardened `scripts/run_gdrive_monitor_local.py` fallback/dry-run/alert/timeout handling; fixed enum, `$ref`, and required-parameter diffing in `scripts/gdrive_diff.py`; added bounds/payload validation and `0700`/`0600` token hardening in `core_lib.gmail`; tightened `sanitize_gdrive_folder_id()` and `GDRIVE_ACCOUNT_SUBPATH` handling; expanded CI lint/typecheck to `scripts/` and `tests/` and fixed `validate_audit_sync.py` base-ref fallback.
- [x] **Public-Readiness Sanitization & CI Hardening**: Removed hardcoded personal account
  defaults and local host/vault paths across `core_lib/config.py`, docstrings, `.env.example`,
  `systemd/gdrive-monitor-local.service`, `README.md`, and tests; untracked gitignored
  `audit-report.json` and `audit-report.md` (resolving the stale `is_dirty: true` snapshot
  discrepancy against clean tracked state and gitignored local files); documented org-level
  `LICENSE`/`SECURITY.md` inheritance and private `repo-sentinel` extra in `pyproject.toml` and
  `README.md`; pinned GitHub Actions in `.github/workflows/ci.yml` to full 40-char commit SHAs
  and added `bandit` and `pip-audit` CI steps.
- [x] **Repository & Metadata Rename (`core-lib` to `core-services`)**: Updated distribution
  metadata, repository URLs, documentation, systemd unit paths, Makefile help, and monitor
  identifiers from `core-lib` to `core-services` while keeping Python `core_lib` import paths
  and per-account GDrive credential subpaths intact.
- [x] **Python Package Rename (`core_lib` to `core_services`)**: Renamed the importable Python
  package directory from `core_lib/` to `core_services/` and updated internal imports, exports,
  docstrings, `scripts/`, `tests/`, `pyproject.toml`, `Makefile`, `.github/workflows/ci.yml`,
  `README.md`, and `.gemini/GDRIVE_BOT.md` to use `core_services` as the canonical module name
  while preserving per-account GDrive credential subpath structure.

---

## 3. Test Coverage Gaps
- [x] **Gmail Test Suite**: Comprehensive unit tests covering auth, models, client operations, error mapping (403/404/429), and edge-case MIME payloads without network calls.
- [x] **Gemini and OAuth Test Suite**: Unit tests covering non-interactive OAuth safety, Gemini credentials loader, and Discord webhook env resolution.
- [x] **Local GDrive Monitor Test Suite**: Comprehensive unit tests covering state restoration, discovery, Gemini advisor fallback, temporary worktree persistence, `gh` issue creation/updates, Discord notifications, and Markdown execution logging (`tests/test_run_gdrive_monitor_local.py`).
- [x] **Packaging, Isolation & Config Test Suite**: Verified independent submodule importability without side-effects, updated `tests/test_config.py` for canonical path resolution and `GDRIVE_ACCOUNT_SUBPATH`, and verified clean wheel/sdist namespace isolation.
