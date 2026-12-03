"""HBase document and inverted index tables."""

import json
import os
import re
from collections import defaultdict
from contextlib import contextmanager
from datetime import date
from heapq import nsmallest
from pathlib import Path

import happybase

from .text import tokens

META = ("id", "site", "publisher", "type", "title", "date", "url", "source_url")
PREFIX_PATTERN = re.compile(r"[a-z][a-z0-9_]{0,28}_")


@contextmanager
def connect():
    prefix = os.environ.get("USTC_TABLE_PREFIX", "ustc_live_")
    if not PREFIX_PATTERN.fullmatch(prefix):
        raise ValueError("Invalid USTC_TABLE_PREFIX")
    port = os.environ.get("USTC_THRIFT_PORT", "9090")
    if not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
        raise ValueError("Invalid USTC_THRIFT_PORT")
    conn = happybase.Connection(host="127.0.0.1", port=int(port), timeout=15000, autoconnect=False)
    conn.open()
    try:
        yield conn, prefix
    finally:
        conn.close()


def load_snapshot(corpus, posting_file):
    with connect() as (conn, prefix):
        names = {name.decode() for name in conn.tables()}
        for name in ("docs", "postings"):
            if prefix + name not in names:
                conn.create_table(prefix + name, {"d": {"max_versions": 1}})
        docs = conn.table(prefix + "docs")
        postings = conn.table(prefix + "postings")
        with Path(corpus).open(encoding="utf-8") as source, docs.batch(batch_size=100) as batch:
            for line in source:
                doc = json.loads(line)
                cols = {f"d:{field}".encode(): doc[field].encode() for field in (*META, "body")}
                batch.put(doc["id"].encode(), cols)
        with Path(posting_file).open(encoding="utf-8") as source, postings.batch(batch_size=1000) as batch:
            for line in source:
                key, flags = line.rstrip("\n").split("\t")
                batch.put(key.encode(), {b"d:fields": flags.encode()})
        return count_tables(conn, prefix)


def count_tables(conn, prefix):
    return {
        "docs": sum(1 for _ in conn.table(prefix + "docs").scan(columns=[b"d:id"])),
        "postings": sum(1 for _ in conn.table(prefix + "postings").scan(columns=[b"d:fields"])),
    }


def parse_date(value):
    """Accept only a real calendar date in YYYY-MM-DD form."""
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _date_rank(value):
    day = parse_date(value)
    return -day.toordinal() if day else 0


def rank_key(doc):
    return -doc["score"], _date_rank(doc["date"]), doc["id"]


def _newest_key(doc):
    return _date_rank(doc["date"]), -doc["score"], doc["id"]


def snippet(body, terms):
    normalized = body.casefold()
    positions = [offset for term in terms if (offset := normalized.find(term)) >= 0]
    start = max(0, min(positions, default=0) - 24)
    end = start + 165
    return ("…" if start else "") + body[start:end] + ("…" if end < len(body) else "")


def _candidate_rows(postings, docs, columns, terms, mode):
    scores = defaultdict(int)
    for term in terms:
        for key, row in postings.scan(row_prefix=(term + "|").encode(), columns=[b"d:fields"]):
            flags = int(row[b"d:fields"])
            score = 3 * bool(flags & 1) + (int(bool(flags & 2)) if mode == "full" else 0)
            if score:
                scores[key.rsplit(b"|", 1)[1]] += score
    candidates = list(scores)
    for start in range(0, len(candidates), 200):
        for key, row in docs.rows(candidates[start:start + 200], columns=columns):
            yield row, scores[key]


def search(query, mode="full", limit=10, *, date_from=None, date_to=None, sort="relevance"):
    """Search indexed documents with optional inclusive datetime.date bounds."""
    date_filter = date_from is not None or date_to is not None
    query = query.strip()
    terms = tokens(query)[:24] if query else []
    if not terms and (query or not date_filter):
        return []
    with connect() as (conn, prefix):
        docs = conn.table(prefix + "docs")
        columns = [f"d:{field}".encode() for field in META]
        if terms:
            candidates = _candidate_rows(conn.table(prefix + "postings"), docs, columns, terms, mode)
        else:
            candidates = ((row, 0) for _, row in docs.scan(columns=columns, batch_size=200))

        def matching():
            for row, score in candidates:
                if date_filter:
                    day = parse_date(row.get(b"d:date", b"").decode())
                    if day is None or (date_from and day < date_from) or (date_to and day > date_to):
                        continue
                yield {
                    **{field: row.get(f"d:{field}".encode(), b"").decode() for field in META},
                    "score": score,
                }

        order = _newest_key if not terms or sort == "newest" else rank_key
        # Limit after filtering and read bodies only for results on the page.
        results = nsmallest(limit, matching(), key=order)
        rows = dict(docs.rows([doc["id"].encode() for doc in results], columns=[b"d:body"])) if results else {}
        for doc in results:
            body = rows.get(doc["id"].encode(), {}).get(b"d:body", b"").decode()
            doc["summary"] = snippet(body, terms)
        return results
