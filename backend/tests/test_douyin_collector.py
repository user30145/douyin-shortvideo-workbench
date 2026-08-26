import unittest

from app.services.crawlercli_collector import _integer, _publish_time, crawlercli_command
from app.services.douyin_collection_jobs import collection_command
from scripts.collect_douyin import account_name, interaction_counts, number


class DouyinCollectorTests(unittest.TestCase):
    def test_account_name_is_discovered_instead_of_hardcoded(self):
        self.assertEqual(account_name({"name": "另一个创作者", "title": "ignored"}), "另一个创作者")
        self.assertEqual(account_name({"title": "新账号的抖音 - 抖音"}), "新账号")

    def test_first_step_command_is_metadata_only_and_unlimited(self):
        command = collection_command("https://www.douyin.com/user/Abcdefgh_12345678")
        self.assertIn("--metadata-only", command)
        self.assertNotIn("--limit", command)
        self.assertNotIn("--skip-asr", command)

    def test_number_supports_commas_and_chinese_units(self):
        self.assertEqual(number("3,100"), 3100)
        self.assertEqual(number("23.2万"), 232000)
        self.assertEqual(number("1.2亿"), 120000000)

    def test_interaction_counts_prefers_semantic_dom_values(self):
        data = {
            "metrics": {
                "like": "883.1万",
                "comment": "23.2万",
                "favorite": "68.6万",
                "share": "137.9万",
            }
        }
        self.assertEqual(
            interaction_counts(data),
            {
                "like_count": 8831000,
                "comment_count": 232000,
                "favorite_count": 686000,
                "share_count": 1379000,
            },
        )

    def test_interaction_counts_falls_back_to_page_landmark(self):
        data = {
            "text": "作品描述\n478.1万\n9.7万\n54.4万\n131.7万\n举报\n发布时间：2026-04-23 22:20"
        }
        self.assertEqual(
            interaction_counts(data),
            {
                "like_count": 4781000,
                "comment_count": 97000,
                "favorite_count": 544000,
                "share_count": 1317000,
            },
        )

    def test_crawlercli_runtime_is_project_local_and_pinned(self):
        command = crawlercli_command("--version")
        self.assertEqual(command[-1], "--version")
        self.assertIn("tools", command[1])
        self.assertIn("crawlercli", command[1])

    def test_crawlercli_values_are_normalized(self):
        self.assertEqual(_integer("3200"), 3200)
        self.assertIsNone(_integer(0, missing=True))
        self.assertRegex(_publish_time("2026-08-25T10:20:00Z") or "", r"^2026-08-25 \d{2}:20$")


if __name__ == "__main__":
    unittest.main()
