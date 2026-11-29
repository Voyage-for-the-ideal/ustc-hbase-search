"""Hadoop Streaming mapper; only the Python standard library is needed."""

import json
import sys


def main():
    for line in sys.stdin:
        doc = json.loads(line)
        title, body = set(doc["title_terms"]), set(doc["body_terms"])
        for term in title | body:
            # Bits 1 and 2 identify title and body, respectively.
            print(f"{term}|{doc['id']}\t{int(term in title) | (2 * int(term in body))}")


if __name__ == "__main__":
    main()
