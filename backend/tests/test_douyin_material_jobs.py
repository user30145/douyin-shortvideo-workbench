import unittest

from app.services.douyin_asr_service import _srt
from app.services.douyin_material_jobs import _recalculate, create_material_job, material_command
from app.services.douyin_async_downloader import RETRY_DELAYS


class DouyinMaterialJobTests(unittest.TestCase):
    def test_each_action_is_explicit(self):
        for action in ("download", "download_and_transcribe", "transcribe"):
            command = material_command("123456", action)
            self.assertIn("--video-id", command)
            self.assertIn("123456", command)
            self.assertEqual(command[-2:], ["--action", action])

    def test_invalid_action_is_rejected(self):
        with self.assertRaises(ValueError):
            material_command("123456", "download_everything")

    def test_download_concurrency_is_bounded_to_supported_options(self):
        with self.assertRaisesRegex(ValueError, "5、8、10 或 15"):
            create_material_job("account", ["123456"], "download", 30)

    def test_retry_backoff_matches_local_pipeline_policy(self):
        self.assertEqual(RETRY_DELAYS, (2, 5, 10))

    def test_pipeline_counts_download_and_asr_independently(self):
        job = {
            "action": "download_and_transcribe",
            "items": [
                {"download_status": "downloading", "download_speed": 3.5, "asr_status": "pending"},
                {"download_status": "success", "download_speed": 0, "asr_status": "transcribing"},
                {"download_status": "success", "download_speed": 0, "asr_status": "success"},
                {"download_status": "failed", "download_speed": 0, "asr_status": "pending"},
            ],
        }
        _recalculate(job)
        self.assertEqual(job["downloading_count"], 1)
        self.assertEqual(job["downloaded_count"], 2)
        self.assertEqual(job["asr_processing_count"], 1)
        self.assertEqual(job["asr_completed_count"], 1)
        self.assertEqual(job["completed_count"], 1)
        self.assertEqual(job["failed_count"], 1)
        self.assertEqual(job["total_download_speed"], 3.5)

    def test_timestamp_text_converts_to_srt(self):
        source = "00:00:01.250 --> 00:00:03.500\n第一句\n\n00:00:04.000 --> 00:00:05.125\n第二句"
        self.assertEqual(
            _srt(source),
            "1\n00:00:01,250 --> 00:00:03,500\n第一句\n\n2\n00:00:04,000 --> 00:00:05,125\n第二句\n",
        )

    def test_existing_downloads_are_reported_as_skipped(self):
        job = {
            "action": "download",
            "items": [
                {"download_status": "success", "download_speed": 0, "download_skipped": True, "asr_status": "pending"},
                {"download_status": "success", "download_speed": 0, "download_skipped": False, "asr_status": "pending"},
            ],
        }
        _recalculate(job)
        self.assertEqual(job["download_skipped_count"], 1)
        self.assertEqual(job["completed_count"], 2)


if __name__ == "__main__":
    unittest.main()
