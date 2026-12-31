"""
Service wrapper for Google Drive operations.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Sequence
from pathlib import Path

from google.auth.exceptions import GoogleAuthError as GoogleLibAuthError
from google.auth.exceptions import RefreshError
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload

from core_services.gdrive.gdrive_auth import GoogleAuthError, get_google_service_credentials
from core_services.gdrive.gdrive_helpers import sanitize_gdrive_folder_id
from core_services.gdrive.types import (
    DriveFileListResponse,
    DriveFileResource,
    GoogleDriveClient,
)
from core_services.logger import logger


class GDriveService:
    """Wrapper for Google Drive operations using OAuth2 user credentials."""

    def __init__(
        self,
        credentials_path: str | Path | None = None,
        token_path: str | Path | None = None,
        folder_id: str | None = None,
    ) -> None:
        """Initializes the Google Drive service wrapper.

        Args:
            credentials_path: Path to the OAuth2 credentials JSON file.
                Defaults to GDRIVE_CREDENTIALS_PATH (e.g.
                '<config_dir>/credentials/google/<account>/client_secret.json')
                or '<config_dir>/credentials/google/client_secret.json'.
            token_path: Path to the token file.
                Defaults to GDRIVE_TOKEN_PATH or GDRIVE_ACCOUNT_SUBPATH under
                '<config_dir>/credentials/google/' (e.g. '<account>/gdrive_token.json').
            folder_id: Target Google Drive folder ID for operations.
                       Defaults to GDRIVE_DATA_FOLDER_ID env var.
        """
        resolved_credentials: Path | None = (
            Path(credentials_path).expanduser() if credentials_path else None
        )
        if resolved_credentials is not None and not resolved_credentials.exists():
            raise FileNotFoundError(
                f"[gdrive] Missing Google credentials file: {resolved_credentials}"
            )
        self.credentials_path: str | Path | None = resolved_credentials
        self.token_path: str | Path | None = token_path
        self.folder_id: str | None = folder_id or os.getenv("GDRIVE_DATA_FOLDER_ID")
        self._service: GoogleDriveClient | None = None

    def _get_service(self) -> GoogleDriveClient:
        """Return an authenticated Google Drive API v3 client.

        Lazily loads OAuth2 credentials and builds the Drive v3 service client.
        Initialization and authentication failures are logged with diagnostic
        context and propagated instead of being silently swallowed.

        Returns:
            GoogleDriveClient: Authenticated Google Drive v3 client instance.

        Raises:
            FileNotFoundError: If required OAuth2 credentials or token files are missing.
            GoogleAuthError: If credentials are missing, expired/revoked (e.g.,
                ``invalid_grant``), or fail to load/refresh.
            RuntimeError: If building the Google Drive API discovery client fails.
        """
        if self._service is None:
            try:
                creds = get_google_service_credentials(
                    credentials_path=self.credentials_path,
                    token_path=self.token_path,
                )
            except FileNotFoundError as exc:
                if "[gdrive]" not in str(exc):
                    logger.error(
                        "[gdrive] Missing Google Drive credentials or token file "
                        f"(credentials_path={self.credentials_path!r}, "
                        f"token_path={self.token_path!r}): {exc}"
                    )
                raise
            except GoogleAuthError as exc:
                if "[gdrive]" not in str(exc):
                    logger.error(f"[gdrive] Google Drive authentication failed: {exc}")
                raise
            except RefreshError as exc:
                msg: str = (
                    "[gdrive] OAuth2 token refresh failed "
                    f"(expired or revoked / invalid_grant): {exc}"
                )
                logger.error(msg)
                raise GoogleAuthError(msg) from exc
            except GoogleLibAuthError as exc:
                msg = f"[gdrive] Google Drive credential initialization failed: {exc}"
                logger.error(msg)
                raise GoogleAuthError(msg) from exc

            if not creds:
                msg = "[gdrive] No valid credentials available to initialise Drive client."
                logger.error(msg)
                raise GoogleAuthError(msg)

            try:
                self._service = build("drive", "v3", credentials=creds)
            except Exception as exc:
                msg = f"[gdrive] Failed to build Google Drive service client: {exc}"
                logger.error(msg)
                raise RuntimeError(msg) from exc
        return self._service

    @staticmethod
    def _escape_query_str(val: str) -> str:
        """Escapes backslashes and single quotes for Google Drive search queries."""
        return val.replace("\\", "\\\\").replace("'", "\\'")

    def _format_parents_clause(self, folder_id: str | None) -> str:
        """Validates and formats the parents query clause."""
        target_folder: str | None = folder_id or self.folder_id
        if not target_folder:
            return ""
        clean_folder: str | None = sanitize_gdrive_folder_id(target_folder)
        safe_folder: str = self._escape_query_str(clean_folder or "")
        return f" and '{safe_folder}' in parents"

    @staticmethod
    def _raise_auth_error(context: str, exc: Exception) -> None:
        """Log and raise a normalized GoogleAuthError for mid-request auth failures."""
        msg: str = f"[gdrive] Authentication error while {context}: {exc}"
        logger.error(msg)
        raise GoogleAuthError(msg) from exc

    def _download_media_atomically(
        self,
        service: GoogleDriveClient,
        file_id: str,
        dest: Path,
    ) -> None:
        """Download a remote Drive file to a unique temp file and atomically replace dest."""
        request: object = service.files().get_media(fileId=file_id)
        dest.parent.mkdir(parents=True, exist_ok=True)
        temp_dest: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=dest.parent,
                prefix=f".{dest.name}.",
                suffix=".tmp",
                delete=False,
            ) as fh:
                temp_dest = Path(fh.name)
                downloader: MediaIoBaseDownload = MediaIoBaseDownload(fh, request)
                done: bool = False
                while not done:
                    _, done = downloader.next_chunk()
            temp_dest.replace(dest)
        finally:
            if temp_dest is not None and temp_dest.exists():
                temp_dest.unlink(missing_ok=True)

    def verify_folder_access(self, folder_id: str | None = None) -> bool:
        """Verifies remotely if a Google Drive folder exists and is accessible."""
        service: GoogleDriveClient = self._get_service()

        target_folder: str | None = folder_id or self.folder_id
        if not target_folder:
            return False

        try:
            clean_folder: str | None = sanitize_gdrive_folder_id(target_folder)
            file_metadata: DriveFileResource = (
                service.files().get(fileId=clean_folder, fields="id, mimeType").execute()
            )
            return file_metadata.get("mimeType") == "application/vnd.google-apps.folder"
        except (GoogleAuthError, RefreshError, GoogleLibAuthError) as exc:
            self._raise_auth_error(f"verifying folder '{target_folder}'", exc)
            return False  # unreachable; keeps type checker satisfied
        except Exception as e:
            logger.error(f"[gdrive] Error verifying folder '{target_folder}': {e}")
            return False

    def file_exists(self, file_name: str, folder_id: str | None = None) -> bool:
        """Checks whether a file with the given name exists in Google Drive."""
        service: GoogleDriveClient = self._get_service()
        try:
            safe_name: str = self._escape_query_str(file_name)
            parents_clause: str = self._format_parents_clause(folder_id)
            query: str = f"name = '{safe_name}' and trashed = false{parents_clause}"
            response: DriveFileListResponse = (
                service.files().list(q=query, fields="files(id)").execute()
            )
            return len(response.get("files", [])) > 0
        except (GoogleAuthError, RefreshError, GoogleLibAuthError) as exc:
            self._raise_auth_error(f"checking file '{file_name}'", exc)
            return False
        except Exception as e:
            logger.error(f"[gdrive] Error checking file '{file_name}': {e}")
            return False

    def list_files(self, folder_id: str | None = None, limit: int = 100) -> list[DriveFileResource]:
        """Lists files inside a specific Google Drive folder."""
        service: GoogleDriveClient = self._get_service()
        try:
            parents_clause: str = self._format_parents_clause(folder_id)
            if parents_clause:
                query: str = f"{parents_clause.removeprefix(' and ')} and trashed = false"
            else:
                query = "trashed = false"
            response: DriveFileListResponse = (
                service.files().list(q=query, pageSize=limit, fields="files(id, name)").execute()
            )
            return response.get("files", [])
        except (GoogleAuthError, RefreshError, GoogleLibAuthError) as exc:
            self._raise_auth_error("listing files", exc)
            return []
        except Exception as e:
            logger.error(f"[gdrive] Error listing files: {e}")
            return []

    def upload_file(
        self,
        file_path: str | Path,
        folder_id: str | None = None,
        overwrite: bool = False,
        mime_type: str = "application/octet-stream",
    ) -> str | None:
        """Uploads a local file to Google Drive.

        Validates that the local file exists before initializing the Drive client
        so missing local files are cleanly distinguished from authentication or
        service initialization errors.

        Args:
            file_path: Path to the local file to upload.
            folder_id: Optional destination Google Drive folder ID. Defaults to
                ``self.folder_id``.
            overwrite: When True, updates an existing remote file with the same
                name in the target folder if found.
            mime_type: MIME type for the uploaded media payload.

        Returns:
            The Google Drive file ID string on success, or ``None`` if the local
            file does not exist or a Drive API upload error occurs.

        Raises:
            FileNotFoundError: If OAuth2 credential or token files are missing
                during client initialization.
            GoogleAuthError: If OAuth2 credentials are invalid, expired, or
                revoked (e.g., ``invalid_grant``) during initialization or upload.
            RuntimeError: If building the Google Drive API client fails.
        """
        path: Path = Path(file_path)
        if not path.is_file():
            logger.warning(f"[gdrive] Local file not found or not a regular file: '{path}'.")
            return None

        service: GoogleDriveClient = self._get_service()
        target_folder: str | None = folder_id or self.folder_id
        try:
            media: MediaFileUpload = MediaFileUpload(str(path), mimetype=mime_type, resumable=True)
            clean_folder: str | None = (
                sanitize_gdrive_folder_id(target_folder) if target_folder else None
            )
            if overwrite:
                safe_name: str = self._escape_query_str(path.name)
                parents_clause: str = self._format_parents_clause(clean_folder)
                query: str = f"name = '{safe_name}' and trashed = false{parents_clause}"
                existing_resp: DriveFileListResponse = (
                    service.files().list(q=query, fields="files(id)").execute()
                )
                existing_files: list[DriveFileResource] = existing_resp.get("files", [])
                if existing_files:
                    file_id: str | None = existing_files[0].get("id")
                    if not file_id:
                        logger.error(
                            f"[gdrive] Existing remote entry for '{path.name}' has no file ID."
                        )
                        return None
                    service.files().update(fileId=file_id, media_body=media).execute()
                    logger.info(f"[gdrive] '{path.name}' updated.")
                    return file_id
            file_metadata: dict[str, object] = {
                "name": path.name,
                "parents": [clean_folder] if clean_folder else [],
            }
            created_file: DriveFileResource = (
                service.files().create(body=file_metadata, media_body=media, fields="id").execute()
            )
            created_id: str | None = created_file.get("id")
            if not created_id:
                logger.error(
                    f"[gdrive] Upload response for '{path.name}' did not contain a file ID."
                )
                return None
            logger.success(f"[gdrive] '{path.name}' uploaded successfully.")
            return created_id
        except (GoogleAuthError, RefreshError, GoogleLibAuthError) as exc:
            msg: str = f"[gdrive] Authentication error while uploading '{path.name}': {exc}"
            logger.error(msg)
            raise GoogleAuthError(msg) from exc
        except Exception as e:
            logger.error(f"[gdrive] Upload failed for '{path.name}': {e}")
            return None

    def download_file(
        self,
        file_name: str,
        destination_path: str | Path,
        folder_id: str | None = None,
    ) -> bool:
        """Downloads a file from Google Drive to a local destination path safely and atomically."""
        dest: Path = Path(destination_path)
        service: GoogleDriveClient = self._get_service()
        try:
            safe_name: str = self._escape_query_str(file_name)
            parents_clause: str = self._format_parents_clause(folder_id)
            query: str = f"name = '{safe_name}' and trashed = false{parents_clause}"
            response: DriveFileListResponse = (
                service.files().list(q=query, fields="files(id)").execute()
            )
            files: list[DriveFileResource] = response.get("files", [])
            if not files:
                logger.warning(f"[gdrive] '{file_name}' not found.")
                return False
            first_entry: DriveFileResource = files[0]
            file_id: str | None = first_entry.get("id") if isinstance(first_entry, dict) else None
            if not file_id:
                logger.error(f"[gdrive] Remote entry for '{file_name}' did not contain a file ID.")
                return False
            self._download_media_atomically(service=service, file_id=file_id, dest=dest)
            logger.info(f"[gdrive] '{file_name}' downloaded to '{dest}'.")
            return True
        except (GoogleAuthError, RefreshError, GoogleLibAuthError) as exc:
            self._raise_auth_error(f"downloading '{file_name}'", exc)
            return False
        except Exception as e:
            logger.error(f"[gdrive] Download failed for '{file_name}': {e}")
            return False

    def backup_file(self, file_path: str | Path, folder_id: str | None = None) -> bool:
        """Backs up a local file by overwriting its remote counterpart or creating it if missing."""
        return self.upload_file(file_path, folder_id=folder_id, overwrite=True) is not None

    def sync_files(
        self, file_paths: Sequence[str | Path], direction: str = "pull"
    ) -> dict[str, bool]:
        """Synchronizes a sequence of local files with Google Drive (pull or push).

        Raises:
            ValueError: If direction is not ``"pull"`` or ``"push"``.
            FileNotFoundError: If required OAuth2 credentials or token files are missing.
            GoogleAuthError: If OAuth2 credentials are invalid, expired, or revoked.
        """
        if direction not in ("pull", "push"):
            raise ValueError(f"[gdrive] Invalid direction: {direction}")

        results: dict[str, bool] = {}
        for file_path in file_paths:
            path: Path = Path(file_path)
            try:
                if direction == "pull":
                    results[path.name] = self.download_file(path.name, path)
                else:
                    results[path.name] = self.upload_file(path, overwrite=True) is not None
            except FileNotFoundError, GoogleAuthError, RefreshError, GoogleLibAuthError:
                raise
            except Exception as e:
                logger.error(f"[gdrive] Sync error for {path.name}: {e}")
                results[path.name] = False
        return results

    def get_latest_file_id(
        self, prefix: str = "finances", folder_id: str | None = None
    ) -> str | None:
        """Finds the ID of the most recent file in Google Drive matching the given prefix."""
        service: GoogleDriveClient = self._get_service()

        try:
            safe_prefix: str = self._escape_query_str(prefix)
            parents_clause: str = self._format_parents_clause(folder_id)
            query: str = f"name contains '{safe_prefix}' and trashed = false{parents_clause}"

            response: DriveFileListResponse = (
                service.files()
                .list(
                    q=query,
                    pageSize=10,
                    orderBy="modifiedTime desc",
                    fields="files(id, name, modifiedTime)",
                )
                .execute()
            )

            files: list[DriveFileResource] = response.get("files", [])
            if not files:
                logger.warning(f"[gdrive] No files found matching prefix '{prefix}'.")
                return None

            latest_file: DriveFileResource = files[0]
            file_id: str | None = latest_file.get("id") if isinstance(latest_file, dict) else None
            if not file_id:
                logger.error(f"[gdrive] Latest remote entry for prefix '{prefix}' has no file ID.")
                return None
            file_name: str | None = latest_file.get("name")
            mod_time: str | None = latest_file.get("modifiedTime")
            logger.info(f"[gdrive] Found latest remote file: '{file_name}' (modified: {mod_time})")
            return str(file_id)
        except (GoogleAuthError, RefreshError, GoogleLibAuthError) as exc:
            self._raise_auth_error(f"finding latest file with prefix '{prefix}'", exc)
            return None
        except Exception as e:
            logger.error(f"[gdrive] Error finding latest file with prefix '{prefix}': {e}")
            return None

    def download_latest_file(self, destination_path: str | Path, prefix: str = "finances") -> bool:
        """Downloads the most recent file matching a given prefix
        directly to a local destination path safely and atomically.
        """
        dest: Path = Path(destination_path)
        file_id: str | None = self.get_latest_file_id(prefix=prefix)
        if not file_id:
            return False

        service: GoogleDriveClient = self._get_service()

        try:
            self._download_media_atomically(service=service, file_id=file_id, dest=dest)
            logger.success(f"[gdrive] Successfully downloaded latest remote file to '{dest}'.")
            return True
        except (GoogleAuthError, RefreshError, GoogleLibAuthError) as exc:
            self._raise_auth_error(f"downloading latest file ID '{file_id}'", exc)
            return False
        except Exception as e:
            logger.error(f"[gdrive] Failed to download latest file ID '{file_id}': {e}")
            return False

    def get_file_modified_time(self, file_name: str, folder_id: str | None = None) -> str | None:
        """Gets the modifiedTime of a specific file by name in Google Drive."""
        service: GoogleDriveClient = self._get_service()
        try:
            safe_name: str = self._escape_query_str(file_name)
            parents_clause: str = self._format_parents_clause(folder_id)
            query: str = f"name = '{safe_name}' and trashed = false{parents_clause}"
            response: DriveFileListResponse = (
                service.files()
                .list(q=query, fields="files(id, name, modifiedTime)", pageSize=1)
                .execute()
            )
            files: list[DriveFileResource] = response.get("files", [])
            if not files:
                return None
            mod_time: object = files[0].get("modifiedTime")
            return str(mod_time) if mod_time is not None else None
        except (GoogleAuthError, RefreshError, GoogleLibAuthError) as exc:
            self._raise_auth_error(f"getting modification time for '{file_name}'", exc)
            return None
        except Exception as e:
            logger.error(f"[gdrive] Error getting modification time for '{file_name}': {e}")
            return None
