import unittest

from app.services.douyin_profile import extract_profile_link, parse_profile_url, safe_account_filename


class DouyinProfileTests(unittest.TestCase):
    def test_full_profile_url_is_canonicalized(self):
        url, account_id = parse_profile_url(
            "https://www.douyin.com/user/MS4wLjABAAAAHzQqEC3IyGSDuYkOv9bFe8mYxXTZh8GsX60lINFHm-3gkfiGJG5EUkaccHJdMQr4?from_tab_name=main"
        )
        self.assertEqual(
            url,
            "https://www.douyin.com/user/MS4wLjABAAAAHzQqEC3IyGSDuYkOv9bFe8mYxXTZh8GsX60lINFHm-3gkfiGJG5EUkaccHJdMQr4",
        )
        self.assertTrue(account_id.startswith("MS4wLjAB"))

    def test_another_account_id_is_not_tied_to_existing_account(self):
        url, account_id = parse_profile_url("https://douyin.com/user/Abcdefgh_12345678")
        self.assertEqual(account_id, "Abcdefgh_12345678")
        self.assertEqual(url, "https://www.douyin.com/user/Abcdefgh_12345678")

    def test_profile_url_can_be_extracted_from_share_text(self):
        url, account_id = parse_profile_url(
            "复制这段文字，打开抖音 https://www.douyin.com/user/Another_account_123?from_tab_name=main 看更多"
        )
        self.assertEqual(account_id, "Another_account_123")
        self.assertEqual(url, "https://www.douyin.com/user/Another_account_123")

    def test_short_link_can_be_resolved_by_a_safe_resolver(self):
        url, account_id = parse_profile_url(
            "https://v.douyin.com/abc123/",
            redirect_resolver=lambda _: "https://www.douyin.com/user/Resolved_account_123?x=1",
        )
        self.assertEqual(account_id, "Resolved_account_123")
        self.assertEqual(url, "https://www.douyin.com/user/Resolved_account_123")

    def test_extract_profile_link_removes_share_punctuation(self):
        self.assertEqual(
            extract_profile_link("主页：https://www.douyin.com/user/Abcdefgh_12345678。"),
            "https://www.douyin.com/user/Abcdefgh_12345678",
        )

    def test_video_and_external_urls_are_rejected(self):
        for value in ("https://www.douyin.com/video/12345678", "https://example.com/user/Abcdefgh"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_profile_url(value)

    def test_account_id_is_safe_as_filename(self):
        self.assertEqual(safe_account_filename("Abcdefgh_12345678"), "Abcdefgh_12345678")
        with self.assertRaises(ValueError):
            safe_account_filename("../unsafe")


if __name__ == "__main__":
    unittest.main()
