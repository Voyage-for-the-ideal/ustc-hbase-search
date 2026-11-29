# 中科大公开文件检索

大数据系统课程实验。采集五个公开下载栏目，将清洗后的语料保存到 HDFS，运行 Hadoop Streaming 作业构建倒排索引，再从 HBase 查询标题和正文。

## 在 WSL Ubuntu 24.04 运行

从 Ubuntu shell 进入本目录。默认把 Hadoop、HBase、Python 虚拟环境、日志和服务数据放在 `~/.local/ustc-hbase-search`，网页、HBase Thrift 等端点绑定本机回环地址。YARN Shuffle 使用 Hadoop 默认监听方式；只在本地实验环境运行，保持入站防火墙开启。请勿与其他占用相同端口的集群同时运行。

```bash
sudo apt-get update
sudo apt-get install openjdk-11-jdk-headless python3-venv curl
bash scripts/install.sh
bash scripts/cluster.sh start
py="$HOME/.local/ustc-hbase-search/venv/bin/python"
"$py" -m unittest discover -s tests -v
```

可以先用合成样例验证 HDFS、YARN、HBase：

```bash
USTC_TABLE_PREFIX=ustc_smoke_ bash scripts/build.sh tests/fixture.jsonl
USTC_TABLE_PREFIX=ustc_smoke_ "$py" -m ustc_search query 原件
```

然后运行真实语料：

```bash
"$py" -m ustc_search crawl
bash scripts/build.sh
"$py" -m ustc_search count
"$py" -m ustc_search evaluate tests/gold.json --corpus data/corpus.jsonl
"$py" -m ustc_search serve
```

浏览器打开 [本地检索页](http://127.0.0.1:5000/)。结束时先退出网页服务，再运行 `bash scripts/cluster.sh stop`。如果组件启动失败，查看运行目录下的 `log/`。

## 数据与索引

- 栏目入口在 `config/sites.json`。只采集配置域名上的栏目、详情和公开附件，遵守 robots 规则，每站顺序请求，默认至少间隔一秒。记录失效链接、未支持格式和解析失败；跳过疑似包含个人记录的名单类条目。
- HTML 按 URL，PDF 和 DOCX 按内容 SHA-256 去重。原件不提交。抽取后的正文、元数据和分词结果写入 `data/corpus.jsonl`，并按快照放到 HDFS。按站统计输出到 `data/coverage.json`。
- MapReduce 的键为「词 + 文档 ID」，值标记标题或正文命中。HBase 的两个表默认是 `ustc_live_docs` 和 `ustc_live_postings`。标题命中权重 3，正文权重 1；同分优先较新日期，再按文档 ID 排序。仅标题模式使用同一套分词和评分基线。
- 同一份语料重复运行 `build.sh` 会从同一 HDFS 输入重建索引，并覆盖相同 HBase 行键。换用不同语料时，为 `build.sh` 和查询命令设置同一个**新** `USTC_TABLE_PREFIX`（例如 `ustc_next_`），避免保留旧索引项。首次建表、加载成功后才记录快照。
- [验收结果](RESULTS.md)与[固定查询集](tests/gold.json)随源码提交；下载原件、原始语料、日志、凭据和运行环境留在本地。
