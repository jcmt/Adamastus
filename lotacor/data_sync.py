"""Synchronise Adamastus data files from a public Google Drive folder.

The complete public folder is downloaded with gdown into temporary staging.
Files are validated before any local data is replaced.
"""

from __future__ import annotations

import csv
import hashlib
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

import gdown

DRIVE_FOLDER_ID = "1Bqpkz8WXP_r_8ttmztcbuK9P-kBsr75k"
DRIVE_FOLDER_URL = f"https://drive.google.com/drive/folders/{DRIVE_FOLDER_ID}"
EXPECTED_FILES = {
    "lotacor.db",
    "quota_register.csv",
    "quota_legislation.csv",
    "quota_history_status.csv",
    "quota_events.csv",
    "azorean_fleet.csv",
}


class DriveSyncError(RuntimeError):
    """Raised when the shared Drive data cannot be synchronised safely."""


def _file_md5(path: Path) -> str:
    digest = hashlib.md5()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_current(path: Path, staged_path: Path) -> bool:
    """Return whether a downloaded file matches the existing local copy."""
    return path.is_file() and _file_md5(path) == _file_md5(staged_path)


def _find_downloaded_files(staging_dir: Path) -> dict[str, Path]:
    """Find the expected files in the downloaded folder, rejecting ambiguity."""
    found: dict[str, Path] = {}
    for path in staging_dir.rglob("*"):
        if not path.is_file() or path.name not in EXPECTED_FILES:
            continue
        if path.name in found:
            raise DriveSyncError(
                f"Google Drive folder contains more than one file named {path.name}."
            )
        found[path.name] = path

    missing = EXPECTED_FILES - found.keys()
    if missing:
        raise DriveSyncError(
            "The Google Drive folder download did not contain all expected files: "
            + ", ".join(sorted(missing))
            + ". Check that the folder is shared as Anyone with the link – Viewer."
        )
    return found


def _validate_file(path: Path, filename: str) -> None:
    if path.stat().st_size == 0:
        raise DriveSyncError(f"Downloaded file is empty: {filename}")
    if filename.endswith(".csv"):
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            header = next(csv.reader(handle), None)
        if not header:
            raise DriveSyncError(f"CSV file has no header: {filename}")
    elif filename == "lotacor.db":
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as connection:
            result = connection.execute("PRAGMA quick_check").fetchone()
        if not result or result[0] != "ok":
            raise DriveSyncError(
                "Downloaded SQLite database failed PRAGMA quick_check"
            )


def sync_drive_data(
    data_dir: Path,
    folder_id: str = DRIVE_FOLDER_ID,
    api_key: str | None = None,
    timeout: int = 180,
    force: bool = True,
    session: Any | None = None,
    progress_callback: Any | None = None,
) -> dict[str, list[str]]:
    """Download, validate and synchronise all six files from public Drive.

    ``api_key``, ``timeout``, ``force`` and ``session`` are retained for
    backwards compatibility. gdown manages the public folder download.
    Files are staged and validated before local replacement.
    """
    del api_key, force, session
    if not folder_id:
        raise DriveSyncError("Google Drive folder ID is required")

    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    folder_url = f"https://drive.google.com/drive/folders/{folder_id}"
    file_order = ["lotacor.db"] + sorted(EXPECTED_FILES - {"lotacor.db"})
    updated: list[str] = []
    unchanged: list[str] = []

    with tempfile.TemporaryDirectory(prefix="adamastus-drive-") as temp_dir:
        staging_dir = Path(temp_dir)
        if progress_callback:
            progress_callback({
                "stage": "folder_start",
                "file_count": len(file_order),
                "message": "A descarregar a pasta completa do Google Drive...",
            })

        try:
            downloaded = gdown.download_folder(
                url=folder_url,
                output=str(staging_dir) + os.sep,
                quiet=True,
                use_cookies=False,
                timeout=timeout,
                retries=2,
            )
        except Exception as exc:
            raise DriveSyncError(
                "Could not download the public Google Drive folder. "
                "Check that it is shared as Anyone with the link – Viewer. "
                f"Details: {exc}"
            ) from exc

        if downloaded is None:
            raise DriveSyncError(
                "Google Drive did not return any files. Check public folder access."
            )

        staged_files = _find_downloaded_files(staging_dir)
        staged: list[tuple[Path, Path]] = []
        file_count = len(file_order)
        for file_index, filename in enumerate(file_order, start=1):
            temporary_file = staged_files[filename]
            destination = data_dir / filename
            if progress_callback:
                progress_callback({
                    "stage": "file_start",
                    "filename": filename,
                    "file_index": file_index,
                    "file_count": file_count,
                    "destination": str(destination),
                })

            _validate_file(temporary_file, filename)
            staged.append((temporary_file, destination))
            if progress_callback:
                progress_callback({
                    "stage": "file_complete",
                    "filename": filename,
                    "file_index": file_index,
                    "file_count": file_count,
                })

        for temporary_file, destination in staged:
            if _is_current(destination, temporary_file):
                unchanged.append(destination.name)
                continue

            replacement = destination.with_name(destination.name + ".download")
            shutil.copy2(temporary_file, replacement)
            os.replace(replacement, destination)
            updated.append(destination.name)

    if progress_callback:
        database_path = data_dir / "lotacor.db"
        progress_callback({
            "stage": "complete",
            "message": (
                "Sincronização concluída. Base de dados disponível em: "
                f"{database_path}"
            ),
            "file_index": len(file_order),
            "file_count": len(file_order),
        })

    return {"updated": updated, "unchanged": unchanged}
