"""Render the checked expansion report from local measurements."""

import argparse
import json
import re
import shutil
from pathlib import Path


def file_json(base, name):
    return json.loads((base / name).read_text(encoding="utf-8"))


def metric_row(label, p):
    http = p["http_wall"]
    search = p["python_search_thread_cpu"]
    tokenizer = p["python_tokenizer_thread_cpu"]
    return (f"| {label} | {p['serial_requests']} | {http['p50_ms']:.2f} / {http['p95_ms']:.2f} "
            f"| {search['p50_ms']:.2f} / {search['p95_ms']:.2f} "
            f"| {tokenizer['p50_ms']:.2f} / {tokenizer['p95_ms']:.2f} "
            f"| {p['python_process_rss_mib']:.1f} |")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", default="data/expanded", type=Path)
    parser.add_argument("--date", required=True)
    data, day = (args := parser.parse_args()).data, args.date
    if not (data / "verified").is_file():
        parser.error("Missing end-to-end verification marker")
    coverage = file_json(data, "coverage.json")
    sites = coverage["sites"]
    totals = coverage["totals"]
    kept = [site for site in sites.values() if site["reference"]]
    counted = sum(site["indexed"] > 0 for site in kept)
    references = sum(site["indexed"] for site in kept)
    counts = file_json(data, "count-1.json")
    if counts != file_json(data, "count-2.json") or counts["docs"] != totals["indexed"]:
        raise ValueError("Document/posting totals do not match")
    digest = (data / "index-1.sha256").read_text().strip()
    if digest != (data / "index-2.sha256").read_text().strip() or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Rebuilt posting checksums do not match")
    jobs = [re.search(r"Job (job_\d+_\d+) completed successfully", (data / f"build-{run}.log").read_text()).group(1)
            for run in (1, 2)]
    tests = (data / "unit.log").read_text()
    tests_count = int(re.search(r"Ran (\d+) tests", tests).group(1))
    web = (data / "verified").read_text().strip()
    if not tests.rstrip().endswith("OK") or web != "complete":
        raise ValueError("Tests not complete")
    output = [
        f"# 扩站验收报告（{day}）",
        "",
        f"对作业 PDF 列出的 **{len(kept)} 个参考站点**逐项处理，**{counted} 个站点获得可检索内容**。"
        f"参考站点合计 {references} 条；保留首轮额外的研究生院，最终共 **{totals['indexed']} 条去重文档**"
        f"（HTML {totals['html']}、PDF {totals['pdf']}、DOCX {totals['docx']}）。",
        "",
        "## 站点采集统计",
        "",
        "优先使用下载、文档和表格专栏；未找到同站公开下载时，采集已核验的相关公开文件。"
        "新增站按栏目和站点设置采集上限，不代表整站全量。逐栏目链接、分页和失败原因见[机器可读统计](reports/coverage.json)。",
        "",
        "| 站点 | 栏目页 | 发现 | 入库 | HTML | PDF | DOCX | 跳过 | 失败 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for site in sites.values():
        keys = ("name", "list_pages", "discovered", "indexed", "html", "pdf", "docx", "skipped", "failed")
        output.append("| " + " | ".join(str(site[k]) for k in keys) + " |")
    output += [
        "",
        "- 青春科大：校外入口要求统一认证。",
        "- 科技成果转化处：下载栏目可见，16 条详情仅限校内地址。",
        "- VISTA 全球化学习平台：入口返回前端应用壳，未核验到公开文档清单。",
        "- 信息科学实验中心：PDF 的旧入口返回错误，改用同站的公开「文档下载」栏目。",
        "",
        "## 索引和查询验收",
        "",
        f"- YARN 两次构建：{jobs[0]}、{jobs[1]}。HBase 两次均为 **{counts['docs']} 条文档、"
        f"{counts['postings']:,} 条倒排记录**；两份 HDFS 索引 SHA-256 相同：`{digest}`。",
        f"- {tests_count} 项单元测试通过，使用真实 HBase 数据的网页测试覆盖空查询、扩展站点附件查询和无结果提示。",
        "",
        "| 查询集 | 标题＋正文前 5 | 仅标题前 5 |",
        "| --- | ---: | ---: |",
    ]
    for title, name in (("首轮回归", "eval-regression.json"), ("扩站", "eval-expanded.json")):
        result = file_json(data, name)
        n = result["queries"]
        output.append(f"| {title} | {result['full_hits_at_5']}/{n} | {result['title_hits_at_5']}/{n} |")
    output += [
        "",
        "## Python 中间层延迟",
        "",
        "WSL 本机、预热后顺序发送回环 HTTP 请求，使用首轮 10 条查询各重复 4 次。"
        "搜索线程 CPU 含分词、结果处理及 Thrift 客户端计算，排除阻塞等待；进程 RSS 不含 Hadoop/HBase JVM。",
        "",
        "| 索引 | 请求数 | HTTP 墙钟 P50/P95（ms） | 搜索线程 CPU P50/P95（ms）"
        " | 分词 CPU P50/P95（ms） | Python RSS（MiB） |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    if (data / "benchmark-base.json").is_file():
        output.append(metric_row("首轮", file_json(data, "benchmark-base.json")))
    output.append(metric_row("扩站", file_json(data, "benchmark.json")))
    output += [
        "",
        "这组数据说明本次本地串行查询的总耗时显著高于 Python 搜索线程 CPU 时间，优先排查连接和 HBase RPC，"
        "旧表与新建表的存储和缓存状态不同，表格不是扩站前后的公平速度对照，也不是 Java/C++ 对照或并发压测。",
    ]
    Path("RESULTS.md").write_text("\n".join(output) + "\n", encoding="utf-8")
    Path("reports").mkdir(exist_ok=True)
    shutil.copyfile(data / "coverage.json", "reports/coverage.json")


if __name__ == "__main__":
    main()
