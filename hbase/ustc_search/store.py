"""HBase document and inverted index tables."""

import json
import os
import re
from collections import defaultdict
from contextlib import contextmanager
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
    conn = happybase.Connection(host="127.0.0.1", port=9090, timeout=15000, autoconnect=False)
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


def rank_key(doc):
    date_digits = doc["date"].replace("-", "")
    return -doc["score"], -int(date_digits or "0"), doc["id"]


def snippet(body, terms):
    normalized = body.casefold()
    positions = [offset for term in terms if (offset := normalized.find(term)) >= 0]
    start = max(0, min(positions, default=0) - 24)
    end = start + 165
    return ("…" if start else "") + body[start:end] + ("…" if end < len(body) else "")


def search(query, mode="full", limit=10):
    terms = tokens(query)[:24]
    if not terms:
        return []
    with connect() as (conn, prefix):
        docs, postings = conn.table(prefix + "docs"), conn.table(prefix + "postings")
        scores = defaultdict(int)
        for term in terms:
            for key, row in postings.scan(row_prefix=(term + "|").encode(), columns=[b"d:fields"]):
                flags = int(row[b"d:fields"])
                score = 3 * bool(flags & 1) + (int(bool(flags & 2)) if mode == "full" else 0)
                if score:
                    scores[key.rsplit(b"|", 1)[1]] += score
        if not scores:
            return []
        # Fetch metadata for ranked candidates; fetch bodies for display only.
        candidates = list(scores)
        columns = [f"d:{field}".encode() for field in META]
        results = []
        for start in range(0, len(candidates), 200):
            for key, row in docs.rows(candidates[start:start + 200], columns=columns):
                results.append({
                    **{field: row.get(f"d:{field}".encode(), b"").decode() for field in META},
                    "score": scores[key],
                })
        results = sorted(results, key=rank_key)[:limit]
        rows = dict(docs.rows([doc["id"].encode() for doc in results], columns=[b"d:body"])) if results else {}
        for doc in results:
            body = rows.get(doc["id"].encode(), {}).get(b"d:body", b"").decode()
            doc["summary"] = snippet(body, terms)
        return results
