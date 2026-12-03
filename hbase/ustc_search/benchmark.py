"""Warm, serial, real loopback HTTP benchmark with live HBase."""

import argparse
import http.client
import json
import math
import statistics
import threading
import time
from pathlib import Path
from urllib.parse import urlencode

from werkzeug.serving import WSGIRequestHandler, make_server

from . import store
from .web import create_app


class QuietHandler(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        pass


def summarize(samples):
    ordered = sorted(samples)
    percentile = ordered[math.ceil(0.95 * len(ordered)) - 1]
    return {"p50_ms": round(statistics.median(ordered), 2), "p95_ms": round(percentile, 2)}


def resident_mib():
    status = Path("/proc/self/status")
    if not status.exists():
        return None
    for line in status.read_text().splitlines():
        if line.startswith("VmRSS:"):
            return round(int(line.split()[1]) / 1024, 1)
    return None


def run(cases, rounds):
    server_cpu, token_cpu, http_ms = [], [], []
    tokenizer = store.tokens

    def profiled_tokens(query):
        start = time.thread_time()
        result = tokenizer(query)
        token_cpu.append(1000 * (time.thread_time() - start))
        return result

    def measured_search(query, mode, **options):
        start = time.thread_time()
        result = store.search(query, mode, **options)
        server_cpu.append(1000 * (time.thread_time() - start))
        return result

    store.tokens = profiled_tokens
    httpd = make_server("127.0.0.1", 0, create_app(measured_search), request_handler=QuietHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    def request(query):
        conn = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=30)
        start = time.perf_counter()
        try:
            conn.request("GET", "/?" + urlencode({"q": query}))
            response = conn.getresponse()
            response.read()
            if response.status != 200:
                raise RuntimeError(f"HTTP {response.status} for query {query!r}")
            http_ms.append((time.perf_counter() - start) * 1000)
        finally:
            conn.close()

    try:
        for item in cases:
            request(item["query"])
        for group in (http_ms, server_cpu, token_cpu):
            group.clear()
        for _ in range(rounds):
            for item in cases:
                request(item["query"])
        if len(server_cpu) != len(http_ms) or len(token_cpu) != len(http_ms):
            raise RuntimeError("Incomplete benchmark samples")
        return {
            "warmup_requests": len(cases), "serial_requests": len(http_ms),
            "http_wall": summarize(http_ms),
            "python_search_thread_cpu": summarize(server_cpu),
            "python_tokenizer_thread_cpu": summarize(token_cpu),
            "python_process_rss_mib": resident_mib(),
        }
    finally:
        httpd.shutdown()
        thread.join()
        httpd.server_close()
        store.tokens = tokenizer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gold", nargs="?", default="tests/gold.json")
    parser.add_argument("--rounds", type=int, default=4)
    args = parser.parse_args()
    cases = json.loads(Path(args.gold).read_text(encoding="utf-8"))
    if not cases or args.rounds < 1:
        parser.error("Pass a non-empty query file and at least one round")
    print(json.dumps(run(cases, args.rounds), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
