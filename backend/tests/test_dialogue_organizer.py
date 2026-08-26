import json
import unittest

import httpx

from app.services.dialogue_organizer import build_dialogue_messages, organize_dialogue
from app.services.text_generation import DeepSeekSettings


class DialogueOrganizerTest(unittest.TestCase):
    def test_dialogue_prompt_preserves_source_and_marks_uncertainty(self):
        messages = build_dialogue_messages("你怎么回来了？我想你了。", "00:00:01 --> 00:00:03\n你怎么回来了？")
        prompt = "\n".join(message["content"] for message in messages)
        self.assertIn("不得润色", prompt)
        self.assertIn("uncertain", prompt)
        self.assertIn("你怎么回来了", prompt)

    def test_organize_dialogue_returns_structured_speakers_and_turns(self):
        raw = {
            "story_summary": "女儿突然回家，母亲追问原因，女儿坦言自己想家。",
            "speakers": [
                {"id": "A", "name": "母亲", "description": "女儿的母亲"},
                {"id": "B", "name": "女儿", "description": "刚回到家"},
            ],
            "turns": [
                {"speaker_id": "A", "text": "你怎么回来了？", "time": "00:00:01 --> 00:00:03", "uncertain": False},
                {"speaker_id": "B", "text": "我想你了。", "time": "", "uncertain": False},
            ],
        }

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            self.assertEqual(body["temperature"], 0.15)
            self.assertEqual(body["response_format"], {"type": "json_object"})
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(raw, ensure_ascii=False)}}]})

        result = organize_dialogue(
            "你怎么回来了？我想你了。",
            "",
            DeepSeekSettings(api_key="test-key", base_url="https://example.test", model="deepseek-v4-pro"),
            transport=httpx.MockTransport(handler),
        )
        self.assertEqual(len(result.speakers), 2)
        self.assertEqual(result.turns[1].speaker_id, "B")
        self.assertEqual(result.model, "deepseek-v4-pro")

    def test_organize_dialogue_rejects_unknown_speaker(self):
        raw = {
            "story_summary": "测试",
            "speakers": [{"id": "A", "name": "角色A", "description": ""}],
            "turns": [{"speaker_id": "B", "text": "不存在的角色", "time": "", "uncertain": True}],
        }

        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(raw, ensure_ascii=False)}}]})

        with self.assertRaisesRegex(ValueError, "未定义的说话人"):
            organize_dialogue(
                "测试文本",
                "",
                DeepSeekSettings(api_key="test-key", base_url="https://example.test", model="deepseek-v4-pro"),
                transport=httpx.MockTransport(handler),
            )


if __name__ == "__main__":
    unittest.main()
