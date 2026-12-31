SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c

VENV := .venv
PYTHON := $(VENV)/bin/python3
PIP := $(PYTHON) -m pip
SENTINEL := $(VENV)/bin/repo-sentinel
RUFF := $(VENV)/bin/ruff
MYPY := $(VENV)/bin/mypy
PYTEST := $(VENV)/bin/pytest
BANDIT := $(PYTHON) -m bandit
SYSTEMD_USER_DIR := $(HOME)/.config/systemd/user

.PHONY: help venv install lint format typecheck security test validate-audit audit-with-report check \
	gdrive-auth gdrive-monitor-bot \
	systemd-install systemd-enable systemd-disable systemd-status systemd-check \
	clean clean-venv

help:
	@echo "core-services -- Available commands:"
	@echo "  make venv               - Create virtual environment (.venv)"
	@echo "  make install            - Install package with gdrive, gmail, discord, and dev extras"
	@echo "  make lint               - Run ruff lint and format checks"
	@echo "  make format             - Auto-fix lint issues and format code with ruff"
	@echo "  make typecheck          - Run mypy static type checks"
	@echo "  make security           - Run bandit and pip-audit security scans"
	@echo "  make test               - Run pytest test suite"
	@echo "  make validate-audit     - Validate AUDIT.md sync and structure"
	@echo "  make audit-with-report  - Run sentinel audit and generate JSON and Markdown reports"
	@echo "  make check              - Run lint, typecheck, test, and validate-audit"
	@echo "  make gdrive-auth        - Generate or renew Google Drive OAuth2 token (supports ARGS=...)"
	@echo "  make gdrive-monitor-bot - Run local Google Drive monitor bot (supports ARGS=...)"
	@echo "  make systemd-install    - Install systemd user service and timer units"
	@echo "  make systemd-enable     - Enable and start systemd timer"
	@echo "  make systemd-disable    - Disable and stop systemd timer"
	@echo "  make systemd-status     - Check systemd timer and service status"
	@echo "  make systemd-check      - Verify local systemd unit files exist"
	@echo "  make clean              - Remove caches and build artifacts"
	@echo "  make clean-venv         - Remove .venv directory"

$(VENV)/bin/activate:
	python3 -m venv $(VENV)
	$(PIP) install --upgrade pip setuptools wheel

venv: $(VENV)/bin/activate

install: venv
	$(PIP) install -e ".[dev]"
	$(PIP) install -e ".[gdrive,gmail,discord]"

lint: install
	@echo "[make lint] Running ruff check and format verification..."
	@$(RUFF) check core_services scripts tests
	@$(RUFF) format --check core_services scripts tests

format: install
	@echo "[make format] Fixing and formatting code with ruff..."
	@$(RUFF) check --fix core_services scripts tests
	@$(RUFF) format core_services scripts tests

typecheck: install
	@echo "[make typecheck] Running mypy..."
	@$(MYPY) core_services scripts tests

security: install
	@echo "[make security] Running bandit and pip-audit..."
	@$(BANDIT) -c pyproject.toml -r core_services/ scripts/ -ll
	@$(PYTHON) -m pip_audit --desc --local

test: install
	@echo "[make test] Running pytest..."
	@$(PYTEST) --tb=short

validate-audit: install
	@echo "[make validate-audit] Validating AUDIT.md..."
	@$(PYTHON) scripts/validate_audit_sync.py

check: lint typecheck test validate-audit

audit-with-report: venv
	@test -x "$(SENTINEL)" || (echo "Error: sentinel binary not found at $(SENTINEL). Install dev/sentinel dependencies first." >&2; exit 1)
	$(SENTINEL) audit . --mode audit --output audit-report.json --output-md audit-report.md

gdrive-auth: install
	$(PYTHON) scripts/gdrive_auth.py $(ARGS)

gdrive-monitor-bot: install
	$(PYTHON) scripts/run_gdrive_monitor_local.py $(ARGS)

systemd-install:
	mkdir -p $(SYSTEMD_USER_DIR)
	cp systemd/*.service systemd/*.timer $(SYSTEMD_USER_DIR)/
	@command -v systemctl >/dev/null 2>&1 && systemctl --user daemon-reload || echo "systemctl unavailable or in container; skipped daemon-reload"
	@echo "Successfully installed systemd user units to $(SYSTEMD_USER_DIR)"

systemd-enable:
	@command -v systemctl >/dev/null 2>&1 && systemctl --user enable --now gdrive-monitor-local.timer || echo "systemctl unavailable; enable timers manually on host"
	@echo "Enabled and started gdrive-monitor-local timer."

systemd-disable:
	@command -v systemctl >/dev/null 2>&1 && systemctl --user disable --now gdrive-monitor-local.timer || echo "systemctl unavailable; disable timers manually on host"
	@echo "Disabled gdrive-monitor-local timer."

systemd-status:
	@command -v systemctl >/dev/null 2>&1 && (systemctl --user list-timers gdrive-monitor-local* && systemctl --user status gdrive-monitor-local.timer gdrive-monitor-local.service) || echo "systemctl unavailable; run status command on host"

systemd-check:
	@test -f systemd/gdrive-monitor-local.service || (echo "Missing gdrive-monitor-local.service" >&2; exit 1)
	@test -f systemd/gdrive-monitor-local.timer || (echo "Missing gdrive-monitor-local.timer" >&2; exit 1)
	@echo "All systemd unit files are present and verified."

clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache build dist *.egg-info
	@echo "[make clean] Caches and build artifacts cleaned."

clean-venv:
	rm -rf $(VENV)
	@echo "[make clean-venv] Virtual environment removed."