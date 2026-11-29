# 中科大公开文件检索

大数据系统课程实验：优先采集中科大各站公开下载目录、表格和文档。HDFS 存语料，YARN MapReduce 构建倒排索引，HBase 提供在线检索。

- [扩站验收与延迟测量](RESULTS.md) · [逐站、逐栏目统计](reports/coverage.json) · [首轮 5 栏目验收](reports/first-pass.md)
- [作业 PDF 的 23 个参考站点和实际栏目配置](config/reference_sites.json)；另保留首轮的研究生院补充站，单独计数。

## 在 WSL Ubuntu 24.04 运行

从 Ubuntu shell 进入本目录。默认把软件包、虚拟环境、日志和服务数据放在 `~/.local/ustc-hbase-search`。网页、HBase Thrift 等端点绑定本机回环地址；YARN Shuffle 使用 Hadoop 默认监听方式，只在本地实验环境运行，保持入站防火墙开启。请勿与占用相同端口的其他集群同时运行。

```bash
sudo apt-get update
sudo apt-get install openjdk-11-jdk-headless python3-venv curl
bash scripts/install.sh
bash scripts/cluster.sh start
py="$HOME/.local/ustc-hbase-search/venv/bin/python"
"$py" -m unittest discover -s tests -v
```

首次安装可用合成样例验证服务：

```bash
USTC_TABLE_PREFIX=ustc_smoke_ bash scripts/build.sh tests/fixture.jsonl
USTC_TABLE_PREFIX=ustc_smoke_ "$py" -m ustc_search query 原件
```

采集扩站语料并运行搜索：

```bash
bash scripts/crawl-expanded.sh
export USTC_TABLE_PREFIX=ustc_expanded_
bash scripts/build.sh data/expanded/corpus.jsonl
"$py" -m ustc_search count
"$py" -m ustc_search evaluate tests/gold.json --corpus data/expanded/corpus.jsonl
"$py" -m ustc_search evaluate tests/gold_expanded.json --corpus data/expanded/corpus.jsonl
"$py" -m ustc_search.benchmark
"$py" -m ustc_search serve
```

打开 [本地检索页](http://127.0.0.1:5000/)。启动过服务且已有验收快照的本机，可跳过采集和建索引，设置相同的 `USTC_TABLE_PREFIX` 后直接启动网页。结束时退出网页服务，再运行 `bash scripts/cluster.sh stop`。

## 重跑验收

先启动实验集群并生成扩站语料，然后运行：

```bash
bash scripts/verify-expanded.sh
"$py" scripts/render-results.py --date "$(date +%F)"
```

这会用同一份 HDFS 语料运行两次 MapReduce，并比较 HBase 计数与索引校验值。查询期望值基于本次可访问的站点；若源站变更，先检查验收集中的原文链接。

## 采集与搜索口径

- 只访问配置中的官方主机。先查 robots；每站单路请求，间隔至少一秒。新增栏目通常每栏目最多 3 页、每站最多 45 个不同条目，首轮 5 栏目仍按原规则采集。下载类栏目优先，无同站下载入口时才使用公开章程、指南或相关文件。
- 支持 HTML、PDF 和 DOCX 正文；旧版 Office 格式、无可提取文本、登录或仅校内访问的条目分别统计。HTML 按规范化 URL 去重，附件按内容哈希去重。只把统计、配置、代码和测试样例提交到 GitHub，语料和抓取数据留在本地。
- MapReduce 按「词 + 文档 ID」汇总标题和正文命中。HBase 文档表存元数据与正文，索引表供查询按词前缀扫描。标题命中计 3 分、正文计 1 分，同分先按发布日期倒序。网页可切换仅标题基线。
- 同一份语料重跑会覆盖同样的 HBase 行键；更换语料时给实验设置新表前缀（如 `ustc_next_`），以免留下旧索引。扩站和首轮验收使用不同表前缀。
