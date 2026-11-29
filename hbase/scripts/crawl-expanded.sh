#!/usr/bin/env bash
# Fresh five-column sample, followed by bounded expansion and global deduplication.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
source scripts/cluster.sh
python="${USTC_PYTHON:-$USTC_HOME/venv/bin/python}"
"$python" -m ustc_search crawl --out data/expanded/core
"$python" -m ustc_search.expand collect
"$python" -m ustc_search.expand collect --only cs sist
"$python" -m ustc_search.expand merge
