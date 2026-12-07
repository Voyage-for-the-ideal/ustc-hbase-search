# 中科大公开文件检索

按关键词和发布日期，查找中科大各部门公开发布的表格、办事指南和通知。一个从文档采集、倒排索引到网页搜索的课程项目。

[搜索演示](#搜索演示) · [快速开始](#快速开始) · [系统架构](#系统架构) · [验收结果](#验收结果)

## 搜索演示

搜索 `原件`，在「标题＋正文」模式命中《示例申请表》；切到「仅标题」则无结果，因为这个词只出现在正文中。

![样例数据：搜索原件，在标题＋正文模式下命中示例申请表](hbase/docs/search-demo.png)

上图使用仓库自带的两条**样例数据**。实际检索支持 HTML、PDF、DOCX 和旧版 DOC 正文，可按发布日期筛选，按相关度或发布时间排序，并从结果打开原文。

## 验收结果

**632 篇去重文档 · 25 个站点有文档入库（配置 28 个）· 99,133 条倒排记录**

数据来自 [2026-11-29 验收快照](hbase/RESULTS.md)。在这份快照中，搜索 `文博院 承担 后果` 时，一份旧版 Word 文件凭正文命中排名第 1；仅搜索标题时未命中。同一份语料两次运行 MapReduce，生成的索引校验值一致。

## 快速开始

请在 Ubuntu 24.04 x86_64 或 WSL 的 Ubuntu 终端中[克隆仓库](hbase/docs/github-linux.md#首次拉取)。首次使用请先按[运行手册安装依赖](hbase/README.md#安装依赖)。在仓库的 `hbase/` 目录执行下列命令。样例已随仓库提供，无需采集外部站点。

```bash
bash scripts/cluster.sh start
export USTC_TABLE_PREFIX=ustc_smoke_
bash scripts/build.sh tests/fixture.jsonl
"${USTC_HOME:-$HOME/.local/ustc-hbase-search}/venv/bin/python" -m ustc_search serve
```

打开[本地检索页](http://127.0.0.1:5000/)，搜索 `原件`，再切换到「仅标题」并提交，比较两种结果。建索引和启动网页使用同一个 `USTC_TABLE_PREFIX`。试用结束后，按 `Ctrl+C` 退出网页服务，再运行 `bash scripts/cluster.sh stop`。

## 系统架构

```mermaid
flowchart TB
    subgraph OFFLINE[离线建索引]
        direction LR
        Files["官网公开文件<br/>采集、解析与去重"] --> HDFS["HDFS<br/>保存语料与索引"]
        HDFS <-->|构建倒排索引| YARN[YARN MapReduce]
    end
    OFFLINE -->|从 HDFS 加载语料和索引| HBase[(HBase 文档与索引)]
    subgraph ONLINE[在线检索]
        direction LR
        Browser[浏览器] <-->|搜索与结果| Flask[Flask]
    end
    HBase <-->|Flask 通过 Thrift 查询| ONLINE
```

## 文档

- [运行手册](hbase/README.md) — 采集和建索引、日期补齐、远程访问、重跑验收
- [GitHub 到 Linux 部署指南](hbase/docs/github-linux.md) — 首次部署和更新
- [完整验收报告](hbase/RESULTS.md) · [逐站、逐栏目统计](hbase/reports/coverage.json)
