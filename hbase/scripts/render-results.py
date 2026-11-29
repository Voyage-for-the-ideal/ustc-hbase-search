"""Render the checked third-wave acceptance report."""

import argparse
import json
import re
import shutil
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", default="data/wave3", type=Path)
    parser.add_argument("--date", required=True)
    args = parser.parse_args()
    data = args.data

    def read(name):
        return (data / name).read_text(encoding="utf-8")

    def load(name):
        return json.loads(read(name))

    if read("verified").strip() != "complete":
        parser.error("Missing end-to-end verification marker")
    coverage = load("coverage.json")
    sites = coverage["sites"]
    totals = coverage["totals"]
    additions = [item for item in sites.values() if item["wave"] == 3]
    if len(additions) != 4 or not all(item["indexed"] for item in additions):
        raise ValueError("The four new sites must all contribute documents")
    docs_new = sum(item["indexed"] for item in additions)
    legacy_new = sum(item["doc"] for item in additions)
    covered = sum(item["indexed"] > 0 for item in sites.values())
    counts = load("count-1.json")
    if counts != load("count-2.json") or counts["docs"] != totals["indexed"]:
        raise ValueError("HBase counts do not match")
    digest = read("index-1.sha256").strip()
    if digest != read("index-2.sha256").strip() or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Rebuilt posting checksums do not match")
    jobs = [re.search(r"Job (job_\d+_\d+) completed successfully", read(f"build-{run}.log")).group(1)
            for run in (1, 2)]
    unit = read("unit.log")
    tests = int(re.search(r"Ran (\d+) tests", unit).group(1))
    if not unit.rstrip().endswith("OK"):
        raise ValueError("Unit tests did not pass")

    md_code = chr(96)
    lines = [
        f"# 四站扩展和旧 Word 正文验收（{args.date}）",
        "",
        f"配置覆盖 {len(sites)} 个站点，其中 {covered} 个有文档入库。作业 PDF 的 {coverage['reference_sites']} 个参考站点"
        f"单独统计，其中 {coverage['reference_sites_indexed']} 个有文档入库。新增四站贡献 {docs_new} 条，"
        f"其中 {legacy_new} 条是旧版 DOC。",
        "",
        f"共 **{totals['indexed']} 条去重文档**：HTML {totals['html']}、PDF {totals['pdf']}、"
        f"DOCX {totals['docx']}、旧版 DOC **{totals['doc']}**。上一轮为 418 条；本轮重新采集，差值同时受新网站、"
        "旧格式补解析和源站变化影响。",
        "",
        "## 逐站统计",
        "",
        "入口和原因细目见[逐站、逐栏目 JSON](reports/coverage.json)。抓取设分页和条目上限，不是对整站全量扫描。"
        "栏目链接与正文附件都参与去重，统计不包含需登录或仅校内开放的材料。",
        "",
        "| 站点 | 栏目页 | 发现 | 入库 | HTML | PDF | DOCX | DOC | 跳过 | 失败 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for site in sites.values():
        keys = ("name", "list_pages", "discovered", "indexed", "html", "pdf", "docx", "doc", "skipped", "failed")
        lines.append("| " + " | ".join(str(site[key]) for key in keys) + " |")
    lines += [
        "",
        "## HDFS、MapReduce 和 HBase 验收",
        "",
        f"- 两次 YARN 作业 {jobs[0]}、{jobs[1]} 均成功。HBase 均得到 **{counts['docs']} 条文档、"
        f"{counts['postings']:,} 条倒排记录**。",
        f"- 两份 HDFS 索引 SHA-256 相同：{md_code}{digest}{md_code}。",
        f"- {tests} 项单元测试通过。网页验证空查询、无结果以及 HBase 中的真实旧版 DOC 正文查询。",
        "",
        "| 查询集 | 标题＋正文前 5 | 仅标题前 5 |",
        "| --- | ---: | ---: |",
    ]
    for title, name in (("首轮回归", "eval-regression.json"), ("上一轮扩站", "eval-expanded.json"),
                        ("四站新增和旧 Word", "eval-wave3.json")):
        result = load(name)
        n = result["queries"]
        lines.append(f"| {title} | {result['full_hits_at_5']}/{n} | {result['title_hits_at_5']}/{n} |")
    lines += ["", "### 新增查询明细", "",
              "| 查询 | 标题＋正文名次 | 仅标题名次 | 正文专属词 |",
              "| --- | ---: | ---: | --- |"]
    for row in load("eval-wave3.json")["results"]:
        lines.append(f"| {row['query']} | {row['rank']['full'] or '—'} | {row['rank']['title'] or '—'}"
                     f" | {'是' if row['body_only'] else '否'} |")
    lines += ["", "语言和查询流程保持不变；延迟口径与已测数字见[上一轮报告](reports/second-pass.md)。"]
    Path("RESULTS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    Path("reports").mkdir(exist_ok=True)
    shutil.copyfile(data / "coverage.json", "reports/coverage.json")


if __name__ == "__main__":
    main()
