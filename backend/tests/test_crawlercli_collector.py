import unittest

from app.services.crawlercli_collector import _dom_only_video, _integer


class CrawlerCliCollectorTests(unittest.TestCase):
    def test_integer_preserves_zero_and_rejects_missing_values(self):
        self.assertEqual(_integer("0"), 0)
        self.assertEqual(_integer("12.9"), 12)
        self.assertIsNone(_integer(""))
        self.assertIsNone(_integer("12", missing=True))

    def test_dom_only_video_detects_profile_card_rows(self):
        self.assertTrue(
            _dom_only_video(
                {
                    "created_at": "",
                    "duration": 0,
                    "comments": 0,
                    "shares": 0,
                    "collects": 0,
                    "plays": 0,
                }
            )
        )

    def test_complete_video_is_not_treated_as_dom_only(self):
        self.assertFalse(
            _dom_only_video(
                {
                    "created_at": "2026-08-25T00:00:00.000Z",
                    "duration": 15,
                    "comments": 4,
                    "shares": 2,
                    "collects": 3,
                    "plays": 0,
                }
            )
        )


if __name__ == "__main__":
    unittest.main()
