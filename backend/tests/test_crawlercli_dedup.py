import unittest

from app.services.crawlercli_collector import _verified_account_rows


class CrawlerCliDedupTests(unittest.TestCase):
    def test_duplicate_video_id_is_kept_once(self):
        rows = [
            {"aweme_id": "12345678", "author_sec_uid": "account-a", "created_at": "2026-01-01", "duration": 10},
            {"aweme_id": "12345678", "author_sec_uid": "account-a", "created_at": "2026-01-01", "duration": 10},
        ]
        verified, rejected = _verified_account_rows(rows, "account-a")
        self.assertEqual([row["aweme_id"] for row in verified], ["12345678"])
        self.assertEqual(rejected, [])

    def test_foreign_recommendation_is_rejected(self):
        rows = [
            {"aweme_id": "12345678", "author_sec_uid": "account-a", "created_at": "2026-01-01", "duration": 10},
            {"aweme_id": "87654321", "author_sec_uid": "account-b", "created_at": "2026-01-02", "duration": 12},
        ]
        verified, rejected = _verified_account_rows(rows, "account-a")
        self.assertEqual([row["aweme_id"] for row in verified], ["12345678"])
        self.assertEqual(rejected, ["87654321"])

    def test_unverified_dom_card_is_rejected(self):
        rows = [{
            "aweme_id": "87654321", "author_sec_uid": "account-a", "created_at": "", "duration": 0,
            "comments": 0, "shares": 0, "collects": 0, "plays": 0,
        }]
        verified, rejected = _verified_account_rows(rows, "account-a")
        self.assertEqual(verified, [])
        self.assertEqual(rejected, ["87654321"])


if __name__ == "__main__":
    unittest.main()
