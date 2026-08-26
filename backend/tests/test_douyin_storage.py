import unittest

from app.services.douyin_storage import safe_folder_part


class DouyinStorageTests(unittest.TestCase):
    def test_windows_invalid_characters_are_replaced(self):
        self.assertEqual(safe_folder_part('作者:/\\*?"<>|', "fallback"), "作者_________")

    def test_reserved_windows_name_uses_fallback(self):
        self.assertEqual(safe_folder_part("CON", "账号"), "账号")

    def test_trailing_spaces_and_dots_are_removed(self):
        self.assertEqual(safe_folder_part("作者...   ", "账号"), "作者")


if __name__ == "__main__":
    unittest.main()
