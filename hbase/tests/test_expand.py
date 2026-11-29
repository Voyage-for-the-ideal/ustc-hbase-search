import json
import unittest
from pathlib import Path

from ustc_search.crawl import FetchError, strip_html
from ustc_search.expand import normalize_list, pagination, parse_page, portal_link, take_links

ROOT = Path(__file__).resolve().parents[1]


class ExpandedTests(unittest.TestCase):
    def test_pdf_reference_inventory(self):
        items = json.loads((ROOT / "config/reference_sites.json").read_text(encoding="utf-8"))
        self.assertEqual(sum(item["reference"] for item in items), 23)
        self.assertEqual({item["id"] for item in items if not item["reference"]}, {"gradschool", "oic", "arch", "xxgk", "physics"})
        self.assertEqual(len({item["id"] for item in items}), len(items))
        for item in items:
            for column in item["columns"]:
                self.assertEqual(column["url"].split("/")[2], item["reference_url"].split("/")[2])

    def test_literal_yz_navigation_is_same_host_only(self):
        base = "https://yz.ustc.edu.cn/column/187"
        soup = strip_html("""
         <div onclick="window.open('/redirect/url?redirectUrl=/static/upload/example.docx&amp;type=1','_blank')">公开模板</div>
         <div onclick="window.open('/redirect/url?redirectUrl=https://other.example/external.pdf','_blank')">外部文件</div>
         <div onclick="alert('https://yz.ustc.edu.cn/file.pdf')">无关脚本</div>
        """)
        links = soup.select("[onclick]")
        self.assertEqual(portal_link(base, links[0], "yz.ustc.edu.cn"), "https://yz.ustc.edu.cn/static/upload/example.docx")
        self.assertEqual(portal_link(base, links[1], "yz.ustc.edu.cn"), "")
        self.assertEqual(portal_link(base, links[2], "yz.ustc.edu.cn"), "")

    def test_paginator_alias_and_scope(self):
        base = "https://cs.ustc.edu.cn/20158/list.htm"
        soup = strip_html("""
        <div class="wp_paging"><a href="/20158/list1.psp">第一页</a>
         <a href="/20158/list2.htm">下一页</a>
         <a href="/20165/list2.htm">另一个栏目</a></div>
        """)
        links = list(pagination(soup, base, {"url": base}, "cs.ustc.edu.cn"))
        self.assertEqual(links, ["https://cs.ustc.edu.cn/20158/list1.psp", "https://cs.ustc.edu.cn/20158/list2.htm"])
        self.assertEqual(normalize_list(links[0]), normalize_list(base))

    def test_attachment_pages_and_navigation(self):
        base = "https://www.teach.ustc.edu.cn/download/all"
        soup = strip_html("""
        <nav><a href="/notice/1.html/attachment/out-of-scope">导航</a></nav>
        <a href="/download/dl-innovation">下载分类</a>
        <a href="/notice/2.html/attachment/public-template">公开表格</a>
        """)
        self.assertEqual([(e.title, e.url) for e in take_links(soup, base, "www.teach.ustc.edu.cn", "teach")], [
            ("公开表格", "https://www.teach.ustc.edu.cn/notice/2.html/attachment/public-template"),
        ])

    def test_zero_body_access_and_application_shell(self):
        with self.assertRaisesRegex(FetchError, "authentication_required"):
            parse_page("https://young.ustc.edu.cn/nginx_auth/", strip_html("身份认证"))
        with self.assertRaisesRegex(FetchError, "javascript_shell"):
            parse_page("https://vista.ustc.edu.cn/", strip_html("Please enable it to continue."))


if __name__ == "__main__":
    unittest.main()
