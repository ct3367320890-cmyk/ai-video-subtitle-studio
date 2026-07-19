import unittest

from web_app.server import content_disposition_for_download


class DownloadHeaderTests(unittest.TestCase):
    def test_content_disposition_supports_chinese_filename(self):
        header = content_disposition_for_download("7月13日 (1).zh-CN.mkv")

        self.assertIn('filename="download.mkv"', header)
        self.assertIn("filename*=UTF-8''7%E6%9C%8813%E6%97%A5%20%281%29.zh-CN.mkv", header)


if __name__ == "__main__":
    unittest.main()
