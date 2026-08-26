import json
import unittest

from app.services.workbench_evidence import narrative_evidence, speech_evidence


class WorkbenchEvidenceTests(unittest.TestCase):
    def test_speech_timing_and_dialogue_are_summarized(self):
        timestamps = """00:00:00.500 --> 00:00:02.000
你好

00:00:03.500 --> 00:00:05.500
你回来了
"""
        dialogue = json.dumps({"speakers": [{"id": "A"}, {"id": "B"}], "turns": [{"speaker_id": "A", "uncertain": False}, {"speaker_id": "B", "uncertain": True}]})
        result = speech_evidence(timestamps, 10, {"characters_per_minute": 205}, dialogue)
        self.assertEqual(result["speaker_count"], 2)
        self.assertEqual(result["turn_count"], 2)
        self.assertEqual(result["long_pause_count"], 1)
        self.assertEqual(result["pace_label"], "明快")
        self.assertAlmostEqual(result["speech_coverage"], .35)

    def test_narrative_score_rewards_structural_signals(self):
        patterns = {
            "开场钩子": {"name": "冲突开场"},
            "核心冲突": {"name": "直接对抗"},
            "反转与结尾": {"name": "结尾揭示"},
            "人物关系": {"name": "父亲 + 女儿"},
        }
        result = narrative_evidence(patterns, {"conflict_keyword_hits": 3, "reversal_keyword_hits": 3})
        self.assertGreaterEqual(result["score"], 90)
        self.assertEqual(result["label"], "结构完整")


if __name__ == "__main__":
    unittest.main()
