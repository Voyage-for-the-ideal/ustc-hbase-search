"""Validate the byte gate and command boundary without shipping Word files."""

import subprocess
import unittest
from unittest.mock import patch

from ustc_search.crawl import OLE_MAGIC, attachment_text, valid_attachment
from ustc_search.crawl import strip_html
from ustc_search.expand import take_links


class LegacyDocTests(unittest.TestCase):
    def test_ole_required_not_html(self):
        self.assertTrue(valid_attachment(OLE_MAGIC + b"example", "doc"))
        self.assertFalse(valid_attachment(b"<!doctype html>login page", "doc"))
        with self.assertRaises(ValueError):
            attachment_text(b"not a compound document", "doc")

    @patch("ustc_search.crawl.subprocess.run")
    def test_utf8_antiword_reads_stdin(self, run):
        data = OLE_MAGIC + b"unit fixture"
        run.return_value = subprocess.CompletedProcess([], 0, "档案\n归档 指南".encode(), b"")
        self.assertEqual(attachment_text(data, "doc"), "档案 归档 指南")
        run.assert_called_once_with(
            ["antiword", "-m", "UTF-8.txt", "-"], input=data,
            capture_output=True, check=True, timeout=15,
        )

    def test_download_post_and_same_host(self):
        root = "https://oic.ustc.edu.cn/download/"
        markup = strip_html("""
        <a href="/download/download-item/">办事指南</a>
        <a href="/download-category/example/">栏目导航</a>
        <a href="/wp-content/template.doc">模板</a>
        <a href="https://external.example/template.doc">外站模板</a>
        """)
        entries = list(take_links(markup, root, "oic.ustc.edu.cn", "oic", {"detail_path": r"/download/[^/]+/?"}))
        self.assertEqual([row.url for row in entries], [root + "download-item/", "https://oic.ustc.edu.cn/wp-content/template.doc"])


if __name__ == "__main__":
    unittest.main()
