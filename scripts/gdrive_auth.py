#!/usr/bin/env python3
"""Interactive CLI to generate or renew the Google Drive OAuth2 token.

Runs the Google OAuth2 local-server browser flow using ``client_secret.json``
and writes the token to the resolved token path (``GDRIVE_TOKEN_PATH`` or
``<config_dir>/credentials/google/<account>/gdrive_token.json`` via
``GDRIVE_ACCOUNT_SUBPATH``) with restrictive file permissions (``0600`` on the
token file; ``0700`` on newly created parent/account directories).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path
from stat import S_IMODE

# Ensure workspace root is in sys.path when invoked directly
WORKSPACE_ROOT: Path = Path(__file__).resolve().parent.parent
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))

from core_services.config import get_gdrive_credentials_path, get_gdrive_token_path  # noqa: E402
from core_services.gdrive.gdrive_auth import (  # noqa: E402
    GoogleAuthError,
    get_google_service_credentials,
)
from core_services.logger import logger  # noqa: E402


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments for the Google Drive OAuth2 helper."""
    parser: argparse.ArgumentParser = argparse.ArgumentParser(
        description=(
            "Generate or renew the Google Drive OAuth2 token with restrictive (0600) permissions."
        )
    )
    parser.add_argument(
        "--credentials-path",
        type=Path,
        default=None,
        help=(
            "Path to OAuth2 client_secret.json. Defaults to GDRIVE_CREDENTIALS_PATH or "
            "<config_dir>/credentials/google/<account>/client_secret.json via env."
        ),
    )
    parser.add_argument(
        "--token-path",
        type=Path,
        default=None,
        help=(
            "Path to write the OAuth2 token file. Defaults to GDRIVE_TOKEN_PATH or "
            "<config_dir>/credentials/google/<account>/gdrive_token.json via env."
        ),
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Force a fresh interactive OAuth2 browser login even if a valid token exists.",
    )
    return parser.parse_args(argv)


def run_gdrive_auth(
    credentials_path: Path | None = None,
    token_path: Path | None = None,
    *,
    force: bool = False,
) -> Path:
    """Generate or renew the Google Drive OAuth2 token and return its path.

    Args:
        credentials_path: Optional override for the OAuth2 client secret file.
        token_path: Optional override for the OAuth2 token destination path.
        force: When True, bypasses any valid cached token and forces interactive
            OAuth2 re-authentication.

    Returns:
        Path: Resolved path to the generated or verified OAuth2 token file.

    Raises:
        FileNotFoundError: If the OAuth2 client secret file does not exist.
        GoogleAuthError: If interactive authentication or token persistence fails.
    """
    resolved_creds: Path = (
        credentials_path.expanduser()
        if credentials_path is not None
        else get_gdrive_credentials_path()
    )
    resolved_token: Path = (
        token_path.expanduser() if token_path is not None else get_gdrive_token_path()
    )

    logger.info(f"[gdrive-auth] Using client secrets: '{resolved_creds}'")
    logger.info(f"[gdrive-auth] Target token path: '{resolved_token}'")
    if force:
        logger.info("[gdrive-auth] Force re-authentication enabled; starting interactive OAuth2.")

    get_google_service_credentials(
        credentials_path=resolved_creds,
        token_path=resolved_token,
        allow_interactive_login=True,
        force_reauth=force,
    )

    mode_str: str = "unknown"
    if resolved_token.is_file():
        mode_str = f"{S_IMODE(resolved_token.stat().st_mode):04o}"
    logger.success(
        f"[gdrive-auth] Google Drive OAuth2 token ready at '{resolved_token}' (mode {mode_str})."
    )
    return resolved_token


def main(argv: Sequence[str] | None = None) -> int:
    """Run the Google Drive OAuth2 token CLI and return a POSIX exit code."""
    args: argparse.Namespace = parse_args(argv)
    creds_arg: Path | None = args.credentials_path
    token_arg: Path | None = args.token_path
    force_arg: bool = bool(args.force)

    try:
        run_gdrive_auth(
            credentials_path=creds_arg,
            token_path=token_arg,
            force=force_arg,
        )
    except (FileNotFoundError, GoogleAuthError, ValueError, OSError) as exc:
        logger.error(f"[gdrive-auth] Failed to generate/renew Google Drive OAuth2 token: {exc}")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
