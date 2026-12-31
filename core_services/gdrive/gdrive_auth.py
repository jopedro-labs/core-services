"""OAuth2 authentication and restrictive token persistence for Google Drive."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path
from stat import S_IMODE

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from core_services.config import get_gdrive_credentials_path, get_gdrive_token_path
from core_services.logger import logger

SCOPES: list[str] = ["https://www.googleapis.com/auth/drive"]

_TOKEN_FILE_MODE: int = 0o600
_CREDENTIALS_DIR_MODE: int = 0o700


class GoogleAuthError(RuntimeError):
    """Raised when Google OAuth2 credentials cannot be loaded, refreshed, or validated."""


def _ensure_parent_dir(parent_dir: Path) -> None:
    """Create any missing parent directories with restrictive permissions (0700)."""
    missing_dirs: list[Path] = []
    current: Path = parent_dir
    while not current.exists():
        missing_dirs.append(current)
        if current.parent == current:
            break
        current = current.parent

    for directory in reversed(missing_dirs):
        directory.mkdir(mode=_CREDENTIALS_DIR_MODE, exist_ok=True)
        try:
            directory.chmod(_CREDENTIALS_DIR_MODE)
        except OSError as exc:
            logger.warning(
                f"[gdrive] Could not set permissions 0700 on directory '{directory}': {exc}"
            )


def _harden_token_permissions(token_path: Path) -> None:
    """Ensure an existing token file is not group- or world-accessible (0600)."""
    try:
        current_mode: int = S_IMODE(token_path.stat().st_mode)
    except OSError as exc:
        logger.warning(f"[gdrive] Could not inspect permissions on token '{token_path}': {exc}")
        return

    if (current_mode & 0o077) != 0:
        try:
            token_path.chmod(_TOKEN_FILE_MODE)
        except OSError as exc:
            logger.warning(
                f"[gdrive] Could not harden permissions to 0600 on token '{token_path}': {exc}"
            )


def _write_token_file(token_path: Path, json_payload: str) -> None:
    """Persist serialized OAuth2 token JSON with restrictive permissions (0600).

    Creates any missing parent directories with mode 0700 and creates/hardens
    the token file with mode 0600 before writing secret material.
    """
    _ensure_parent_dir(token_path.parent)
    flags: int = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd: int = os.open(str(token_path), flags, _TOKEN_FILE_MODE)
    with os.fdopen(fd, "w", encoding="utf-8") as token_file:
        if hasattr(os, "fchmod"):
            with contextlib.suppress(OSError):
                os.fchmod(token_file.fileno(), _TOKEN_FILE_MODE)
        token_file.write(json_payload)
    try:
        token_path.chmod(_TOKEN_FILE_MODE)
    except OSError as exc:
        logger.warning(f"[gdrive] Could not set permissions 0600 on token '{token_path}': {exc}")


def _describe_missing_files(creds_path: Path, tok_path: Path) -> str | None:
    """Return a clear message if client secret, token file, or both are missing."""
    creds_missing: bool = not creds_path.is_file()
    token_missing: bool = not tok_path.is_file()

    if creds_missing and token_missing:
        return (
            f"[gdrive] Both OAuth client secret ('{creds_path}') and token file "
            f"('{tok_path}') are missing."
        )
    if creds_missing:
        return f"[gdrive] Missing OAuth2 client secret file at '{creds_path}'."
    if token_missing:
        return f"[gdrive] Missing OAuth2 token file at '{tok_path}'."
    return None


def get_google_service_credentials(
    credentials_path: str | Path | None = None,
    token_path: str | Path | None = None,
    *,
    allow_interactive_login: bool = False,
    force_reauth: bool = False,
) -> Credentials:
    """Return valid OAuth2 credentials for Google Drive.

    Args:
        credentials_path: Path to the OAuth2 client secret JSON file.
            Defaults to GDRIVE_CREDENTIALS_PATH (e.g.
            '<config_dir>/credentials/google/<account>/client_secret.json') or
            '<config_dir>/credentials/google/client_secret.json'.
        token_path: Path to the token file for storing/loading the access token.
            Defaults to GDRIVE_TOKEN_PATH or GDRIVE_ACCOUNT_SUBPATH under
            '<config_dir>/credentials/google/' (e.g. '<account>/gdrive_token.json').
        allow_interactive_login: Whether to allow browser OAuth flow when no
            valid token or refresh token is available. Defaults to False for
            safe non-interactive execution.
        force_reauth: When True (requires allow_interactive_login=True), bypasses
            any cached token and runs the interactive OAuth2 flow to generate a
            fresh token file.

    Returns:
        Credentials: Valid OAuth2 credentials instance.

    Raises:
        ValueError: If force_reauth is True while allow_interactive_login is False.
        FileNotFoundError: If required OAuth files are missing.
        GoogleAuthError: If the token is expired/revoked or authentication fails.
    """
    if force_reauth and not allow_interactive_login:
        raise ValueError("[gdrive] force_reauth=True requires allow_interactive_login=True.")

    creds_path: Path = (
        Path(credentials_path).expanduser() if credentials_path else get_gdrive_credentials_path()
    )
    tok_path: Path = Path(token_path).expanduser() if token_path else get_gdrive_token_path()

    # Scenario 1: client_secret.json and/or gdrive_token.json do not exist.
    if not allow_interactive_login:
        missing_msg: str | None = _describe_missing_files(creds_path, tok_path)
        if missing_msg is not None:
            logger.error(missing_msg)
            raise FileNotFoundError(missing_msg)
    elif not creds_path.is_file():
        missing_creds_msg: str = f"[gdrive] Missing OAuth2 client secret file at '{creds_path}'."
        logger.error(missing_creds_msg)
        raise FileNotFoundError(missing_creds_msg)

    creds: Credentials | None = None
    if not force_reauth and tok_path.is_file():
        try:
            creds = Credentials.from_authorized_user_file(str(tok_path), scopes=SCOPES)
        except Exception as exc:
            if not allow_interactive_login:
                # Scenario 3: token file exists but failed to load/parse.
                err_msg: str = f"[gdrive] Failed to load OAuth2 token from '{tok_path}': {exc}"
                logger.error(err_msg)
                raise GoogleAuthError(err_msg) from exc
            logger.warning(
                f"[gdrive] Existing OAuth2 token at '{tok_path}' could not be parsed ({exc}); "
                "re-authenticating interactively."
            )
            creds = None

    if creds is not None and creds.valid:
        _harden_token_permissions(tok_path)
        return creds

    # Scenario 2: token exists and is expired (or requires refresh).
    if creds is not None and creds.expired:
        if not creds.refresh_token:
            if not allow_interactive_login:
                expired_no_refresh_msg: str = (
                    f"[gdrive] OAuth2 token at '{tok_path}' is expired and has no refresh_token; "
                    "re-authentication is required."
                )
                logger.error(expired_no_refresh_msg)
                raise GoogleAuthError(expired_no_refresh_msg)
            logger.warning(
                f"[gdrive] OAuth2 token at '{tok_path}' is expired and has no refresh_token; "
                "re-authenticating interactively."
            )
            creds = None
        else:
            try:
                creds.refresh(Request())
            except RefreshError as exc:
                if not allow_interactive_login:
                    revoked_msg: str = (
                        f"[gdrive] OAuth2 token at '{tok_path}' is expired or revoked "
                        f"(refresh failed): {exc}"
                    )
                    logger.error(revoked_msg)
                    raise GoogleAuthError(revoked_msg) from exc
                logger.warning(
                    f"[gdrive] OAuth2 token refresh failed at '{tok_path}' ({exc}); "
                    "re-authenticating interactively."
                )
                creds = None
            except Exception as exc:
                # Scenario 3: token expired, refresh failed due to unexpected/transient error.
                refresh_err_msg: str = (
                    f"[gdrive] Authentication error while refreshing OAuth2 token at "
                    f"'{tok_path}': {exc}"
                )
                logger.error(refresh_err_msg)
                raise GoogleAuthError(refresh_err_msg) from exc

        if creds is not None and creds.valid:
            try:
                _write_token_file(tok_path, creds.to_json())
            except Exception as exc:
                write_err_msg: str = (
                    f"[gdrive] Authenticated, but failed to persist refreshed token to "
                    f"'{tok_path}': {exc}"
                )
                logger.error(write_err_msg)
                raise GoogleAuthError(write_err_msg) from exc
            return creds

    # Interactive login path when explicitly enabled.
    if allow_interactive_login:
        try:
            flow: InstalledAppFlow = InstalledAppFlow.from_client_secrets_file(
                str(creds_path), SCOPES
            )
            creds = flow.run_local_server(port=0)
        except Exception as exc:
            flow_err_msg: str = (
                f"[gdrive] Interactive OAuth2 authentication failed using '{creds_path}': {exc}"
            )
            logger.error(flow_err_msg)
            raise GoogleAuthError(flow_err_msg) from exc

        if creds is None or not creds.valid:
            invalid_flow_msg: str = (
                f"[gdrive] Interactive OAuth2 flow completed without valid credentials for "
                f"'{tok_path}'."
            )
            logger.error(invalid_flow_msg)
            raise GoogleAuthError(invalid_flow_msg)

        try:
            _write_token_file(tok_path, creds.to_json())
        except Exception as exc:
            persist_err_msg: str = f"[gdrive] Failed to save OAuth2 token to '{tok_path}': {exc}"
            logger.error(persist_err_msg)
            raise GoogleAuthError(persist_err_msg) from exc

        return creds

    # Scenario 3: token exists and is not flagged as expired, yet authentication/validation failed.
    auth_fail_msg: str = (
        f"[gdrive] Authentication failed for token at '{tok_path}': token is not valid "
        "and non-interactive login is disabled."
    )
    logger.error(auth_fail_msg)
    raise GoogleAuthError(auth_fail_msg)
