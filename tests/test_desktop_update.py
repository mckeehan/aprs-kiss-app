"""The app's own update on Windows: the installer found in the release, downloaded only for the built app, run
silently into the app's folder only when asked (the install itself needs a real Windows release)."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aprs_kiss_app import android_update, desktop_update, updates


def release(assets):
    return {"tag_name": "v9.9.9-beta", "html_url": "https://x/r", "assets": assets}


class FetchTest(unittest.TestCase):
    def test_windows_installer_in_the_release(self):
        assets = [
            {"name": "aprs-kiss-9.9.9-android.apk", "browser_download_url": "https://x/a.apk",
             "digest": "sha256:aa", "size": 5},
            {"name": "aprs-kiss-9.9.9-windows-x64.zip", "browser_download_url": "https://x/w.zip"},
            {"name": "aprs-kiss-9.9.9-windows-x64-setup.exe", "browser_download_url": "https://x/w-setup.exe",
             "digest": "sha256:bb", "size": 7},
        ]
        with mock.patch.object(updates, "_get", return_value=release(assets)):
            found = updates.fetch_latest()
        self.assertEqual(found, ("9.9.9 beta", "https://x/r", "https://x/a.apk", "sha256:aa", 5,
                                 "https://x/w-setup.exe", "sha256:bb", 7, "", "", 0))

    def test_no_installer(self):
        with mock.patch.object(updates, "_get", return_value=release([])):
            self.assertEqual(updates.fetch_latest()[5:8], ("", "", 0))

    def test_saved_in_the_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            found = ("9.9.9", "https://x", "", "", 0, "https://x/s-setup.exe", "sha256:cc", 9)
            with mock.patch.object(updates, "fetch_latest", return_value=found):
                updates.check(Path(tmp), force=True)
            st = updates.load(Path(tmp))
            self.assertEqual((st.win_url, st.win_sha256, st.win_size), ("https://x/s-setup.exe", "sha256:cc", 9))


class AppFolderTest(unittest.TestCase):
    def test_only_the_built_app(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            exe = folder / "aprs-kiss.exe"
            with mock.patch.object(desktop_update, "_process_exe", return_value=exe):
                self.assertIsNone(desktop_update.app_folder())  # no Flutter next to it
                (folder / "flutter_windows.dll").write_bytes(b"")
                self.assertEqual(desktop_update.app_folder(), folder)
            with mock.patch.object(desktop_update, "_process_exe", return_value=folder / "python.exe"):
                self.assertIsNone(desktop_update.app_folder())  # run from Python
            with mock.patch.object(desktop_update, "_process_exe", return_value=None):
                self.assertIsNone(desktop_update.app_folder())  # not Windows

    def test_available(self):
        st = updates.UpdateState(latest="999.0", win_url="https://x/s-setup.exe", win_sha256="sha256:cc")
        with mock.patch.object(desktop_update, "app_folder", return_value=Path("C:/app")):
            self.assertTrue(desktop_update.available(st))
            self.assertFalse(desktop_update.available(updates.UpdateState(latest="999.0")))
            # no SHA-256 published: not run unchecked, the release page instead
            self.assertFalse(desktop_update.available(updates.UpdateState(latest="999.0", win_url="https://x/s-setup.exe")))
            self.assertFalse(desktop_update.available(updates.UpdateState(latest="0.0.1", win_url="https://x")))
        with mock.patch.object(desktop_update, "app_folder", return_value=None):
            self.assertFalse(desktop_update.available(st))


class InstallerTest(unittest.TestCase):
    def test_silent_into_the_app_folder_and_restart(self):
        args = desktop_update.installer_args(Path("C:/t/a-setup.exe"), Path("C:/Apps/APRS & Packet"))
        self.assertEqual(args[0], str(Path("C:/t/a-setup.exe")))
        self.assertIn("/SILENT", args)
        self.assertIn("/CLOSEAPPLICATIONS", args)
        self.assertIn(f"/DIR={Path('C:/Apps/APRS & Packet')}", args)
        self.assertIn("/RESTARTAPP=1", args)

    def test_clean_keeps_only_a_newer_installer(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            old = folder / "aprs-kiss-0.0.1-windows-x64-setup.exe"
            new = folder / "aprs-kiss-999.0.0-windows-x64-setup.exe"
            part = folder / "aprs-kiss-999.0.1-windows-x64-setup.exe.part"
            other = folder / "notes.txt"
            for p in (old, new, part, other):
                p.write_bytes(b"x")
            desktop_update.clean(folder)
            self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted([new.name, other.name]))
            desktop_update.clean(folder / "missing")  # no folder: nothing to do

    def test_download_name_must_be_the_installer(self):
        with self.assertRaises(android_update.UpdateError):
            android_update.apk_name("https://x/v1/aprs-kiss-1.0-android.apk", desktop_update.SUFFIX)
        self.assertEqual(android_update.apk_name("https://x/v1/aprs-kiss-1.0-windows-x64-setup.exe?a=1",
                                                 desktop_update.SUFFIX), "aprs-kiss-1.0-windows-x64-setup.exe")

    def test_reuses_a_checked_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            name = "aprs-kiss-9.9.9-windows-x64-setup.exe"
            (folder / name).write_bytes(b"installer")
            sha = "sha256:" + hashlib.sha256(b"installer").hexdigest()
            path = android_update.download(f"https://127.0.0.1:1/{name}", folder, sha, suffix=desktop_update.SUFFIX)
            self.assertEqual(path, folder / name)  # no network: the file already there matched


if __name__ == "__main__":
    unittest.main()
