#!/usr/bin/env bash
# Stage a stable corpus, rebuild with YARN, and load HBase. No live crawl here.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
source scripts/cluster.sh
export USTC_TABLE_PREFIX="${USTC_TABLE_PREFIX:-ustc_live_}"
[[ "$USTC_TABLE_PREFIX" =~ ^[a-z][a-z0-9_]{0,28}_$ ]] || { echo 'Invalid USTC_TABLE_PREFIX' >&2; exit 2; }
corpus="${1:-data/corpus.jsonl}"
[[ -s "$corpus" ]] || { echo "Missing or empty corpus: $corpus" >&2; exit 1; }
python="${USTC_PYTHON:-$USTC_HOME/venv/bin/python}"
digest="$(sha256sum "$corpus" | cut -d' ' -f1)"
base="/ustc-search/$USTC_TABLE_PREFIX"
source_hdfs="$base/$digest/corpus.jsonl"
if hdfs dfs -test -e "$base/snapshot"; then
    old="$(hdfs dfs -cat "$base/snapshot")"
    [[ "$old" == "$digest" ]] || { echo 'Use a fresh USTC_TABLE_PREFIX for a different corpus' >&2; exit 1; }
fi
stage="$(mktemp -d "$USTC_HOME/load.XXXXXXXX")"
trap 'rm -f -- "$stage/corpus.jsonl" "$stage/postings.tsv" "$stage/snapshot"; rmdir -- "$stage"' EXIT
out="$base/$digest/index-$(basename "$stage")"
hdfs dfs -mkdir -p "$base/$digest"
if ! hdfs dfs -test -e "$source_hdfs"; then
    hdfs dfs -put "$corpus" "$source_hdfs"
fi
echo "HDFS input: $source_hdfs"
echo "HDFS index output: $out"
hadoop jar "$HADOOP_HOME/share/hadoop/tools/lib/hadoop-streaming-3.4.3.jar" \
    -D mapreduce.job.name=ustc-search-inverted-index \
    -D mapreduce.job.reduces=1 \
    -files ustc_search/mapper.py,ustc_search/reducer.py \
    -input "$source_hdfs" -output "$out" \
    -mapper 'python3 mapper.py' -reducer 'python3 reducer.py'
hdfs dfs -test -e "$out/_SUCCESS"
hdfs dfs -get "$source_hdfs" "$stage/corpus.jsonl"
hdfs dfs -cat "$out/part-*" > "$stage/postings.tsv"
"$python" -m ustc_search load "$stage/corpus.jsonl" "$stage/postings.tsv"
printf '%s\n' "$digest" > "$stage/snapshot"
hdfs dfs -put -f "$stage/snapshot" "$base/snapshot"
