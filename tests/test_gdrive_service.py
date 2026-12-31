from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from google.auth.exceptions import GoogleAuthError as GoogleLibAuthError
from google.auth.exceptions import RefreshError

from core_services.gdrive.gdrive_auth import GoogleAuthError
from core_services.gdrive.gdrive_service import GDriveService


@pytest.fixture
def service(tmp_path: Path) -> GDriveService:
    return GDriveService(folder_id="folder-123")


@pytest.fixture
def mock_drive(service: GDriveService) -> MagicMock:
    mock_api: MagicMock = MagicMock()
    service._service = mock_api
    return mock_api


def test_raises_when_credentials_file_missing(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        GDriveService(credentials_path=tmp_path / "missing.json")


def test_uses_env_var_for_folder_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GDRIVE_DATA_FOLDER_ID", "env-folder-id")
    svc: GDriveService = GDriveService()
    assert svc.folder_id == "env-folder-id"


def test_folder_id_param_takes_precedence_over_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GDRIVE_DATA_FOLDER_ID", "env-folder-id")
    svc: GDriveService = GDriveService(folder_id="explicit-id")
    assert svc.folder_id == "explicit-id"


def test_verify_folder_access_returns_true_for_valid_folder(
    service: GDriveService, mock_drive: MagicMock
) -> None:
    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.get().execute.return_value = {
        "id": "folder-123",
        "mimeType": "application/vnd.google-apps.folder",
    }
    assert service.verify_folder_access("folder-123") is True


def test_verify_folder_access_returns_false_for_non_folder(
    service: GDriveService, mock_drive: MagicMock
) -> None:
    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.get().execute.return_value = {
        "id": "file-id",
        "mimeType": "text/plain",
    }
    assert service.verify_folder_access("folder-123") is False


def test_verify_folder_access_returns_false_on_exception(
    service: GDriveService, mock_drive: MagicMock
) -> None:
    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.get().execute.side_effect = Exception("API error")
    assert service.verify_folder_access("folder-123") is False


def test_file_exists_returns_true_when_found(service: GDriveService, mock_drive: MagicMock) -> None:
    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.list().execute.return_value = {"files": [{"id": "file-id"}]}
    assert service.file_exists("report.csv") is True


def test_file_exists_returns_false_when_not_found(
    service: GDriveService, mock_drive: MagicMock
) -> None:
    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.list().execute.return_value = {"files": []}
    assert service.file_exists("report.csv") is False


def test_list_files_returns_list(service: GDriveService, mock_drive: MagicMock) -> None:
    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.list().execute.return_value = {
        "files": [{"id": "1", "name": "a.csv"}, {"id": "2", "name": "b.csv"}]
    }
    result = service.list_files()
    assert len(result) == 2
    assert result[0]["name"] == "a.csv"


def test_upload_file_returns_none_when_file_missing(service: GDriveService) -> None:
    assert service.upload_file("/tmp/__nonexistent__.csv") is None


def test_upload_file_returns_file_id_on_success(
    service: GDriveService, mock_drive: MagicMock, tmp_path: Path
) -> None:
    f: Path = tmp_path / "data.csv"
    f.write_text("a,b,c", encoding="utf-8")
    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.create().execute.return_value = {"id": "new-file-id"}
    result = service.upload_file(f)
    assert result == "new-file-id"


def test_backup_file_returns_true_on_success(
    service: GDriveService, mock_drive: MagicMock, tmp_path: Path
) -> None:
    f: Path = tmp_path / "backup.csv"
    f.write_text("data", encoding="utf-8")
    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.list().execute.return_value = {"files": []}
    files_mock.create().execute.return_value = {"id": "backup-id"}
    assert service.backup_file(f) is True


def test_download_file_returns_false_when_not_found(
    service: GDriveService, mock_drive: MagicMock, tmp_path: Path
) -> None:
    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.list().execute.return_value = {"files": []}
    assert service.download_file("missing.csv", tmp_path / "out.csv") is False


def test_sync_files_push(service: GDriveService, mock_drive: MagicMock, tmp_path: Path) -> None:
    f: Path = tmp_path / "file.csv"
    f.write_text("data", encoding="utf-8")
    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.list().execute.return_value = {"files": []}
    files_mock.create().execute.return_value = {"id": "sync-id"}
    results = service.sync_files([f], direction="push")
    assert results[f.name] is True


def test_sync_files_invalid_direction(
    service: GDriveService, mock_drive: MagicMock, tmp_path: Path
) -> None:
    f: Path = tmp_path / "file.csv"
    f.write_text("data", encoding="utf-8")
    with pytest.raises(ValueError, match=r"Invalid direction"):
        service.sync_files([f], direction="sideways")
    with pytest.raises(ValueError, match=r"Invalid direction"):
        service.sync_files([], direction="sideways")


def test_sync_files_propagates_auth_and_file_not_found_errors(tmp_path: Path) -> None:
    """Verifies sync_files does not mask FileNotFoundError or GoogleAuthError."""
    f: Path = tmp_path / "file.csv"
    f.write_text("data", encoding="utf-8")
    svc: GDriveService = GDriveService()

    with (
        patch.object(svc, "_get_service", side_effect=GoogleAuthError("revoked")),
        pytest.raises(GoogleAuthError, match="revoked"),
    ):
        svc.sync_files([f], direction="push")

    with (
        patch.object(svc, "_get_service", side_effect=FileNotFoundError("missing secret")),
        pytest.raises(FileNotFoundError, match="missing secret"),
    ):
        svc.sync_files([f], direction="pull")


def test_mid_request_auth_errors_propagate_across_drive_methods(
    service: GDriveService, mock_drive: MagicMock, tmp_path: Path
) -> None:
    """Verifies mid-request RefreshError propagates as GoogleAuthError across Drive methods."""
    files_mock: MagicMock = mock_drive.files.return_value
    refresh_err: RefreshError = RefreshError("invalid_grant")  # type: ignore[no-untyped-call]

    files_mock.get.side_effect = refresh_err
    with pytest.raises(GoogleAuthError):
        service.verify_folder_access("folder-1")

    files_mock.list.side_effect = refresh_err
    with pytest.raises(GoogleAuthError):
        service.file_exists("a.txt")
    with pytest.raises(GoogleAuthError):
        service.list_files()
    with pytest.raises(GoogleAuthError):
        service.download_file("a.txt", tmp_path / "a.txt")
    with pytest.raises(GoogleAuthError):
        service.get_latest_file_id()
    with pytest.raises(GoogleAuthError):
        service.get_file_modified_time("a.txt")

    files_mock.list.side_effect = None
    files_mock.get_media.side_effect = refresh_err
    with (
        patch.object(service, "get_latest_file_id", return_value="id-1"),
        pytest.raises(GoogleAuthError),
    ):
        service.download_latest_file(tmp_path / "latest.db")


def test_init_expands_tilde_credentials_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verifies GDriveService.__init__ expands '~' before validating credentials_path."""
    monkeypatch.setenv("HOME", str(tmp_path))
    creds_file: Path = tmp_path / "client_secret.json"
    creds_file.write_text("{}", encoding="utf-8")

    svc: GDriveService = GDriveService(credentials_path="~/client_secret.json")
    assert svc.credentials_path == creds_file


def test_download_and_latest_guard_missing_file_id(
    service: GDriveService, mock_drive: MagicMock, tmp_path: Path
) -> None:
    """Verifies malformed Drive responses lacking 'id' return False/None cleanly."""
    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.list().execute.return_value = {"files": [{"name": "no-id.csv"}]}

    assert service.download_file("no-id.csv", tmp_path / "out.csv") is False
    assert service.get_latest_file_id(prefix="no-id") is None


def test_file_exists_query_string_format(service: GDriveService, mock_drive: MagicMock) -> None:
    """Kills mutants that modify query syntax or trashed flag."""
    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.list().execute.return_value = {"files": []}
    service.file_exists("test'file.txt", folder_id="folder-999")

    called_kwargs = files_mock.list.call_args[1]
    expected_query: str = r"name = 'test\'file.txt' and trashed = false and 'folder-999' in parents"
    assert called_kwargs["q"] == expected_query


def test_upload_file_overwrite_branch_updates_existing(
    service: GDriveService, mock_drive: MagicMock, tmp_path: Path
) -> None:
    """Validates the overwrite path where file already exists."""
    f: Path = tmp_path / "existing.txt"
    f.write_text("content", encoding="utf-8")

    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.list().execute.return_value = {"files": [{"id": "remote-file-id"}]}
    files_mock.update.return_value.execute.return_value = {"id": "remote-file-id"}

    res = service.upload_file(f, overwrite=True)

    assert res == "remote-file-id"
    files_mock.update.assert_called_once()
    files_mock.create.assert_not_called()


def test_download_file_chunk_loop_and_write(
    service: GDriveService, mock_drive: MagicMock, tmp_path: Path
) -> None:
    """Ensures chunk iterations and byte writing are executed."""
    target_out: Path = tmp_path / "downloaded.bin"
    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.list().execute.return_value = {"files": [{"id": "remote-id"}]}

    with patch("core_services.gdrive.gdrive_service.MediaIoBaseDownload") as mock_downloader_cls:
        downloader_inst: MagicMock = MagicMock()
        downloader_inst.next_chunk.side_effect = [(None, False), (None, True)]
        mock_downloader_cls.return_value = downloader_inst

        success: bool = service.download_file("file.bin", target_out)

        assert success is True
        assert target_out.exists()


def test_sync_files_pull_success(
    service: GDriveService, mock_drive: MagicMock, tmp_path: Path
) -> None:
    """Covers the pull branch of sync_files."""
    target_file: Path = tmp_path / "pulled.csv"
    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.list().execute.return_value = {"files": [{"id": "id-123"}]}

    with patch("core_services.gdrive.gdrive_service.MediaIoBaseDownload") as mock_downloader_cls:
        downloader_inst: MagicMock = MagicMock()
        downloader_inst.next_chunk.return_value = (None, True)
        mock_downloader_cls.return_value = downloader_inst

        results: dict[str, bool] = service.sync_files([target_file], direction="pull")

    assert results[target_file.name] is True


def test_get_service_propagates_auth_exception(tmp_path: Path) -> None:
    """Verifies _get_service propagates credential errors instead of swallowing them."""
    svc: GDriveService = GDriveService()
    auth_err: GoogleAuthError = GoogleAuthError("Token expired or revoked")
    with (
        patch(
            "core_services.gdrive.gdrive_service.get_google_service_credentials",
            side_effect=auth_err,
        ),
        pytest.raises(GoogleAuthError, match=r"Token expired or revoked"),
    ):
        svc._get_service()


def test_operations_raise_when_get_service_fails_auth(tmp_path: Path) -> None:
    """Verifies operations propagate auth failures rather than failing silently."""
    svc: GDriveService = GDriveService(folder_id=None)
    auth_err: GoogleAuthError = GoogleAuthError("Missing token")
    upload_file_path: Path = tmp_path / "any.txt"
    upload_file_path.write_text("content", encoding="utf-8")

    with patch.object(svc, "_get_service", side_effect=auth_err):
        with pytest.raises(GoogleAuthError):
            svc.verify_folder_access()
        with pytest.raises(GoogleAuthError):
            svc.file_exists("test.csv")
        with pytest.raises(GoogleAuthError):
            svc.list_files()
        with pytest.raises(GoogleAuthError):
            svc.upload_file(upload_file_path)
        with pytest.raises(GoogleAuthError):
            svc.download_file("test.csv", tmp_path / "out.txt")


def test_service_operations_handle_api_exceptions(
    service: GDriveService, mock_drive: MagicMock, tmp_path: Path
) -> None:
    """Ensures robust exception handling across all CRUD operations."""
    files_mock: MagicMock = mock_drive.files.return_value
    f: Path = tmp_path / "upload.bin"
    f.write_text("dummy", encoding="utf-8")

    # file_exists exception path
    files_mock.list.side_effect = RuntimeError("API down")
    assert service.file_exists("upload.bin") is False

    # list_files exception path
    assert service.list_files() == []

    # upload_file exception path
    files_mock.create.side_effect = RuntimeError("Write forbidden")
    assert service.upload_file(f) is None

    # download_file exception path
    files_mock.list.side_effect = None
    files_mock.list().execute.return_value = {"files": [{"id": "id-123"}]}
    files_mock.get_media.side_effect = RuntimeError("Stream broken")
    assert service.download_file("upload.bin", tmp_path / "dest.bin") is False


def test_upload_file_parent_folder_metadata_injection(
    service: GDriveService, mock_drive: MagicMock, tmp_path: Path
) -> None:
    """Anti-mutation check for parents folder metadata."""
    f: Path = tmp_path / "report.pdf"
    f.write_text("data", encoding="utf-8")
    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.create().execute.return_value = {"id": "created-id"}

    service.upload_file(f, folder_id="custom-folder-777")
    create_kwargs = files_mock.create.call_args[1]
    assert create_kwargs["body"] == {
        "name": "report.pdf",
        "parents": ["custom-folder-777"],
    }


def test_gdrive_service_additional_methods(tmp_path: Path) -> None:
    svc: GDriveService = GDriveService(folder_id="f123")

    # 1. verify folder access when target folder is None
    svc_no_folder: GDriveService = GDriveService(folder_id=None)
    with patch.object(svc_no_folder, "_get_service", return_value=MagicMock()):
        assert svc_no_folder.verify_folder_access(folder_id=None) is False

    # 2. get_latest_file_id
    mock_drive: MagicMock = MagicMock()
    with patch.object(svc, "_get_service", return_value=mock_drive):
        mock_drive.files().list().execute.return_value = {"files": []}
        assert svc.get_latest_file_id() is None

        mock_drive.files().list().execute.return_value = {
            "files": [{"id": "id-latest", "name": "finances-2026.db", "modifiedTime": "2026-01-01"}]
        }
        assert svc.get_latest_file_id() == "id-latest"

        mock_drive.files().list.side_effect = RuntimeError("API error")
        assert svc.get_latest_file_id() is None

    # 3. download_latest_file
    with patch.object(svc, "get_latest_file_id", return_value=None):
        assert svc.download_latest_file(tmp_path / "out.db") is False

    mock_drive_media: MagicMock = MagicMock()
    mock_drive_media.files().get_media.side_effect = RuntimeError("Media error")
    with (
        patch.object(svc, "get_latest_file_id", return_value="id-123"),
        patch.object(svc, "_get_service", return_value=mock_drive_media),
    ):
        assert svc.download_latest_file(tmp_path / "out.db") is False

    # 4. get_file_modified_time
    mock_drive_meta: MagicMock = MagicMock()
    with patch.object(svc, "_get_service", return_value=mock_drive_meta):
        mock_drive_meta.files().list().execute.return_value = {"files": []}
        assert svc.get_file_modified_time("finances.db") is None

        mock_drive_meta.files().list().execute.return_value = {
            "files": [{"modifiedTime": "2026-11-19T20:00:00Z"}]
        }
        assert svc.get_file_modified_time("finances.db") == "2026-11-19T20:00:00Z"

        mock_drive_meta.files().list.side_effect = RuntimeError("Lookup failed")
        assert svc.get_file_modified_time("finances.db") is None


def test_get_service_raises_when_creds_none(tmp_path: Path) -> None:
    """Verifies _get_service raises GoogleAuthError if credentials helper returns None."""
    svc: GDriveService = GDriveService()
    with (
        patch(
            "core_services.gdrive.gdrive_service.get_google_service_credentials", return_value=None
        ),
        pytest.raises(GoogleAuthError, match=r"No valid credentials available"),
    ):
        svc._get_service()


def test_get_service_build_success(tmp_path: Path) -> None:
    """Verifies _get_service builds and caches the Drive v3 client when credentials are valid."""
    svc: GDriveService = GDriveService()
    mock_creds: MagicMock = MagicMock()
    with (
        patch(
            "core_services.gdrive.gdrive_service.get_google_service_credentials",
            return_value=mock_creds,
        ),
        patch("core_services.gdrive.gdrive_service.build") as mock_build,
    ):
        mock_client: MagicMock = MagicMock()
        mock_build.return_value = mock_client
        assert svc._get_service() == mock_client
        mock_build.assert_called_once_with("drive", "v3", credentials=mock_creds)


def test_list_files_root_without_folder_id(service: GDriveService, mock_drive: MagicMock) -> None:
    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.list().execute.return_value = {"files": []}
    service.folder_id = None
    result = service.list_files(folder_id=None)
    assert result == []
    called_kwargs = files_mock.list.call_args[1]
    assert called_kwargs["q"] == "trashed = false"


def test_download_latest_file_success_atomic_swap(
    service: GDriveService, mock_drive: MagicMock, tmp_path: Path
) -> None:
    target_out: Path = tmp_path / "latest.db"
    files_mock: MagicMock = mock_drive.files.return_value

    with (
        patch.object(service, "get_latest_file_id", return_value="id-latest-999"),
        patch("core_services.gdrive.gdrive_service.MediaIoBaseDownload") as mock_downloader_cls,
    ):
        downloader_mock: MagicMock = MagicMock()
        downloader_mock.next_chunk.return_value = (None, True)
        mock_downloader_cls.return_value = downloader_mock

        assert service.download_latest_file(target_out) is True
        assert target_out.exists()
        files_mock.get_media.assert_called_once_with(fileId="id-latest-999")
        temp_files: list[Path] = list(tmp_path.glob("*.tmp.*"))
        assert len(temp_files) == 0


def test_download_latest_file_cleanup_on_exception(
    service: GDriveService, mock_drive: MagicMock, tmp_path: Path
) -> None:
    target_out: Path = tmp_path / "latest_failed.db"

    with (
        patch.object(service, "get_latest_file_id", return_value="id-latest-999"),
        patch("core_services.gdrive.gdrive_service.MediaIoBaseDownload") as mock_downloader_cls,
    ):
        downloader_mock: MagicMock = MagicMock()
        downloader_mock.next_chunk.side_effect = RuntimeError("Network stream error")
        mock_downloader_cls.return_value = downloader_mock

        assert service.download_latest_file(target_out) is False
        assert not target_out.exists()
        temp_files: list[Path] = list(tmp_path.glob("*.tmp.*"))
        assert len(temp_files) == 0


def test_download_file_cleanup_on_exception(
    service: GDriveService, mock_drive: MagicMock, tmp_path: Path
) -> None:
    target_out: Path = tmp_path / "failed.db"
    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.list().execute.return_value = {"files": [{"id": "id-download-123"}]}

    with patch("core_services.gdrive.gdrive_service.MediaIoBaseDownload") as mock_downloader_cls:
        downloader_mock: MagicMock = MagicMock()
        downloader_mock.next_chunk.side_effect = RuntimeError("Download interrupted")
        mock_downloader_cls.return_value = downloader_mock

        assert service.download_file("failed.db", target_out) is False
        assert not target_out.exists()
        temp_files: list[Path] = list(tmp_path.glob("*.tmp.*"))
        assert len(temp_files) == 0


def test_get_service_raises_file_not_found_for_missing_token(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verifies _get_service raises FileNotFoundError and logs when token file is missing."""
    creds_file: Path = tmp_path / "client_secret.json"
    creds_file.write_text('{"installed": {"client_id": "123"}}', encoding="utf-8")
    missing_token: Path = tmp_path / "missing_token.json"

    svc: GDriveService = GDriveService(
        credentials_path=creds_file,
        token_path=missing_token,
    )
    with pytest.raises(FileNotFoundError, match=r"Missing OAuth2 token file"):
        svc._get_service()

    captured = capsys.readouterr()
    assert "Missing OAuth2 token file" in captured.err
    assert svc._service is None


def test_get_service_logs_bare_file_not_found_and_reraises() -> None:
    """Verifies _get_service logs diagnostic context on bare FileNotFoundError."""
    svc: GDriveService = GDriveService()
    with (
        patch(
            "core_services.gdrive.gdrive_service.get_google_service_credentials",
            side_effect=FileNotFoundError("token.json not found"),
        ),
        pytest.raises(FileNotFoundError, match=r"token\.json not found"),
    ):
        svc._get_service()


def test_get_service_wraps_invalid_grant_refresh_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verifies _get_service handles invalid_grant RefreshError from real auth helper."""
    creds_file: Path = tmp_path / "client_secret.json"
    creds_file.write_text('{"installed": {"client_id": "123"}}', encoding="utf-8")
    token_file: Path = tmp_path / "gdrive_token.json"
    token_file.write_text("{}", encoding="utf-8")

    mock_creds: MagicMock = MagicMock()
    mock_creds.valid = False
    mock_creds.expired = True
    mock_creds.refresh_token = "revoked-refresh-token"  # noqa: S105
    mock_creds.refresh.side_effect = RefreshError(
        "invalid_grant: Token has been expired or revoked."
    )  # type: ignore[no-untyped-call]

    svc: GDriveService = GDriveService(
        credentials_path=creds_file,
        token_path=token_file,
    )
    with (
        patch(
            "core_services.gdrive.gdrive_auth.Credentials.from_authorized_user_file",
            return_value=mock_creds,
        ),
        pytest.raises(GoogleAuthError, match=r"expired or revoked"),
    ):
        svc._get_service()

    captured = capsys.readouterr()
    assert "invalid_grant" in captured.err
    assert svc._service is None


def test_get_service_wraps_direct_refresh_and_google_lib_auth_errors(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verifies _get_service converts direct google.auth exceptions to GoogleAuthError."""
    svc: GDriveService = GDriveService()
    refresh_msg: str = "invalid_grant: Bad Request"
    refresh_err: RefreshError = RefreshError(refresh_msg)  # type: ignore[no-untyped-call]
    with (
        patch(
            "core_services.gdrive.gdrive_service.get_google_service_credentials",
            side_effect=refresh_err,
        ),
        pytest.raises(GoogleAuthError, match=r"invalid_grant"),
    ):
        svc._get_service()

    captured = capsys.readouterr()
    assert "OAuth2 token refresh failed" in captured.err

    auth_msg: str = "malformed credentials"
    auth_err: GoogleLibAuthError = GoogleLibAuthError(auth_msg)  # type: ignore[no-untyped-call]
    with (
        patch(
            "core_services.gdrive.gdrive_service.get_google_service_credentials",
            side_effect=auth_err,
        ),
        pytest.raises(GoogleAuthError, match=r"malformed credentials"),
    ):
        svc._get_service()


def test_get_service_raises_runtime_error_when_build_fails(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verifies _get_service raises RuntimeError and leaves cache empty if build() fails."""
    svc: GDriveService = GDriveService()
    mock_creds: MagicMock = MagicMock()
    with (
        patch(
            "core_services.gdrive.gdrive_service.get_google_service_credentials",
            return_value=mock_creds,
        ),
        patch(
            "core_services.gdrive.gdrive_service.build",
            side_effect=OSError("discovery timeout"),
        ),
        pytest.raises(RuntimeError, match=r"Failed to build Google Drive service client"),
    ):
        svc._get_service()

    captured = capsys.readouterr()
    assert "Failed to build Google Drive service client" in captured.err
    assert svc._service is None


def test_upload_file_missing_local_file_skips_service_init(
    service: GDriveService, tmp_path: Path
) -> None:
    """Verifies missing local file returns None without invoking _get_service()."""
    missing: Path = tmp_path / "missing.json"
    with patch.object(service, "_get_service") as mock_get_service:
        result: str | None = service.upload_file(missing)

    assert result is None
    mock_get_service.assert_not_called()


def test_upload_file_directory_path_returns_none_without_service_init(
    service: GDriveService, tmp_path: Path
) -> None:
    """Verifies passing a directory instead of a file returns None cleanly."""
    directory: Path = tmp_path / "subdir"
    directory.mkdir()
    with patch.object(service, "_get_service") as mock_get_service:
        result: str | None = service.upload_file(directory)

    assert result is None
    mock_get_service.assert_not_called()


def test_upload_file_does_not_mask_auth_init_failure(
    service: GDriveService, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Verifies upload_file propagates auth init error without logging generic upload failure."""
    local_file: Path = tmp_path / "portfolio.json"
    local_file.write_text('{"ok": true}', encoding="utf-8")

    with (
        patch.object(
            service,
            "_get_service",
            side_effect=GoogleAuthError("[gdrive] OAuth2 token expired (invalid_grant)"),
        ),
        pytest.raises(GoogleAuthError, match=r"invalid_grant"),
    ):
        service.upload_file(local_file, overwrite=True)

    captured = capsys.readouterr()
    assert "Upload failed for" not in captured.err


def test_upload_file_raises_google_auth_error_on_mid_upload_refresh_error(
    service: GDriveService,
    mock_drive: MagicMock,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verifies mid-request RefreshError during upload raises GoogleAuthError clearly."""
    local_file: Path = tmp_path / "finances.db"
    local_file.write_bytes(b"sqlite")
    files_mock: MagicMock = mock_drive.files.return_value
    err_msg: str = "invalid_grant: Token has been revoked."
    refresh_err: RefreshError = RefreshError(err_msg)  # type: ignore[no-untyped-call]
    files_mock.create().execute.side_effect = refresh_err

    with pytest.raises(GoogleAuthError, match=r"Authentication error while uploading"):
        service.upload_file(local_file)

    captured = capsys.readouterr()
    assert "Authentication error while uploading" in captured.err
    assert "Upload failed for" not in captured.err


def test_upload_file_returns_none_when_api_response_missing_id(
    service: GDriveService,
    mock_drive: MagicMock,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Verifies missing file ID in Drive API create response logs error and returns None."""
    local_file: Path = tmp_path / "data.json"
    local_file.write_text("{}", encoding="utf-8")
    files_mock: MagicMock = mock_drive.files.return_value
    files_mock.create().execute.return_value = {}

    result: str | None = service.upload_file(local_file)

    assert result is None
    captured = capsys.readouterr()
    assert "did not contain a file ID" in captured.err
    assert "uploaded successfully" not in captured.out
