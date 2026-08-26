import unittest
from datetime import datetime

from app.services.performance_score import calculate, percentile


class PerformanceScoreTests(unittest.TestCase):
    def test_all_metrics_formula(self):
        rows = [dict(video_id="a", like_count=10, comment_count=10, favorite_count=10, share_count=10), dict(video_id="b", like_count=20, comment_count=20, favorite_count=20, share_count=20)]
        result = calculate(rows)
        self.assertEqual(result[1]["score"], 100.0)
        self.assertEqual(result[1]["rank"], 1)

    def test_missing_share_is_renormalized(self):
        rows = [dict(video_id="a", like_count=10, comment_count=10, favorite_count=10, share_count=None), dict(video_id="b", like_count=20, comment_count=20, favorite_count=20, share_count=20)]
        result = calculate(rows)[0]
        self.assertEqual(result["coverage"], 0.7)
        self.assertEqual(result["detail"]["share_count"]["contribution"], 0)
        self.assertAlmostEqual(sum(v["normalized_weight"] for v in result["detail"].values()), 1, places=3)

    def test_ties_are_stable(self):
        self.assertEqual(percentile([10, 10, 20], 0), percentile([10, 10, 20], 1))

    def test_many_missing_dimensions_coverage(self):
        rows = [dict(video_id="a", like_count=10, comment_count=None, favorite_count=None, share_count=None)]
        self.assertEqual(calculate(rows)[0]["coverage"], 0.15)

    def test_top_and_bottom_twenty_percent_are_grouped(self):
        rows = [
            dict(video_id=str(index), like_count=index, comment_count=index, favorite_count=index, share_count=index)
            for index in range(10)
        ]
        result = calculate(rows)
        self.assertEqual(sum(item["level"] == "高表现" for item in result), 2)
        self.assertEqual(sum(item["level"] == "低表现" for item in result), 2)
        self.assertEqual(sum(item["level"] == "中表现" for item in result), 6)

    def test_publish_age_adds_velocity_without_removing_raw_percentile(self):
        rows = [
            dict(video_id="old", publish_time="2025-01-01 00:00", like_count=100, comment_count=100, favorite_count=100, share_count=100),
            dict(video_id="new", publish_time="2025-01-10 00:00", like_count=90, comment_count=90, favorite_count=90, share_count=90),
        ]
        result = {item["video_id"]: item for item in calculate(rows, now=datetime(2025, 1, 11))}
        self.assertGreater(result["new"]["velocity_score"], result["old"]["velocity_score"])
        self.assertEqual(result["old"]["detail"]["like_count"]["percentile"], 100.0)


if __name__ == "__main__":
    unittest.main()
