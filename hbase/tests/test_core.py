import io
import json
import subprocess
import sys
import unittest
from pathlib import Path

from docx import Document

from ustc_search.crawl import (
    FetchError, attachment_text, canonical, crawl_site, listing_links, pager_links, strip_html,
)
from ustc_search.store import rank_key
from ustc_search.text import tokens
from ustc_search.web import create_app

ROOT = Path(__file__).resolve().parents[1]


class Tests(unittest.TestCase):
    def test_sites_and_listing_scope(self):
        sites = json.loads((ROOT / "config/sites.json").read_text(encoding="utf-8"))
        site = sites[0]
        markup = strip_html("""
        <a href="/2025/0110/c5a12/page.htm">菜单</a>
        <div class="news_list"><li><span class="news_title">
          <a href="/2025/0210/c5a13/page.htm#fragment">办事指南</a>
        </span>2025-02-10</li></div>
        <div class="wp_paging"><a href="/xzzx/list2.htm">下一页</a>
          <a href="https://example.org/elsewhere">外站</a></div>
        """)
        self.assertEqual([x[1:] for x in listing_links(markup, site["url"], site)], [("办事指南", "2025-02-10")])
        self.assertEqual(list(pager_links(markup, site["url"], site)), ["https://finance.ustc.edu.cn/xzzx/list2.htm"])
        self.assertEqual(canonical(site["url"], "javascript:void(0)"), "")
        self.assertEqual(canonical(site["url"], "https://foo@example.org/"), "")
        grad = sites[3]
        markup = strip_html("<script>kkpager.generPageHtml({total: '3'});</script>")
        self.assertEqual(list(pager_links(markup, grad["url"], grad)), [
            grad["url"] + "?current=2", grad["url"] + "?current=3",
        ])

    def test_docx_table_text(self):
        output = io.BytesIO()
        doc = Document()
        doc.add_paragraph("正文")
        doc.add_table(1, 1).cell(0, 0).text = "表格内容"
        doc.save(output)
        self.assertEqual(attachment_text(output.getvalue(), "docx"), "正文 表格内容")

    def test_fetch_failure_is_visible(self):
        class Forbidden:
            def __init__(self, url):
                pass

            def read_robots(self):
                raise FetchError("http_403")

        site = {"url": "https://example.org/robots.txt"}
        docs, stats, reasons = crawl_site(site, fetcher_factory=Forbidden)
        self.assertFalse(docs)
        self.assertEqual(stats["list_errors"], 1)
        self.assertEqual(reasons["http_403"], 1)

    def test_mapper_reducer_dedup(self):
        row = {"id": "fixture01", "title_terms": ["检索"], "body_terms": ["检索", "原件"]}
        line = json.dumps(row) + "\n"
        mapping = subprocess.run(
            [sys.executable, "-m", "ustc_search.mapper"],
            input=line * 2, text=True, capture_output=True, check=True, cwd=ROOT,
        )
        reduced = subprocess.run(
            [sys.executable, "-m", "ustc_search.reducer"],
            input="\n".join(sorted(mapping.stdout.splitlines())) + "\n",
            text=True, capture_output=True, check=True, cwd=ROOT,
        )
        self.assertEqual(set(reduced.stdout.splitlines()), {"检索|fixture01\t3", "原件|fixture01\t2"})

    def test_query_normalization_and_ties(self):
        self.assertEqual(tokens(" ＡＢＣ  abc "), ["abc"])
        self.assertLess(rank_key({"score": 3, "date": "", "id": "a"}), rank_key({"score": 2, "date": "2026-01-01", "id": "a"}))
        self.assertLess(rank_key({"score": 3, "date": "2026-01-01", "id": "a"}), rank_key({"score": 3, "date": "2025-01-01", "id": "z"}))

    def test_web_empty_missing_and_escaped(self):
        calls = []

        def fake(query, mode, **options):
            calls.append((query, mode, options))
            return []

        client = create_app(fake).test_client()
        self.assertIn("输入关键词".encode(), client.get("/").data)
        self.assertEqual(calls, [])
        response = client.get("/", query_string={"q": "<script>", "mode": "title"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("未找到匹配文件".encode(), response.data)
        self.assertIn(b"&lt;script&gt;", response.data)
        self.assertEqual(calls, [("<script>", "title", {
            "date_from": None, "date_to": None, "sort": "relevance",
        })])


if __name__ == "__main__":
    unittest.main()
