"""App.update_shown skips controls not on the page: Flet's `page` raises RuntimeError for them (a crash on a phone
when the keyboard resized the map under APRS Thursday)."""
import unittest


class OnPageTest(unittest.TestCase):
    def test_a_control_not_added_is_not_on_the_page(self):
        try:
            import flet as ft
            from aprs_kiss_app.app import _on_page
        except ImportError:
            raise unittest.SkipTest("flet is not installed")
        self.assertFalse(_on_page(ft.Text("x")))


if __name__ == "__main__":
    unittest.main()
