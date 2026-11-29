#!/usr/bin/env bash
# Runs only the services configured under this experiment's runtime directory.
set -euo pipefail
export USTC_HOME="${USTC_HOME:-$HOME/.local/ustc-hbase-search}"
export JAVA_HOME="${JAVA_HOME:-/usr/lib/jvm/java-11-openjdk-amd64}"
export HADOOP_HOME="$USTC_HOME/hadoop-3.4.3"
export HBASE_HOME="$USTC_HOME/hbase-2.6.7-hadoop3"
export HADOOP_CONF_DIR="$USTC_HOME/conf/hadoop"
export HBASE_CONF_DIR="$USTC_HOME/conf/hbase"
export HADOOP_LOG_DIR="$USTC_HOME/log/hadoop" HBASE_LOG_DIR="$USTC_HOME/log/hbase"
export HADOOP_PID_DIR="$USTC_HOME/pid/hadoop" HBASE_PID_DIR="$USTC_HOME/pid/hbase"
export HADOOP_MAPRED_HOME="$HADOOP_HOME" HADOOP_HEAPSIZE_MAX=512m HBASE_HEAPSIZE=512
export HBASE_MANAGES_ZK=false HBASE_DISABLE_HADOOP_CLASSPATH_LOOKUP=true
export PATH="$JAVA_HOME/bin:$HADOOP_HOME/bin:$HBASE_HOME/bin:$PATH"
if [[ "${BASH_SOURCE[0]}" != "$0" ]]; then return; fi
for bin in "$JAVA_HOME/bin/java" "$HADOOP_HOME/bin/hdfs" "$HBASE_HOME/bin/hbase"; do
  [[ -x "$bin" ]] || { echo "Missing prerequisite: $bin" >&2; exit 1; }
done

write_config() {
  mkdir -p "$HADOOP_CONF_DIR" "$HBASE_CONF_DIR" "$HADOOP_LOG_DIR" "$HBASE_LOG_DIR" \
    "$HADOOP_PID_DIR" "$HBASE_PID_DIR" "$USTC_HOME/state"
  python3 - "$USTC_HOME" <<'PYTHON'
import pathlib
import sys
import xml.etree.ElementTree as ET

root = pathlib.Path(sys.argv[1])
configs = {
    "hadoop/core-site.xml": {
        "fs.defaultFS": "hdfs://127.0.0.1:8020",
        "hadoop.tmp.dir": str(root / "state/hadoop"),
    },
    "hadoop/hdfs-site.xml": {
        "dfs.replication": "1",
        "dfs.namenode.name.dir": str(root / "state/name"),
        "dfs.datanode.data.dir": str(root / "state/data"),
        "dfs.namenode.http-address": "127.0.0.1:9870",
        "dfs.datanode.address": "127.0.0.1:9866",
        "dfs.datanode.http.address": "127.0.0.1:9864",
        "dfs.datanode.ipc.address": "127.0.0.1:9867",
    },
    "hadoop/yarn-site.xml": {
        "yarn.resourcemanager.hostname": "127.0.0.1",
        "yarn.resourcemanager.bind-host": "127.0.0.1",
        "yarn.nodemanager.bind-host": "127.0.0.1",
        "yarn.nodemanager.hostname": "localhost",
        "yarn.nodemanager.aux-services": "mapreduce_shuffle",
        "yarn.nodemanager.resource.memory-mb": "2048",
        "yarn.nodemanager.resource.cpu-vcores": "2",
        "yarn.nodemanager.vmem-check-enabled": "false",
        "yarn.scheduler.minimum-allocation-mb": "256",
        "yarn.scheduler.maximum-allocation-mb": "2048",
        "yarn.nodemanager.env-whitelist": "JAVA_HOME,HADOOP_COMMON_HOME,HADOOP_HDFS_HOME,"
          "HADOOP_CONF_DIR,CLASSPATH_PREPEND_DISTCACHE,HADOOP_YARN_HOME,HADOOP_MAPRED_HOME",
    },
    "hadoop/mapred-site.xml": {
        "mapreduce.framework.name": "yarn",
        "mapreduce.application.classpath": "$HADOOP_MAPRED_HOME/share/hadoop/mapreduce/*,"
           "$HADOOP_MAPRED_HOME/share/hadoop/mapreduce/lib/*",
        "yarn.app.mapreduce.am.resource.mb": "512",
        "yarn.app.mapreduce.am.command-opts": "-Xmx352m",
        "mapreduce.map.memory.mb": "384",
        "mapreduce.reduce.memory.mb": "384",
        "mapreduce.map.java.opts": "-Xmx256m",
        "mapreduce.reduce.java.opts": "-Xmx256m",
    },
    "hbase/hbase-site.xml": {
        "hbase.cluster.distributed": "true",
        "hbase.rootdir": "hdfs://127.0.0.1:8020/hbase",
        "hbase.zookeeper.quorum": "127.0.0.1",
        "hbase.zookeeper.property.clientPortAddress": "127.0.0.1",
        "hbase.zookeeper.property.dataDir": str(root / "state/zookeeper"),
        "hbase.master.ipc.address": "127.0.0.1",
        "hbase.regionserver.ipc.address": "127.0.0.1",
        "hbase.unsafe.regionserver.hostname": "localhost",
        "hbase.master.hostname": "localhost",
        "hbase.master.info.port": "-1",
        "hbase.regionserver.info.port": "-1",
        "hbase.thrift.info.port": "-1",
    },
}
for relative, values in configs.items():
    config = ET.Element("configuration")
    for name, value in values.items():
        prop = ET.SubElement(config, "property")
        ET.SubElement(prop, "name").text = name
        ET.SubElement(prop, "value").text = value
    ET.indent(config)
    ET.ElementTree(config).write(root / "conf" / relative, encoding="UTF-8", xml_declaration=True)
# Give YARN, Hadoop and HBase their standard logging defaults.
for component, default in [("hadoop", root / "hadoop-3.4.3/etc/hadoop"),
                           ("hbase", root / "hbase-2.6.7-hadoop3/conf")]:
    for name in ("log4j.properties", "log4j2.properties", "hadoop-policy.xml", "container-executor.cfg", "capacity-scheduler.xml"):
        original = default / name
        if original.is_file():
            (root / "conf" / component / name).write_bytes(original.read_bytes())
PYTHON
  cp "$HADOOP_CONF_DIR/core-site.xml" "$HBASE_CONF_DIR/core-site.xml"
  cp "$HADOOP_CONF_DIR/hdfs-site.xml" "$HBASE_CONF_DIR/hdfs-site.xml"
}

alive_pidfile() {
  local pid
  [[ -r "$1" ]] && read -r pid < "$1" && [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null
}

start_hadoop() {
  local command="$1" service="$2" ident
  ident="${HADOOP_IDENT_STRING:-$(id -un)}"
  if ! alive_pidfile "$HADOOP_PID_DIR/hadoop-$ident-$service.pid"; then
    "$command" --daemon start "$service"
  fi
}

start_hbase() {
  local service="$1"
  shift
  if ! alive_pidfile "$HBASE_PID_DIR/hbase-${HBASE_IDENT_STRING:-$(id -un)}-$service.pid"; then
    "$HBASE_HOME/bin/hbase-daemon.sh" start "$service" "$@"
  fi
}

wait_port() {
  for ((i=0;i<60;i++)); do
    if (echo >/dev/tcp/127.0.0.1/"$1") 2>/dev/null; then return 0; fi
    sleep 1
  done
  echo "Port $1 did not open; see $USTC_HOME/log" >&2 && return 1
}

case "${1:-start}" in
  start)
    write_config
    if [[ ! -e "$USTC_HOME/state/name/current/VERSION" ]]; then
      hdfs namenode -format -nonInteractive >"$HADOOP_LOG_DIR/format.log" 2>&1
    fi
    start_hadoop hdfs namenode
    start_hadoop hdfs datanode
    wait_port 8020
    hdfs dfsadmin -safemode wait
    hdfs dfs -mkdir -p /hbase /ustc-search
    start_hadoop yarn resourcemanager
    start_hadoop yarn nodemanager
    mkdir -p "$USTC_HOME/state/zookeeper"
    printf '%s\n' "dataDir=$USTC_HOME/state/zookeeper" 'clientPort=2181' \
      'clientPortAddress=127.0.0.1' 'admin.enableServer=false' > "$HBASE_CONF_DIR/zoo.cfg"
    if ! (echo >/dev/tcp/127.0.0.1/2181) 2>/dev/null; then
      nohup "$HBASE_HOME/bin/hbase" org.apache.zookeeper.server.ZooKeeperServerMain "$HBASE_CONF_DIR/zoo.cfg" \
        </dev/null >>"$HBASE_LOG_DIR/zookeeper.out" 2>&1 &
      printf '%s\n' "$!" > "$HBASE_PID_DIR/zookeeper.pid"
    fi
    wait_port 2181
    start_hbase master
    start_hbase regionserver
    start_hbase thrift -b 127.0.0.1 -p 9090 -threadpool
    wait_port 9090
    echo "HDFS + YARN + HBase Thrift started; logs: $USTC_HOME/log"
    ;;
  stop)
    for svc in thrift regionserver master; do
      "$HBASE_HOME/bin/hbase-daemon.sh" stop "$svc" || true
    done
    if [[ -s "$HBASE_PID_DIR/zookeeper.pid" ]]; then
      zk_pid="$(cat "$HBASE_PID_DIR/zookeeper.pid")"
      if [[ "$zk_pid" =~ ^[0-9]+$ ]] && ps -p "$zk_pid" -o args= | grep -Fq "$HBASE_CONF_DIR/zoo.cfg"; then
        kill "$zk_pid"
      fi
    fi
    for svc in nodemanager resourcemanager; do yarn --daemon stop "$svc" || true; done
    for svc in datanode namenode; do hdfs --daemon stop "$svc" || true; done
    ;;
  *) echo "Usage: bash scripts/cluster.sh [start|stop]" >&2; exit 2 ;;
esac
