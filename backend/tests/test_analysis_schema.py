import unittest
from pydantic import ValidationError

from app.schemas.analysis import VideoContentAnalysis


class AnalysisSchemaTests(unittest.TestCase):
    def test_invalid_json_shape_rejected(self):
        with self.assertRaises(ValidationError):
            VideoContentAnalysis.model_validate({"content_summary": "太短"})

    def test_missing_fields_rejected(self):
        with self.assertRaises(ValidationError):
            VideoContentAnalysis.model_validate({"content_summary": "这是一段足够长但缺少其他结构化字段的内容总结文本。", "content_type": "情感"})


if __name__ == "__main__":
    unittest.main()
