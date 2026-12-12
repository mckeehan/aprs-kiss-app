"""The app's own update on Android: the download, checked; old packages cleaned (the install itself needs a phone)."""

import hashlib
import http.server
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from aprs_kiss_app import android_update, updates

DATA = b"PK\x03\x04" + bytes(range(256)) * 4000  # ~1 MB, "an .apk"
SHA = "sha256:" + hashlib.sha256(DATA).hexdigest()


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Length", str(len(DATA)))
        self.end_headers()
        try:
            self.wfile.write(DATA)
        except ConnectionError:  # the test that cancels hangs up
            pass

    def log_message(self, *_a):
        pass


class DownloadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}/v9.9.9-beta/aprs-kiss-9.9.9-android.apk"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_download_checked_and_reused(self):
        with tempfile.TemporaryDirectory() as d:
            seen = []
            path = android_update.download(self.url, Path(d), SHA, len(DATA), lambda a, b: seen.append((a, b)))
            self.assertEqual(path.read_bytes(), DATA)
            self.assertEqual(path.name, "aprs-kiss-9.9.9-android.apk")
            self.assertEqual(seen[-1], (len(DATA), len(DATA)))
            self.assertEqual(list(Path(d).glob("*.part")), [])
            with mock.patch("urllib.request.urlopen", side_effect=AssertionError("downloaded again")):
                self.assertEqual(android_update.download(self.url, Path(d), SHA), path)  # already there

    def test_bad_checksum_and_cancel(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(android_update.UpdateError) as err:
                android_update.download(self.url, Path(d), "sha256:" + "0" * 64)
            self.assertEqual(err.exception.code, "upd_bad_file")
            with self.assertRaises(android_update.UpdateError) as err:
                android_update.download(self.url, Path(d), SHA, cancelled=lambda: True)
            self.assertEqual(err.exception.code, "upd_cancelled")
            self.assertEqual(list(Path(d).iterdir()), [])  # nothing half-done left

    def test_no_space(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(android_update.UpdateError) as err:
                android_update.download(self.url, Path(d), SHA, size=10 ** 15)
            self.assertEqual(err.exception.code, "upd_no_space")

    def test_names(self):
        self.assertEqual(android_update.apk_name("https://x/a/aprs-kiss-1.2.3-android.apk?x=1"),
                         "aprs-kiss-1.2.3-android.apk")
        for bad in ("https://x/a/page.html", "https://x/.apk"):
            with self.assertRaises(android_update.UpdateError):
                android_update.apk_name(bad)

    def test_clean_keeps_only_newer(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            for name in ("aprs-kiss-0.0.1-android.apk", "aprs-kiss-99.0.0-android.apk",
                         "aprs-kiss-99.0.0-android.apk.part", "junk.apk"):
                (folder / name).write_bytes(b"x")
            android_update.clean(folder)
            self.assertEqual(sorted(p.name for p in folder.iterdir()), ["aprs-kiss-99.0.0-android.apk"])


class FetchTest(unittest.TestCase):
    def test_digest_and_size(self):
        release = {"tag_name": "v9.9.9-beta", "html_url": "https://x", "assets": [
            {"name": "aprs-kiss-9.9.9-android.apk", "browser_download_url": "https://x/a.apk",
             "digest": SHA, "size": 123}]}
        with mock.patch.object(updates, "_get", return_value=release):
            self.assertEqual(updates.fetch_latest(), ("9.9.9 beta", "https://x", "https://x/a.apk", SHA, 123, "", "", 0, "", "", 0))


if __name__ == "__main__":
    unittest.main()
