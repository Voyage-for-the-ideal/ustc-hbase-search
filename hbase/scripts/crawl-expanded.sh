#!/usr/bin/env bash
# Rebuild the five original columns and all approved expansion columns.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
source scripts/cluster.sh
python="${USTC_PYTHON:-$USTC_HOME/venv/bin/python}"
dest="${USTC_DATA_DIR:-data/wave3}"
command -v antiword >/dev/null || { echo "Install antiword before crawling Word .doc files" >&2; exit 1; }
"$python" -m ustc_search crawl --out "$dest/core"
"$python" -m ustc_search.expand --parts "$dest/parts" collect
"$python" -m ustc_search.expand --parts "$dest/parts" collect --only cs sist
"$python" -m ustc_search.expand --parts "$dest/parts" --core "$dest/core" --out "$dest" merge
