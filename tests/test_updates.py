"""New-version check: version comparison and the once-a-day rule (no network)."""

import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from aprs_kiss_app import updates  # noqa: E402


class UpdatesTest(unittest.TestCase):
    def test_versions(self):
        self.assertEqual(updates.parse_version("v0.1.10"), (0, 1, 10))
        self.assertTrue(updates.is_newer("0.1.10", "0.1.9"))
        self.assertTrue(updates.is_newer("v0.2.0", "0.1.9"))
        self.assertFalse(updates.is_newer("0.1.3", "0.1.3"))
        self.assertFalse(updates.is_newer("", "0.1.3"))
        self.assertFalse(updates.is_newer("0.1.2", "0.1.3"))

    def test_once_a_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            with mock.patch.object(updates, "fetch_latest", return_value=("9.9.9", "https://x", "https://x/a-android.apk")) as fetch:
                st = updates.check(folder, now=1000.0)
                self.assertTrue(st.available)
                updates.check(folder, now=1000.0 + 3600)
                self.assertEqual(fetch.call_count, 1)  # within a day: not asked again
                updates.check(folder, now=1000.0 + 25 * 3600)
                self.assertEqual(fetch.call_count, 2)
                updates.check(folder, force=True, now=1000.0 + 25 * 3600 + 1)
                self.assertEqual(fetch.call_count, 3)

    def test_failure_is_remembered_not_raised(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(updates, "fetch_latest", side_effect=OSError("offline")):
                st = updates.check(pathlib.Path(tmp), now=5.0)
            self.assertEqual(st.error, "offline")
            self.assertFalse(st.available)


if __name__ == "__main__":
    unittest.main()


class BetaTest(unittest.TestCase):
    def test_newest_includes_betas_and_skips_drafts(self):
        from aprs_kiss_app.updates import newest
        releases = [{"tag_name": "v1.0.0", "prerelease": False}, {"tag_name": "v1.0.2-beta", "prerelease": True},
                    {"tag_name": "v1.0.1-beta", "prerelease": True}, {"tag_name": "v9.9.9", "draft": True}]
        self.assertEqual(newest(releases)["tag_name"], "v1.0.2-beta")

    def test_beta_label_is_newer_than_the_stable_before_it(self):
        from aprs_kiss_app.updates import is_newer
        self.assertTrue(is_newer("1.0.1 beta", "1.0.0"))
        self.assertTrue(is_newer("1.1.0", "1.0.3"))
        self.assertFalse(is_newer("1.0.0", "1.0.2"))

    def test_corrupt_state_clock_rollback_and_bad_github_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = pathlib.Path(tmp)
            (folder / "update.json").write_text("[]", encoding="utf-8")
            self.assertEqual(updates.load(folder).last_check, 0.0)
            (folder / "update.json").write_text('{"last_check": NaN}', encoding="utf-8")
            self.assertEqual(updates.load(folder).last_check, 0.0)

            with mock.patch.object(updates, "fetch_latest", return_value=("9.9.9", "https://x", "https://x/a.apk")) as fetch:
                updates.check(folder, now=2000.0)
                updates.check(folder, now=1000.0)  # clock rolled back: re-check
                self.assertEqual(fetch.call_count, 2)

            # a new release seen before its Android package is uploaded: looked at again in 10 minutes
            (folder / "update.json").unlink()
            with mock.patch.object(updates, "fetch_latest", return_value=("9.9.9", "https://x", "")) as fetch:
                updates.check(folder, now=100000.0)
                updates.check(folder, now=100000.0 + 300)
                self.assertEqual(fetch.call_count, 1)
                updates.check(folder, now=100000.0 + updates.RECHECK_NO_APK + 1)
                self.assertEqual(fetch.call_count, 2)

            with mock.patch.object(updates, "_get", return_value=[]):
                with self.assertRaises(ValueError):
                    updates.fetch_latest(beta=False)
            with mock.patch.object(updates, "_get", return_value={"tag_name": ""}):
                with self.assertRaises(ValueError):
                    updates.fetch_latest(beta=False)
            with mock.patch.object(updates, "_get", return_value="bad"):
                with self.assertRaises(ValueError):
                    updates.fetch_latest(beta=True)


class WhileRunningTest(unittest.IsolatedAsyncioTestCase):
    """The check is repeated while the app runs (an iGate may run for weeks), not only after the start."""

    async def test_checked_again_every_hour_until_closed(self):
        try:
            from aprs_kiss_app.app import App  # noqa: PLC0415
        except ImportError:
            self.skipTest("flet is not installed")
        import types  # noqa: PLC0415

        checks, sleeps = [], []
        app = types.SimpleNamespace(folder=pathlib.Path(tempfile.mkdtemp()), android=False, _closing=False,
                                    page=types.SimpleNamespace(web=False), _show_update=lambda: None,
                                    engine=types.SimpleNamespace(config=types.SimpleNamespace(check_updates=True)))

        async def check_updates(force=True):
            checks.append(force)
            if len(checks) == 2:
                raise OSError("offline")  # a failure: tried again an hour later
        app.check_updates = check_updates

        async def sleep(seconds):
            sleeps.append(seconds)
            if len(sleeps) == 4:
                app._closing = True
        with mock.patch("aprs_kiss_app.app.asyncio.sleep", sleep):
            await App._check_updates_later(app)
        self.assertEqual(sleeps, [10, updates.WAKE_EVERY, updates.WAKE_EVERY, updates.WAKE_EVERY])
        self.assertEqual(checks, [False, False, False])  # never forced: GitHub is asked once a day at most
