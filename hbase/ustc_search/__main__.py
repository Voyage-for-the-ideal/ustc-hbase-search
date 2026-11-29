"""Command-line interface used in the experiment instructions."""

import argparse
import json
from pathlib import Path

from .crawl import run_crawl
from .store import connect, count_tables, load_snapshot, search
from .text import tokens
from .web import create_app


def output(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def evaluate(gold, corpus=None):
    cases = json.loads(Path(gold).read_text(encoding="utf-8"))
    if corpus:
        with Path(corpus).open(encoding="utf-8") as source:
            snapshot = {doc["url"]: doc for doc in map(json.loads, source)}
        for case in cases:
            doc = snapshot.get(case["url"])
            if doc is None:
                raise ValueError(f"Expected source is absent in snapshot: {case['url']}")
            if case.get("body_only"):
                terms = set(tokens(case["query"]))
                if not terms or terms.intersection(doc["title_terms"]) or not terms.issubset(doc["body_terms"]):
                    raise ValueError(f"Body-only check failed: {case['query']}")
    result = []
    for case in cases:
        ranks = {}
        for mode in ("full", "title"):
            hits = search(case["query"], mode=mode, limit=5)
            ranks[mode] = next((i for i, row in enumerate(hits, 1) if row["url"] == case["url"]), None)
        result.append({"query": case["query"], "body_only": case.get("body_only", False), "rank": ranks})
    output({
        "queries": len(result),
        "body_only_queries": sum(item["body_only"] for item in result),
        "full_hits_at_5": sum(item["rank"]["full"] is not None for item in result),
        "title_hits_at_5": sum(item["rank"]["title"] is not None for item in result),
        "results": result,
    })


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    crawl = commands.add_parser("crawl")
    crawl.add_argument("--config", default="config/sites.json")
    crawl.add_argument("--out", default="data")
    load = commands.add_parser("load")
    load.add_argument("corpus")
    load.add_argument("postings")
    commands.add_parser("count")
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=5000)
    query = commands.add_parser("query")
    query.add_argument("query")
    query.add_argument("--mode", choices=("full", "title"), default="full")
    evaluate_cmd = commands.add_parser("evaluate")
    evaluate_cmd.add_argument("gold")
    evaluate_cmd.add_argument("--corpus", help="Validate ground truth against this JSONL snapshot")
    args = parser.parse_args()
    if args.command == "crawl":
        report = run_crawl(args.config, args.out)
        return int(not report["totals"]["indexed"])
    if args.command == "load":
        output(load_snapshot(args.corpus, args.postings))
    elif args.command == "count":
        with connect() as (conn, prefix):
            output(count_tables(conn, prefix))
    elif args.command == "query":
        output(search(args.query[:120], args.mode))
    elif args.command == "evaluate":
        evaluate(args.gold, args.corpus)
    elif args.command == "serve":
        create_app().run(host="127.0.0.1", port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
