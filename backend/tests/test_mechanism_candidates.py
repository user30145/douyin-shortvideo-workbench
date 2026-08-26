import unittest

from app.services.mechanism_candidates import build_candidates, mechanism_id


def context(count=6):
    return {
        str(index): {
            "performance_score": 90 if index < 3 else 30,
            "performance_level": "高表现" if index < 3 else "低表现",
            "original_url": f"https://www.douyin.com/video/{index}",
            "metric_percentiles": {
                "like_count": 90 if index < 3 else 20,
                "comment_count": 88 if index < 3 else 20,
                "favorite_count": 86 if index < 3 else 20,
                "share_count": 92 if index < 3 else 20,
            },
        }
        for index in range(count)
    }


def pattern(category="开场钩子", name="冲突开场"):
    return {
        "category": category,
        "name": name,
        "description": "用冲突快速建立观看问题",
        "count": 3,
        "high_performance_count": 3,
        "lift": 2.4,
        "matched_video_ids": ["0", "1", "2"],
        "evidence": [{
            "video_id": "0", "title": "证据作品",
            "evidence": {"start": "00:00:00.000", "end": "00:00:02.000", "text": "你为什么要这样做"},
        }],
        "counterexamples": [{
            "video_id": "3", "title": "反例作品", "observed_pattern": "情境开场",
            "evidence": {"start": "00:00:00.000", "end": "00:00:02.000", "text": "那是一个普通早晨"},
        }],
    }


class MechanismCandidateTests(unittest.TestCase):
    def test_id_is_stable_and_depends_on_category(self):
        self.assertEqual(mechanism_id("开场钩子", "冲突开场"), mechanism_id("开场钩子", "冲突开场"))
        self.assertNotEqual(mechanism_id("开场钩子", "冲突开场"), mechanism_id("人物关系", "冲突开场"))

    def test_strong_creative_mechanism_can_be_recommended(self):
        candidates = build_candidates({"sample_count": 6, "patterns": [pattern()]}, context())
        candidate = candidates[0]
        self.assertEqual(candidate["system_recommendation"], "recommended")
        self.assertGreaterEqual(candidate["total_score"], 75)
        self.assertEqual(candidate["candidate_type"], "创作机制")
        self.assertTrue(candidate["evidence"])
        self.assertTrue(candidate["counterexamples"])
        self.assertIn("原文台词", candidate["forbidden_copy"])
        self.assertIn("缺少完播率", candidate["data_limitations"])

    def test_relationship_is_never_automatically_recommended(self):
        candidates = build_candidates({"sample_count": 6, "patterns": [pattern("人物关系", "父亲+母亲")]}, context())
        candidate = candidates[0]
        self.assertEqual(candidate["candidate_type"], "受众偏好")
        self.assertNotEqual(candidate["system_recommendation"], "recommended")
        self.assertEqual(candidate["system_recommendation"], "test")
        self.assertIn("原人物的亲属设定细节", candidate["must_change"])


if __name__ == "__main__":
    unittest.main()
