# 中科大公开文件检索 · 运行手册

[返回项目首页](../README.md)

检索中科大官网公开文件，优先采集中科大官网公开发布的表格、下载文档和办事指南。HDFS 存语料，YARN MapReduce 构建倒排索引，HBase 提供在线检索。

- [最新验收](RESULTS.md) · [逐站、逐栏目统计](reports/coverage.json) · [上一轮验收与性能测量](reports/second-pass.md) · [首轮验收](reports/first-pass.md)
- [23 个参考站点及补充站点](config/reference_sites.json) · [从 GitHub 部署到 Linux](docs/github-linux.md)

## 安装依赖

在 Ubuntu 24.04 x86_64（或 WSL）的 Ubuntu 终端中进入本目录。默认把软件包、虚拟环境、日志和服务数据放在 `~/.local/ustc-hbase-search`。网页、HBase Thrift 等端点绑定本机回环地址；保留入站防火墙，YARN Shuffle 使用 Hadoop 默认监听方式。请勿与占用相同端口的集群同时运行。

```bash
sudo apt-get update
sudo apt-get install -y openjdk-11-jdk-headless python3-venv curl antiword
export JAVA_HOME=/usr/lib/jvm/java-11-openjdk-amd64
bash scripts/install.sh
```

## 启动集群并验证

```bash
bash scripts/cluster.sh start
py="${USTC_HOME:-$HOME/.local/ustc-hbase-search}/venv/bin/python"
"$py" -m unittest discover -s tests -v
```

第一次安装，可先用合成样例验证集群：

```bash
USTC_TABLE_PREFIX=ustc_smoke_ bash scripts/build.sh tests/fixture.jsonl
USTC_TABLE_PREFIX=ustc_smoke_ "$py" -m ustc_search query 原件
```

## 采集、建索引与运行网页

采集语料、建索引并启动搜索：

```bash
bash scripts/crawl-expanded.sh
export USTC_TABLE_PREFIX=ustc_wave3_
bash scripts/build.sh data/wave3/corpus.jsonl
"$py" -m ustc_search count
"$py" -m ustc_search serve
```

打开 [本地检索页](http://127.0.0.1:5000/)。若已加载过同一快照，可直接设置同一表前缀后启动网页。远程演示时，本机用 `ssh -N -L 127.0.0.1:15000:127.0.0.1:5000 server` 建立隧道，再访问 [127.0.0.1:15000](http://127.0.0.1:15000/)；公网侧无需开放 HBase/Hadoop/Flask 端口。用完先退出网页服务，再运行 `bash scripts/cluster.sh stop`。

如果现有 HBase Thrift 服务在本机回环地址的其他端口，启动网页时设定 `USTC_THRIFT_PORT`；默认仍为 `9090`。

## 网页检索

关键词和发布日期可单独使用，也可组合。日期范围可只填一端，含起止当天；按日期筛选时，仅显示标有有效日期的文件。关键词检索默认按相关度排序，可切换到最新发布；只按日期时默认显示最新发布。每次最多展示 10 条。

日期来自索引里的源站日期字段；附件可能沿用来源页面的日期。校徽采用[中国科学技术大学校方发布的标准蓝色版本](https://djyszw.ustc.edu.cn/info/1070/6835.htm)，图片由本地服务提供。

## 补齐已有快照的日期

对缺少日期的记录，可核对源站后，在语料 JSONL 的副本中补充 `date` 字段（格式为 `YYYY-MM-DD`），并另记日期出处。保留原快照，用新表前缀导入补齐后的语料；启动网页时沿用该前缀。

## 重跑验收

先启动实验集群并生成对应语料，再运行：

```bash
bash scripts/verify-expanded.sh
"$py" scripts/render-results.py --date "$(date +%F)"
```

验收会用同一份 HDFS 语料两次运行 MapReduce，比较 HBase 计数和索引校验值，并跑三组查询。现场源站变化时，先检查验收集里的原文链接。可另运行 `"$py" -m ustc_search.benchmark` 测试本机 HTTP 查询延迟。

## 采集与搜索口径

- 只访问配置中的官方主机；先查 robots，每站单路请求、约一秒或更长间隔。扩站通常每栏目最多 3 页、每站最多检查 45 个不同条目，首轮 5 栏目仍按原规则采集。
- 支持 HTML、PDF、DOCX 和 Word 97–2003 OLE 格式的 `.doc` 正文。旧 Word 由限时的 `antiword` 子进程解析；扩展名与二进制类型不符、格式不支持或正文为空的文件按原因记录。采集原件和语料留在本地。
- HTML 按规范化 URL 去重，附件按内容哈希去重。MapReduce 按词和文档 ID 汇总标题、正文命中。HBase 在线查询给标题 3 分、正文 1 分，同分优先较新发布日期。
- 重导同一份语料覆盖相同行键；换语料时用新表前缀，例如 `ustc_next_`，以免混入旧索引。运行目录和本轮语料与上一轮分开保留。
