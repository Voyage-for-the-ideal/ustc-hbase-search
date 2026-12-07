from contextlib import contextmanager
from datetime import date
import os
import unittest
from unittest.mock import Mock, patch

from ustc_search.store import connect, parse_date, search
from ustc_search.web import create_app


class Docs:
    def __init__(self, dates):
        self.data = {
            key: {b"d:id": key, b"d:title": key, b"d:date": day, b"d:body": b"sample text"}
            for key, day in dates.items()
        }
        self.scans = []
        self.body_reads = []

    def rows(self, keys, columns):
        if columns == [b"d:body"]:
            self.body_reads.append(keys)
        return [(key, self.project(key, columns)) for key in keys if key in self.data]

    def scan(self, *, columns, batch_size):
        self.scans.append((columns, batch_size))
        return ((key, self.project(key, columns)) for key in self.data)

    def project(self, key, columns):
        return {column: self.data[key][column] for column in columns if column in self.data[key]}


class SearchTests(unittest.TestCase):
    def set_up_search(self, dates, matches):
        docs = Docs(dates)
        postings = Mock()
        postings.scan.return_value = [
            (b"sample|" + key, {b"d:fields": str(flags).encode()}) for key, flags in matches.items()
        ]
        conn = Mock()
        conn.table.side_effect = {"test_docs": docs, "test_postings": postings}.__getitem__

        @contextmanager
        def connect():
            yield conn, "test_"

        connection = patch("ustc_search.store.connect", connect)
        tokenize = patch("ustc_search.store.tokens", side_effect=lambda q: q.split())
        tokenize.start()
        connection.start()
        self.addCleanup(tokenize.stop)
        self.addCleanup(connection.stop)
        return docs, conn

    def test_bounds_and_filter_before_limit(self):
        too_recent = {f"recent{i:02}".encode(): b"2026-01-01" for i in range(12)}
        dates = {
            **too_recent, b"start": b"2025-01-01", b"end": b"2025-12-31",
            b"undated": b"", b"broken": b"2025-02-30",
        }
        docs, _ = self.set_up_search(dates, {key: 3 for key in dates})
        lo, hi = date(2025, 1, 1), date(2025, 12, 31)
        hits = search("sample", date_from=lo, date_to=hi)
        self.assertEqual([hit["id"] for hit in hits], ["end", "start"])
        self.assertEqual(docs.scans, [])
        self.assertEqual(docs.body_reads, [[b"end", b"start"]])
        self.assertEqual([hit["id"] for hit in search("sample", date_from=hi, date_to=hi)], ["end"])
        self.assertEqual([hit["id"] for hit in search("sample", date_to=lo)], ["start"])
        self.assertEqual([hit["id"] for hit in search("sample", date_from=date(2026, 1, 1))],
                         [f"recent{i:02}" for i in range(10)])

    def test_date_only_reads_metadata_and_returns_latest_first(self):
        docs, conn = self.set_up_search({
            b"old": b"2025-01-01", b"undated": b"", b"bad": b"unknown",
            b"new": b"2025-12-31", b"middle": b"2025-06-01",
        }, {})
        hits = search("", limit=2, date_from=date(2025, 1, 1))
        self.assertEqual([hit["id"] for hit in hits], ["new", "middle"])
        self.assertEqual(hits[0]["summary"], "sample text")
        conn.table.assert_called_once_with("test_docs")
        self.assertEqual(len(docs.scans), 1)
        self.assertNotIn(b"d:body", docs.scans[0][0])
        self.assertEqual(docs.body_reads, [[b"new", b"middle"]])

    def test_relevance_title_only_and_newest(self):
        self.set_up_search({
            b"title": b"2025-01-01", b"body": b"2025-01-02", b"undated": b"", b"bad": b"unknown",
        }, {b"title": 1, b"body": 2, b"undated": 1, b"bad": 1})
        self.assertEqual([hit["id"] for hit in search("sample")], ["title", "bad", "undated", "body"])
        self.assertEqual([hit["id"] for hit in search("sample", sort="newest")],
                         ["body", "title", "bad", "undated"])
        self.assertEqual([hit["id"] for hit in search("sample", mode="title",
                                                    date_to=date(2025, 1, 2))], ["title"])

    def test_blank_search_does_not_connect(self):
        with patch("ustc_search.store.connect") as connect:
            self.assertEqual(search(" "), [])
            connect.assert_not_called()

    def test_date_format(self):
        self.assertEqual(parse_date("2024-02-29"), date(2024, 2, 29))
        for value in ("", "2025-02-29", "2025-1-02", "20250102", "2025-W01-1", " 2025-01-02"):
            with self.subTest(value=value):
                self.assertIsNone(parse_date(value))


class ConnectionTests(unittest.TestCase):
    def test_thrift_port_defaults_and_override(self):
        for env, expected in ({}, 9090), ({"USTC_THRIFT_PORT": "19090"}, 19090):
            with self.subTest(port=expected), patch.dict(os.environ, env, clear=True):
                with patch("ustc_search.store.happybase.Connection") as client:
                    with connect():
                        pass
                    client.assert_called_once_with(
                        host="127.0.0.1", port=expected, timeout=15000, autoconnect=False,
                    )

    def test_invalid_thrift_port_does_not_connect(self):
        for port in ("", "0", "65536", "1e3"):
            with self.subTest(port=port), patch.dict(os.environ, {"USTC_THRIFT_PORT": port}):
                with patch("ustc_search.store.happybase.Connection") as client:
                    with self.assertRaisesRegex(ValueError, "Invalid USTC_THRIFT_PORT"):
                        with connect():
                            pass
                    client.assert_not_called()


class WebTests(unittest.TestCase):
    def setUp(self):
        self.run_search = Mock(return_value=[])
        self.client = create_app(self.run_search).test_client()

    def test_date_only_and_combined_query(self):
        out = self.client.get("/", query_string={"date_from": "2025-01-01"})
        self.assertEqual(out.status_code, 200)
        self.assertIn("发布日期：2025-01-01 起", out.get_data(as_text=True))
        self.run_search.assert_called_once_with("", "full", date_from=date(2025, 1, 1),
                                                 date_to=None, sort="newest")
        self.run_search.reset_mock()
        out = self.client.get("/", query_string={"q": " 研究生 ", "mode": "title",
                                                 "date_to": "2025-12-31", "sort": "newest"})
        self.assertEqual(out.status_code, 200)
        page = out.get_data(as_text=True)
        self.assertIn("截至 2025-12-31", page)
        self.assertIn("清除日期", page)
        self.assertIn("mode=title&amp;sort=newest", page)
        self.run_search.assert_called_once_with("研究生", "title", date_from=None,
                                                 date_to=date(2025, 12, 31), sort="newest")

    def test_invalid_dates_preserve_other_fields_and_skip_hbase(self):
        cases = [
            ({"date_from": "2025-02-29", "date_to": "2025-12-31"}, "有效的起始日期", "2025-12-31"),
            ({"date_to": "20250228", "date_from": "2025-01-01"}, "有效的截止日期", "2025-01-01"),
            ({"date_from": "2026-01-01", "date_to": "2025-12-31"}, "截止日期应为", "2025-12-31"),
        ]
        for query, message, retained in cases:
            with self.subTest(query=query):
                out = self.client.get("/", query_string={"q": "研究生", "mode": "title", **query})
                self.assertEqual(out.status_code, 400)
                page = out.get_data(as_text=True)
                self.assertIn(message, page)
                self.assertIn(f'value="{retained}"', page)
                self.assertIn('value="研究生"', page)
        self.run_search.assert_not_called()

    def test_archive_brand_and_public_source_link(self):
        page = self.client.get("/").get_data(as_text=True)
        self.assertNotIn("课程实验", page)
        self.assertIn('alt="中国科学技术大学校徽"', page)
        self.assertIn(
            'href="https://github.com/Voyage-for-the-ideal/ustc-hbase-search">源代码仓库（GitHub）',
            page,
        )

    def test_service_error_and_local_assets(self):
        self.run_search.side_effect = OSError("connection closed")
        with self.assertLogs(level="ERROR"):
            out = self.client.get("/", query_string={"date_to": "2026-01-01"})
        self.assertEqual(out.status_code, 503)
        self.assertIn("搜索服务暂未就绪", out.get_data(as_text=True))
        with self.client.get("/static/ustc-emblem.jpg") as emblem:
            self.assertEqual(emblem.status_code, 200)
            self.assertEqual(emblem.mimetype, "image/jpeg")
        with self.client.get("/static/search.css") as style:
            self.assertEqual(style.status_code, 200)
            self.assertIn(b"caret-color", style.data)


if __name__ == "__main__":
    unittest.main()
