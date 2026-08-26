import unittest

from app.services.local_content_analyzer import aggregate_patterns, analyze_video, parse_segments


SAMPLE = """00:00:00.000 --> 00:00:02.000
你给我滚出去

00:00:02.000 --> 00:00:05.000
妈妈说这个家不能没有你

00:00:05.000 --> 00:00:08.000
但是我没想到他竟然是董事长

00:00:08.000 --> 00:00:11.000
原来当年的真相一直被人隐瞒

00:00:11.000 --> 00:00:14.000
谢谢你愿意原谅我我们一起回家
"""


class LocalContentAnalyzerTests(unittest.TestCase):
    def test_timestamp_segments_are_preserved_as_evidence(self):
        segments = parse_segments(SAMPLE, "")
        self.assertEqual(len(segments), 5)
        self.assertEqual(segments[0].start, "00:00:00.000")
        self.assertEqual(segments[-1].end, "00:00:14.000")

    def test_video_analysis_uses_real_text_evidence(self):
        result = analyze_video("你给我滚出去。妈妈说这个家不能没有你。但是我没想到他竟然是董事长。原来真相被隐瞒。谢谢你愿意原谅我。", SAMPLE, 14)
        patterns = {item["category"]: item for item in result["reusable_patterns"]}
        self.assertEqual(patterns["开场钩子"]["pattern"], "冲突开场")
        self.assertIn("妈妈", patterns["人物关系"]["evidence"]["text"])
        self.assertEqual(patterns["反转与结尾"]["pattern"], "结尾揭示")
        self.assertEqual(result["structure"]["hook"]["evidence"]["start"], "00:00:00.000")

    def test_aggregate_keeps_sources_and_marks_association(self):
        rows = []
        for index in range(5):
            rows.append({
                "video_id": str(index),
                "title": f"作品{index}",
                "analysis": {"reusable_patterns": [{
                    "category": "开场钩子",
                    "pattern": "冲突开场" if index < 3 else "情境开场",
                    "description": "测试",
                    "evidence": {"start": "00:00:00.000", "end": "00:00:02.000", "text": "来源台词"},
                }]},
            })
        portrait = aggregate_patterns(rows, {"0", "1"})
        conflict = next(item for item in portrait["patterns"] if item["name"] == "冲突开场")
        self.assertEqual(conflict["count"], 3)
        self.assertEqual(conflict["high_performance_count"], 2)
        self.assertEqual(conflict["evidence"][0]["evidence"]["text"], "来源台词")
        self.assertEqual(conflict["matched_video_ids"], ["0", "1", "2"])
        self.assertTrue(conflict["counterexamples"])
        self.assertEqual(conflict["counterexamples"][0]["observed_pattern"], "情境开场")


if __name__ == "__main__":
    unittest.main()
