"""Merge repeated postings for the same (term, document) key."""

import sys
from itertools import groupby


def main():
    lines = (line.rstrip("\n").split("\t", 1) for line in sys.stdin)
    for key, records in groupby(lines, lambda pair: pair[0]):
        fields = 0
        for _, flags in records:
            fields |= int(flags)
        print(f"{key}\t{fields}")


if __name__ == "__main__":
    main()
