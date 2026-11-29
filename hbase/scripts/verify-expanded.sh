#!/usr/bin/env bash
# Run the actual HDFS/YARN/HBase acceptance checks on the expanded snapshot.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
source scripts/cluster.sh
python="${USTC_PYTHON:-$USTC_HOME/venv/bin/python}"
export USTC_TABLE_PREFIX="${USTC_TABLE_PREFIX:-ustc_expanded_}"
dest=data/expanded
rm -f -- "$dest/verified"
"$python" -m unittest discover -s tests -v >"$dest/unit.log" 2>&1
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
"$python" -m ustc_search.benchmark >"$dest/benchmark.json"
"$python" - <<'PY'
from ustc_search.web import create_app

client = create_app().test_client()
assert '输入关键词'.encode() in client.get('/').data
response = client.get('/', query_string={'q': '南区 体育活动场馆 使用申请表'})
assert response.status_code == 200 and b'f68a3f76-12bc-49b1-b830-1f3ba801f9d5.docx' in response.data
assert '未找到匹配文件'.encode() in client.get('/', query_string={'q': 'qzxnonexistent542173'}).data
print('Web verified: empty, expanded source, no results')
PY
printf '%s\n' complete >"$dest/verified"
