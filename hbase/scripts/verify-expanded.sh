#!/usr/bin/env bash
# Run the actual HDFS/YARN/HBase acceptance checks on the latest snapshot.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
source scripts/cluster.sh
python="${USTC_PYTHON:-$USTC_HOME/venv/bin/python}"
export USTC_TABLE_PREFIX="${USTC_TABLE_PREFIX:-ustc_wave3_}"
dest="${USTC_DATA_DIR:-data/wave3}"
rm -f -- "$dest/verified"
"$python" -m unittest discover -s tests -v >"$dest/unit.log" 2>&1
"$python" - "$dest" <<'PY'
import json
import sys
from pathlib import Path

base = Path(sys.argv[1])
coverage = json.loads((base / "coverage.json").read_text(encoding="utf-8"))
new_sites = {name: site for name, site in coverage["sites"].items() if site["wave"] == 3}
assert coverage["reference_sites"] == 23
assert set(new_sites) == {"oic", "arch", "xxgk", "physics"}
assert all(site["indexed"] for site in new_sites.values()), new_sites
assert new_sites["arch"]["doc"] > 0
assert coverage["sites"]["sse"]["doc"] > 0
docs = [json.loads(line) for line in (base / "corpus.jsonl").open(encoding="utf-8")]
urls = {doc["url"]: doc for doc in docs}
for path in ("tests/gold.json", "tests/gold_expanded.json", "tests/gold_wave3.json"):
    cases = json.loads(Path(path).read_text(encoding="utf-8"))
    assert all(case["url"] in urls for case in cases), path
    if path.endswith("gold_wave3.json"):
        assert any(case.get("body_only") and urls[case["url"]]["type"] == "doc" for case in cases)
print(coverage["totals"])
PY
for run in 1 2; do
    bash scripts/build.sh "$dest/corpus.jsonl" >"$dest/build-$run.log" 2>&1
    "$python" -m ustc_search count >"$dest/count-$run.json"
    index="$(sed -n 's/^HDFS index output: //p' "$dest/build-$run.log")"
    hdfs dfs -cat "$index/part-*" | sha256sum | cut -d' ' -f1 >"$dest/index-$run.sha256"
done
cmp "$dest/count-1.json" "$dest/count-2.json"
cmp "$dest/index-1.sha256" "$dest/index-2.sha256"
"$python" -m ustc_search evaluate tests/gold.json --corpus "$dest/corpus.jsonl" >"$dest/eval-regression.json"
"$python" -m ustc_search evaluate tests/gold_expanded.json --corpus "$dest/corpus.jsonl" >"$dest/eval-expanded.json"
"$python" -m ustc_search evaluate tests/gold_wave3.json --corpus "$dest/corpus.jsonl" >"$dest/eval-wave3.json"
"$python" - "$dest" <<'PY'
import json
import sys
from pathlib import Path

from ustc_search.web import create_app

base = Path(sys.argv[1])
results = json.loads((base / "eval-wave3.json").read_text(encoding="utf-8"))
assert all(row["rank"]["full"] for row in results["results"] if row["body_only"]), results
assert results["full_hits_at_5"] >= 5, results
client = create_app().test_client()
assert "输入关键词".encode() in client.get("/").data
response = client.get("/", query_string={"q": "文博院 承担 后果"})
assert response.status_code == 200 and b"2563d45f-4eb8-4819-b7ef-10b48a315124.doc" in response.data
assert "未找到匹配文件".encode() in client.get("/", query_string={"q": "qzxnonexistent542173"}).data
print("Web verified: empty query, DOC body-only hit, no results")
PY
printf '%s\n' complete >"$dest/verified"
