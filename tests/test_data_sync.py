import csv
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    import gdown
except ImportError:
    gdown = types.ModuleType("gdown")
    gdown.download_folder = None
    sys.modules["gdown"] = gdown

from lotacor.data_sync import (
    EXPECTED_FILES,
    DriveSyncError,
    _find_downloaded_files,
    _is_current,
    _validate_file,
    sync_drive_data,
)


class DataSyncValidationTests(unittest.TestCase):
    def test_valid_csv_is_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.csv"
            path.write_text("name,value\nA,1\n", encoding="utf-8")
            _validate_file(path, "sample.csv")

    def test_valid_sqlite_database_is_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "lotacor.db"
            with sqlite3.connect(path) as connection:
                connection.execute("CREATE TABLE sample (id INTEGER)")
            _validate_file(path, "lotacor.db")

    def test_invalid_sqlite_database_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "lotacor.db"
            path.write_text("not a database", encoding="utf-8")
            with self.assertRaises(sqlite3.DatabaseError):
                _validate_file(path, "lotacor.db")


    def test_finds_expected_files_in_downloaded_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            for filename in EXPECTED_FILES:
                (folder / filename).write_text("header\n", encoding="utf-8")
            files = _find_downloaded_files(folder)
            self.assertEqual(set(files), EXPECTED_FILES)

    def test_missing_downloaded_file_raises_clear_error(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "lotacor.db").write_text("placeholder", encoding="utf-8")
            with self.assertRaisesRegex(DriveSyncError, "azorean_fleet.csv"):
                _find_downloaded_files(folder)

    def test_sync_downloads_folder_and_replaces_changed_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            staging = root / "staging"
            data_dir = root / "data"
            staging.mkdir()
            for filename in EXPECTED_FILES:
                target = staging / filename
                if filename == "lotacor.db":
                    with sqlite3.connect(target) as connection:
                        connection.execute("CREATE TABLE sample (id INTEGER)")
                else:
                    target.write_text("name,value\nA,1\n", encoding="utf-8")

            def fake_download_folder(**kwargs):
                import shutil
                self.assertNotIn("remaining_ok", kwargs)
                self.assertEqual(kwargs["url"], (
                    "https://drive.google.com/drive/folders/"
                    "1Bqpkz8WXP_r_8ttmztcbuK9P-kBsr75k"
                ))
                for source in staging.iterdir():
                    shutil.copy2(source, Path(kwargs["output"]) / source.name)
                return [str(Path(kwargs["output"]) / name) for name in EXPECTED_FILES]

            with patch("lotacor.data_sync.gdown.download_folder", side_effect=fake_download_folder):
                result = sync_drive_data(data_dir)

            self.assertEqual(set(result["updated"]), EXPECTED_FILES)
            self.assertEqual(
                {path.name for path in data_dir.iterdir()}, EXPECTED_FILES
            )

    def test_local_copy_is_current_when_content_matches(self):
        with tempfile.TemporaryDirectory() as directory:
            local = Path(directory) / "local.csv"
            staged = Path(directory) / "staged.csv"
            local.write_text("a,b\n1,2\n", encoding="utf-8")
            staged.write_text("a,b\n1,2\n", encoding="utf-8")
            self.assertTrue(_is_current(local, staged))

    def test_local_copy_is_not_current_when_content_differs(self):
        with tempfile.TemporaryDirectory() as directory:
            local = Path(directory) / "local.csv"
            staged = Path(directory) / "staged.csv"
            local.write_text("a,b\n1,2\n", encoding="utf-8")
            staged.write_text("a,b\n1,3\n", encoding="utf-8")
            self.assertFalse(_is_current(local, staged))


if __name__ == "__main__":
    unittest.main()
