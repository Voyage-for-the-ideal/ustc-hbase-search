"""Per-site acquisition and snapshot merge for the 23 PDF references."""

import argparse
import hashlib
import json
import logging
import re
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

from .crawl import (
    PERSONAL_LIST, Entry, FetchError, Fetcher, attachment_text, build_doc,
    SUPPORTED_ATTACHMENTS, canonical, kind_of, strip_html, text_date, valid_attachment,
)
from .text import clean, tokens

WEBPLUS = r"/(?:_t[0-9]+/)?20\d{2}/\d{4}/c\d+a\d+/pagem?\.(?:htm|psp)"
DETAIL = re.compile(
    WEBPLUS + r"|/article/\d+(?:/\d+)?/?|/Documentdownload/info\.aspx"
    r"|/download/[^/]+/?|/(?:cn_mobile/)?(?:wdxz|xwgg|xxgk)_show/\d+\.html"
    r"|/iat/(?:x\d+|wdxz)/\d{8}/\d+\.html|/[^?#]+\.html/attachment/[^/]+",
    re.I,
)
NAV = "nav, header, footer, .wp-menu, .col_path, .breadcrumb, .breadcrumbs, #header, #footer"
CONTENTS = (
    ".wp_articlecontent, .arti_content, .article-content, .article_content, .read, .entry-content, "
    ".single-content, .vsb_content, #vsb_content, .content-detail, .detail-content, "
    ".text-content, .articleCon, .art-content, article"
)
ONCLICK = re.compile(r"window\.open\(\s*['\"]([^'\"]+)['\"]")
AUTH = re.compile(r"/(?:nginx_auth|login|sso|oauth|cas)(?:[/?.]|$)", re.I)
PERSONAL_ADDENDUM = re.compile(r"获奖信息.*公示|候选人.*公示|考生名单|预录取名单")
RESTRICTED = re.compile(r"仅供校内参考.{0,8}请勿外传|内部资料.{0,8}请勿外传")
LIST_CAP = 3
DOC_CAP = 45
KEYS = ("attempted_columns", "list_pages", "list_errors", "discovered",
        "indexed", "html", "pdf", "docx", "doc", "skipped", "failed")


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def field_text(tag):
    return clean(tag.get_text(" ", strip=True)) if tag is not None else ""


def portal_link(base, link, host):
    """Read literal navigation links; no script execution or off-site redirects."""
    href = link.get("href")
    if not href or href.strip().lower().startswith("javascript:"):
        match = ONCLICK.search(link.get("onclick", ""))
        href = match.group(1).strip() if match else ""
    if not href:
        return ""
    url = canonical(base, href)
    if not url or urlsplit(url).hostname != host:
        return ""
    parts = urlsplit(url)
    if parts.path == "/redirect/url" and host == "yz.ustc.edu.cn":
        destination = parse_qs(parts.query).get("redirectUrl", [""])[0]
        url = canonical(base, destination) if destination else ""
        if urlsplit(url).hostname != host:
            return ""
    return url


def label_for(tag, base):
    child = tag.select_one("[title]")
    return clean(tag.get("title") or (child.get("title") if child else "") or field_text(tag)) or base


def parse_page(base, body):
    path = urlsplit(base).path
    text = field_text(body)
    if AUTH.search(path) or "验证身份才允许继续访问" in text:
        raise FetchError("authentication_required")
    if "仅允许校内地址访问" in text and len(text) < 400:
        raise FetchError("campus_network_required")
    if "访问地址不合法" in text and len(text) < 300:
        raise FetchError("official_entry_error")
    if "please enable it to continue" in text.casefold() and len(text) < 600:
        raise FetchError("javascript_shell")
    if "内部网站" in text and "身份认证" in text and len(text) < 300:
        raise FetchError("authentication_required")


def take_links(markup, base, host, site_id, column=None):
    """Collect document URLs, not general site navigation."""
    for node in markup.select(NAV):
        node.decompose()
    column = column or {}
    for link in markup.select(column.get("links", "a[href], [onclick]")):
        url = portal_link(base, link, host)
        if not url or url == base:
            continue
        parts = urlsplit(url)
        if not kind_of(url) and column.get("detail_path") and not re.fullmatch(column["detail_path"], parts.path):
            continue
        if not kind_of(url) and not DETAIL.fullmatch(parts.path):
            continue
        if not kind_of(url) and parts.path.rstrip("/").endswith(("/index.html", "/all")):
            continue
        if site_id == "job" and not kind_of(url) and not parts.path.casefold().endswith("/info.aspx"):
            continue
        title = label_for(link, "")
        if site_id == "ispc" and not kind_of(url) and not re.search(r"/c6299a\d+/", parts.path):
            continue
        if site_id == "teach" and not kind_of(url) and "/attachment/" not in parts.path:
            continue
        if site_id == "iat" and not kind_of(url) and not parts.path.startswith(urlsplit(base).path.rstrip("/") + "/"):
            continue
        if site_id == "job" and title in {"立即下载", "下载"}:
            detail = link.find_previous("a", href=re.compile(r"/Documentdownload/info\.aspx", re.I))
            title = label_for(detail, title) if detail else title
        if not title or title in {"更多", "详情", "下一页", "上一页"}:
            continue
        date = text_date(field_text(link.parent), url)
        yield Entry(url, title[:240], date, base)


def pagination(markup, base, column, host):
    seed = urlsplit(column["url"])
    for link in markup.select(".wp_paging a[href], .pagination a[href], .pager a[href], .page a[href], .digg a[href], .nav-links a[href], a[rel=next]"):
        url = portal_link(base, link, host)
        if not url:
            continue
        path = urlsplit(url).path
        if re.sub(r"/list\d*\.(?:psp|htm)$", "/list", seed.path) == re.sub(r"/list\d*\.(?:psp|htm)$", "/list", path):
            yield url
        elif re.sub(r"-\d+\.html$", "-PAGE.html", seed.path) == re.sub(r"-\d+\.html$", "-PAGE.html", path):
            yield url
        elif re.fullmatch(re.escape(seed.path.rstrip("/")) + r"/page/\d+/?", path):
            yield url
    if host == "yz.ustc.edu.cn":
        script = next((t.get_text() for t in markup.find_all("script") if "kkpager.generPageHtml" in t.get_text()), "")
        count = re.search(r"\btotal:\s*['\"]?(\d+)", script)
        if count:
            query = {key: values[0] for key, values in parse_qs(seed.query).items()}
            for page in range(2, min(LIST_CAP, int(count.group(1))) + 1):
                yield urlunsplit(seed._replace(query=urlencode({**query, "current": page})))


def normalize_list(url):
    return re.sub(r"/list1?\.(?:psp|htm)$", "/list", url)


def parse_detail(markup, url, entry, host):
    custom = {"iat.ustc.edu.cn": ".AT-Inside-page-body-right-body", "sz.ustc.edu.cn": "#divContent"}
    body = markup.select_one(custom[host]) if host in custom else None
    body = body or markup.select_one(CONTENTS)
    title = entry.title
    if not body:
        for selector in (".content_text", ".article-detail", ".art_detail", ".article_body", ".detail-info"):
            body = markup.select_one(selector)
            if body:
                break
    if body:
        for node in body.select(NAV + ", script, style, iframe, form, noscript"):
            node.decompose()
    else:
        # Unknown detail template: extract linked files, never index boilerplate as a document.
        for node in markup.select(NAV):
            node.decompose()
    attachments = []
    for link in (body or markup).select("a[href],[onclick]"):
        target = portal_link(url, link, host)
        if kind_of(target):
            name = label_for(link, title)
            if name in {"下载", "立即下载", "点击下载", "附件"} or not re.search(r"[\u3400-\u9fff]", name):
                name = f"{title} · {name}"
            attachments.append(Entry(target, name[:240], entry.date, url))
    return title, field_text(body), attachments


def _collect(site):
    stats, reasons = Counter(), Counter()
    rows, column_stats = [], []
    seed = site["reference_url"]
    fetcher = Fetcher(seed)
    queue, listed, seen_entries, doc_ids = deque(), set(), set(), set()
    column_entries = []

    def error(tag, listing=False):
        tag = str(tag)
        skipped = tag in {"robots_disallowed", "authentication_required", "outside_site", "unsupported_format",
                          "too_large", "no_text", "possible_personal_record", "javascript_shell",
                          "duplicate", "restricted_document", "campus_network_required"}
        stats["skipped" if skipped else "failed"] += 1
        reasons[tag] += 1
        if listing:
            stats["list_errors"] += 1

    try:
        try:
            fetcher.read_robots()
        except FetchError as exc:
            error(exc, listing=True)
            return rows, stats, reasons, column_stats
        for column in site["columns"]:
            report = {**column, "pages": 0, "entries": 0, "errors": [], "page_cap_reached": False}
            column_stats.append(report)
            pool = deque()
            column_entries.append(pool)
            stats["attempted_columns"] += 1
            if column.get("kind") == "article":
                pool.append(Entry(column["url"], column["label"], "", column["url"]))
                report["entries"] += 1
                continue
            pending = deque([column["url"]])
            tried = 0
            while pending and tried < LIST_CAP:
                url = pending.popleft()
                identity = normalize_list(url)
                if identity in listed:
                    continue
                listed.add(identity)
                tried += 1
                try:
                    url, raw = fetcher.get(url)
                    markup = strip_html(raw)
                    parse_page(url, markup)
                    if column.get("kind") == "probe":
                        raise FetchError("no_public_document_column")
                    next_urls = list(pagination(markup, url, column, fetcher.host))
                    entries = sorted(take_links(markup, url, fetcher.host, site["id"], column),
                                     key=lambda item: not bool(kind_of(item.url)))
                    if not entries:
                        raise FetchError("no_document_links")
                    pool.extend(entries[:30])
                    pending.extend(next_urls)
                    report["pages"] += 1
                    report["entries"] += len(entries)
                    stats["list_pages"] += 1
                except FetchError as exc:
                    report["errors"].append(str(exc))
                    error(exc, listing=True)
            report["page_cap_reached"] = any(normalize_list(url) not in listed for url in pending)
        while any(column_entries):
            queue.extend(pool.popleft() for pool in column_entries if pool)
        while queue and stats["discovered"] < DOC_CAP:
            entry = queue.popleft()
            if entry.url in seen_entries:
                continue
            seen_entries.add(entry.url)
            stats["discovered"] += 1
            fmt = kind_of(entry.url)
            try:
                if PERSONAL_LIST.search(entry.title) or PERSONAL_ADDENDUM.search(entry.title):
                    raise FetchError("possible_personal_record")
                if fmt and fmt not in SUPPORTED_ATTACHMENTS:
                    raise FetchError("unsupported_format")
                url, raw = fetcher.get(entry.url)
                if fmt:
                    if not valid_attachment(raw, fmt):
                        raise FetchError("unexpected_attachment")
                    try:
                        body = attachment_text(raw, fmt)
                    except Exception as exc:
                        raise FetchError(f"{fmt}_parse_{type(exc).__name__}") from exc
                    title = entry.title
                    identity = fmt + ":" + hashlib.sha256(raw).hexdigest()
                else:
                    markup = strip_html(raw)
                    parse_page(url, markup)
                    title, body, attachments = parse_detail(markup, url, entry, fetcher.host)
                    if not RESTRICTED.search(body[:6000]):
                        queue.extendleft(reversed(attachments))
                    identity = "html:" + re.sub(r"/pagem?\.(?:psp|htm)$", "/page.htm", url)
                    fmt = "html"
                if not body:
                    raise FetchError("no_text")
                if RESTRICTED.search(body[:6000]):
                    raise FetchError("restricted_document")
                row = build_doc(site, Entry(url, title, entry.date, entry.source_url), fmt, body, identity)
                if not row["body_terms"]:
                    raise FetchError("no_text")
                if row["id"] in doc_ids:
                    raise FetchError("duplicate")
                doc_ids.add(row["id"])
                rows.append(row)
                stats["indexed"] += 1
                stats[fmt] += 1
            except FetchError as exc:
                error(exc)
        if any(entry.url not in seen_entries for entry in queue):
            reasons["document_cap_reached"] += 1
    finally:
        fetcher.session.close()
    return rows, stats, reasons, column_stats


def collect(sites, out, only):
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    tokens("中国科学技术大学")
    out.mkdir(parents=True, exist_ok=True)
    active = [s for s in sites if s["columns"] and ((s["id"] in only) if only else not s.get("core"))]
    with ThreadPoolExecutor(max_workers=7) as executor:
        pending = {executor.submit(_collect, site): site for site in active}
        for future in as_completed(pending):
            site = pending[future]
            rows, stats, reasons, columns = future.result()
            write_json(out / f"{site['id']}.json", {
                "counts": {key: stats[key] for key in KEYS},
                "reasons": dict(reasons), "columns": columns,
            })
            with (out / f"{site['id']}.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
                for row in rows:
                    handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            print(site["id"], dict(stats), dict(reasons), flush=True)


def merge(sites, out, core, parts):
    core_report = json.loads((core / "coverage.json").read_text(encoding="utf-8"))["sites"]
    published = {}
    with (core / "corpus.jsonl").open(encoding="utf-8") as source:
        for row in map(json.loads, source):
            published[row["id"]] = row
    core_config = json.loads(Path("config/sites.json").read_text(encoding="utf-8"))
    core_urls = {site["id"]: site["url"] for site in core_config}
    all_stats = {}
    for site in sites:
        key = site["id"]
        old = core_report.get(key, {})
        counts = Counter({field: old.get(field, 0) for field in KEYS})
        reasons = Counter(old.get("reasons", {}))
        columns = []
        if old:
            counts["attempted_columns"] += 1
            columns.append({"label": "首轮下载栏目（本轮重抓）", "url": core_urls[key],
                            "pages": old["list_pages"], "entries": None, "errors": []})
        if site["columns"]:
            part = json.loads((parts / f"{key}.json").read_text(encoding="utf-8"))
            counts.update(part["counts"])
            reasons.update(part["reasons"])
            columns.extend(part["columns"])
            with (parts / f"{key}.jsonl").open(encoding="utf-8") as source:
                for row in map(json.loads, source):
                    if row["id"] in published:
                        counts["indexed"] -= 1
                        counts[row["type"]] -= 1
                        counts["skipped"] += 1
                        reasons["duplicate"] += 1
                    else:
                        published[row["id"]] = row
        all_stats[key] = {
            "name": site["name"], "reference": site["reference"], "reference_url": site["reference_url"],
            "wave": site.get("wave", 2),
            **{field: counts[field] for field in KEYS},
            "status": "indexed" if counts["indexed"] else "zero_yield",
            "columns": columns, "reasons": dict(sorted(reasons.items())),
        }
    out.mkdir(parents=True, exist_ok=True)
    with (out / "corpus.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for doc_id in sorted(published):
            handle.write(json.dumps(published[doc_id], ensure_ascii=False, sort_keys=True) + "\n")
    totals = {key: sum(row[key] for row in all_stats.values()) for key in ("indexed", "html", "pdf", "docx", "doc")}
    assert totals["indexed"] == len(published)
    report = {"totals": totals, "reference_sites": sum(site["reference"] for site in sites),
              "reference_sites_indexed": sum(row["reference"] and row["indexed"] > 0 for row in all_stats.values()),
              "sites": all_stats}
    write_json(out / "coverage.json", report)
    print(json.dumps({key: value for key, value in report.items() if key != "sites"}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default="config/reference_sites.json")
    parser.add_argument("--parts", default="data/expanded/parts")
    parser.add_argument("--core", default="data/expanded/core")
    parser.add_argument("--out", default="data/expanded")
    parser.add_argument("--only", nargs="*", default=[])
    parser.add_argument("action", choices=("collect", "merge"))
    args = parser.parse_args()
    sites = json.loads(Path(args.config).read_text(encoding="utf-8"))
    if args.action == "collect":
        unknown = set(args.only) - {site["id"] for site in sites if site["columns"]}
        if unknown:
            parser.error(f"No expanded columns for: {', '.join(sorted(unknown))}")
        collect(sites, Path(args.parts), args.only)
    else:
        merge(sites, Path(args.out), Path(args.core), Path(args.parts))


if __name__ == "__main__":
    main()
