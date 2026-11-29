#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
source scripts/cluster.sh
[[ -x "$JAVA_HOME/bin/java" ]] || { echo "Install JDK 11 first; see README.md" >&2; exit 1; }
mkdir -p "$USTC_HOME/downloads"
fetch() {
  local url="$1" home="$2" bin="$3" file expected actual
  [[ ! -x "$home/bin/$bin" ]] || return 0
  file="$USTC_HOME/downloads/${url##*/}"
  if [[ ! -s "$file" ]]; then
    curl --fail --location --retry 2 --output "$file.part" "$url"
    mv -- "$file.part" "$file"
  fi
  curl --fail --silent --show-error --location --retry 2 --output "$file.sha512" "$url.sha512"
  expected="$(grep -Eio '[0-9a-f]{128}' "$file.sha512" | head -1 | tr A-F a-f)"
  actual="$(sha512sum "$file" | cut -d' ' -f1)"
  [[ "$expected" == "$actual" ]] || { echo "Invalid SHA-512 for $file" >&2; exit 1; }
  tar -xzf "$file" -C "$USTC_HOME"
  [[ -x "$home/bin/$bin" ]]
}
fetch https://dlcdn.apache.org/hadoop/common/hadoop-3.4.3/hadoop-3.4.3.tar.gz "$HADOOP_HOME" hadoop
fetch https://dlcdn.apache.org/hbase/2.6.7/hbase-2.6.7-hadoop3-bin.tar.gz "$HBASE_HOME" hbase
python3 -m venv "$USTC_HOME/venv"
"$USTC_HOME/venv/bin/python" -m pip install -r requirements.txt
