"""Bounded crawler for the five configured public download columns."""

import hashlib
import io
import json
import logging
import re
import subprocess
import time
import zipfile
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup
from docx import Document
from pypdf import PdfReader

from .text import clean, tokens

AGENT = "USTCCourseSearch"
LIMIT = 20 * 1024 * 1024
PAGE_PATH = re.compile(r"^/20\d{2}/\d{4}/c\d+a\d+/page(?:m)?\.(?:htm|psp)$")
ATTACHMENT = re.compile(r"\.(pdf|docx?|xlsx?|pptx?|zip|rar|7z|wps)$", re.I)
SUPPORTED_ATTACHMENTS = frozenset({"pdf", "docx", "doc"})
OLE_MAGIC = bytes.fromhex("d0 cf 11 e0 a1 b1 1a e1")
DATE = re.compile(r"(20\d{2})[-./年](\d{1,2})[-./月](\d{1,2})")
# Omit entries likely to contain individual records rather than blank forms.
PERSONAL_LIST = re.compile(r"获奖名单|学[生籍]信息汇总|档案去向汇总|[评初]审结果公示|名单公示")


def canonical(base, href):
    try:
        url = urlsplit(urljoin(base, href))
        if url.scheme not in ("http", "https") or not url.hostname or url.username or url.port not in (None, 80, 443):
            return ""
        return urlunsplit(("https", url.hostname.lower(), url.path or "/", url.query, ""))
    except (ValueError, TypeError):
        return ""


def kind_of(url):
    match = ATTACHMENT.search(urlsplit(url).path)
    return match.group(1).lower() if match else ""


def text_date(text, url=""):
    match = DATE.search(text or "")
    if match:
        year, month, day = match.groups()
        return f"{year}-{int(month):02}-{int(day):02}"
    match = re.match(r"^/(20\d{2})/(\d{2})(\d{2})/", urlsplit(url).path)
    return "-".join(match.groups()) if match else ""


def strip_html(data):
    return BeautifulSoup(data, "html.parser")


def listing_links(markup, base, site):
    """Only return links within the official list component and its pagination."""
    if site["kind"] == "gradschool":
        entry_selector = ".detail-list li a[href]"
    else:
        entry_selector = ".col_news_list .news_title a[href], .news_list .news_title a[href], .card-body a.card-title[href], .card-body .card-title a[href]"
    for anchor in markup.select(entry_selector):
        url = canonical(base, anchor["href"])
        path = urlsplit(url).path
        if not url or not (kind_of(url) or PAGE_PATH.fullmatch(path) or re.fullmatch(r"/article/\d+", path)):
            continue
        parent = anchor.find_parent(["li", "div"])
        if parent and "news_title" in parent.get("class", []):
            parent = parent.parent
        title = clean(anchor.get("title") or anchor.get_text(" ", strip=True))
        if title:
            yield url, title, text_date(parent.get_text(" ", strip=True) if parent else "", url)


def pager_links(markup, base, site):
    if site["kind"] == "gradschool":
        script = next((tag.get_text() for tag in markup.find_all("script") if "kkpager.generPageHtml" in tag.get_text()), "")
        total = re.search(r"\btotal:\s*['\"]?(\d+)", script)
        if total:
            for page in range(2, min(51, int(total.group(1)) + 1)):
                yield canonical(site["url"], f"?current={page}")
    for anchor in markup.select(".wp_paging a[href], .pagination a[href]"):
        url = canonical(base, anchor["href"])
        if url and re.fullmatch(site["list_path"], urlsplit(url).path):
            yield url


def article(markup, title):
    headline = markup.select_one("h1, .arti_title, .article-title, .article_title")
    if headline and clean(headline.get_text(" ")):
        title = clean(headline.get_text(" "))
    content = markup.select_one(
        ".wp_articlecontent, .arti_content, .article-content, .read, article, .v_news_content, .content-detail"
    )
    if content is None:
        return title, "", []
    attachments = [
        (link["href"], clean(link.get("title") or link.get_text(" ", strip=True)))
        for link in content.select("a[href]")
    ]
    for unwanted in content.select("script, style, iframe, form, noscript"):
        unwanted.decompose()
    return title, clean(content.get_text(" ", strip=True)), attachments


def valid_attachment(data, fmt):
    if fmt == "pdf":
        return b"%PDF-" in data[:1024]
    if fmt == "docx":
        return data.startswith(b"PK")
    if fmt == "doc":
        return data.startswith(OLE_MAGIC)
    return False


def legacy_doc_text(data):
    if not data.startswith(OLE_MAGIC):
        raise ValueError("Expected a binary Word compound document")
    result = subprocess.run(
        ["antiword", "-m", "UTF-8.txt", "-"], input=data,
        capture_output=True, check=True, timeout=15,
    )
    return clean(result.stdout.decode("utf-8", errors="replace"))


def attachment_text(data, fmt):
    if fmt == "doc":
        return legacy_doc_text(data)
    stream = io.BytesIO(data)
    if fmt == "pdf":
        pdf = PdfReader(stream)
        if pdf.is_encrypted:
            return ""
        return clean(" ".join(page.extract_text() or "" for page in pdf.pages[:150]))
    with zipfile.ZipFile(stream) as archive:
        if sum(info.file_size for info in archive.infolist()) > 80 * 1024 * 1024:
            raise ValueError("oversized_docx_archive")
    stream.seek(0)
    doc = Document(stream)
    parts = [paragraph.text for paragraph in doc.paragraphs]
    parts.extend(cell.text for table in doc.tables for row in table.rows for cell in row.cells)
    return clean(" ".join(parts))


class FetchError(Exception):
    pass


class Fetcher:
    def __init__(self, seed):
        self.host = urlsplit(seed).hostname
        self.session = requests.Session()
        self.session.headers["User-Agent"] = AGENT + "/1.0 (local university course project)"
        system_ca = Path("/etc/ssl/certs/ca-certificates.crt")
        if system_ca.is_file():
            self.session.verify = str(system_ca)
        self.last = 0.0
        self.robots = RobotFileParser()
        self.robots_available = False

    def allowed_url(self, url):
        parts = urlsplit(url)
        return parts.scheme == "https" and parts.netloc == self.host

    def read_robots(self):
        robots_url = f"https://{self.host}/robots.txt"
        try:
            _, data = self.get(robots_url, robots=True)
            self.robots.parse(data.decode("utf-8", errors="replace").splitlines())
            self.robots_available = True
        except FetchError as error:
            if str(error) in {"http_404", "http_410"}:
                self.robots.parse([])
                self.robots_available = True
            else:
                raise

    def get(self, url, *, robots=False):
        for _ in range(5):
            if not self.allowed_url(url):
                raise FetchError("outside_site")
            if not robots and (not self.robots_available or not self.robots.can_fetch(AGENT, url)):
                raise FetchError("robots_disallowed")
            interval = max(1, self.robots.crawl_delay(AGENT) or 0)
            rate = self.robots.request_rate(AGENT)
            if rate and rate.requests:
                interval = max(interval, rate.seconds / rate.requests)
            redirected = False
            for attempt in range(2):
                time.sleep(max(0.0, interval - (time.monotonic() - self.last)))
                self.last = time.monotonic()
                try:
                    with self.session.get(url, stream=True, allow_redirects=False, timeout=(6, 12)) as response:
                        status = response.status_code
                        if status in {301, 302, 303, 307, 308}:
                            url = canonical(url, response.headers.get("Location", ""))
                            redirected = True
                            break
                        if status in {500, 502, 503, 504} and attempt == 0:
                            continue
                        if status != 200:
                            raise FetchError(f"http_{status}")
                        length = response.headers.get("Content-Length", "")
                        if length.isdigit() and int(length) > LIMIT:
                            raise FetchError("too_large")
                        body = bytearray()
                        for chunk in response.iter_content(64 * 1024):
                            body.extend(chunk)
                            if len(body) > LIMIT:
                                raise FetchError("too_large")
                        return url, bytes(body)
                except requests.RequestException as error:
                    if attempt:
                        raise FetchError(type(error).__name__) from error
            if not redirected:
                raise FetchError("request_failed")
        raise FetchError("redirect_limit")


@dataclass(frozen=True)
class Entry:
    url: str
    title: str
    date: str
    source_url: str


def build_doc(site, entry, fmt, body, identity):
    title = entry.title
    return {
        "id": hashlib.sha256(identity.encode()).hexdigest(),
        "site": site["id"], "publisher": site["name"], "type": fmt,
        "title": title, "body": body[:180_000], "date": entry.date,
        "url": entry.url, "source_url": entry.source_url,
        "title_terms": tokens(title), "body_terms": tokens(body[:180_000]),
    }


def crawl_site(site, fetcher_factory=Fetcher):
    fetcher = fetcher_factory(site["url"])
    stats, reasons = Counter(), Counter()
    docs, seen = [], set()
    pending, list_seen, details_pending = deque([site["url"]]), set(), deque()

    def record_error(error, *, listing=False):
        reason = str(error)
        bucket = "skipped" if reason in {
            "robots_disallowed", "outside_site", "too_large", "unsupported_format", "no_text",
            "possible_personal_record",
        } else "failed"
        stats[bucket] += 1
        if listing:
            stats["list_errors"] += 1
        reasons[reason] += 1

    try:
        fetcher.read_robots()
    except FetchError as error:
        record_error(error, listing=True)
        return docs, stats, reasons
    if hasattr(fetcher, "session"):
        try:
            return _crawl_pages(site, fetcher, pending, list_seen, details_pending, docs, seen, stats, reasons, record_error)
        finally:
            fetcher.session.close()
    return _crawl_pages(site, fetcher, pending, list_seen, details_pending, docs, seen, stats, reasons, record_error)


def _crawl_pages(site, fetcher, pending, list_seen, details_pending, docs, seen, stats, reasons, record_error):
    while pending and len(list_seen) < 50:
        list_url = pending.popleft()
        # WebPlus links to page 1 with either its .psp or .htm alias.
        identity = re.sub(r"/list1?\.(?:psp|htm)$", "/list", list_url)
        if identity in list_seen:
            continue
        list_seen.add(identity)
        try:
            final, data = fetcher.get(list_url)
            markup = strip_html(data)
        except FetchError as error:
            record_error(error, listing=True)
            continue
        entries = list(listing_links(markup, final, site))
        if not entries:
            record_error(FetchError("empty_listing"), listing=True)
            continue
        stats["list_pages"] += 1
        details_pending.extend(Entry(url, name, date, final) for url, name, date in entries)
        pending.extend(url for url in pager_links(markup, final, site) if url not in list_seen)
    if pending:
        record_error(FetchError("list_limit"), listing=True)

    while details_pending:
        entry = details_pending.popleft()
        if entry.url in seen:
            continue
        seen.add(entry.url)
        stats["discovered"] += 1
        fmt = kind_of(entry.url)
        try:
            if PERSONAL_LIST.search(entry.title):
                raise FetchError("possible_personal_record")
            if fmt and fmt not in SUPPORTED_ATTACHMENTS:
                raise FetchError("unsupported_format")
            final, data = fetcher.get(entry.url)
            if fmt:
                if not valid_attachment(data, fmt):
                    raise FetchError("unexpected_attachment")
                try:
                    body = attachment_text(data, fmt)
                except Exception as error:
                    raise FetchError(f"{fmt}_parse_{type(error).__name__}") from error
                identity = fmt + ":" + hashlib.sha256(data).hexdigest()
                title = entry.title
            else:
                title, body, links = article(strip_html(data), entry.title)
                if PERSONAL_LIST.search(title):
                    raise FetchError("possible_personal_record")
                for href, link_title in links:
                    url = canonical(final, href)
                    if url and kind_of(url):
                        name = link_title or title
                        if not re.search(r"[\u3400-\u9fff]", name) and kind_of(url):
                            name = title + " 附件 " + name
                        details_pending.append(Entry(url, name, entry.date, final))
                identity, fmt = "html:" + re.sub(r"/page(?:m)?\.psp$", "/page.htm", final), "html"
            if not body:
                raise FetchError("no_text")
            doc = build_doc(site, Entry(final, title, entry.date, entry.source_url), fmt, body, identity)
            if not doc["body_terms"]:
                raise FetchError("no_text")
            docs.append(doc)
        except FetchError as error:
            record_error(error)
    return docs, stats, reasons


def run_crawl(config, out_dir):
    logging.getLogger('pypdf').setLevel(logging.ERROR)
    sites = json.loads(Path(config).read_text(encoding="utf-8"))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    # Initialize once before the worker threads share the read-only vocabulary.
    tokens("中国科学技术大学")
    published, all_stats = {}, {}
    with ThreadPoolExecutor(max_workers=len(sites)) as workers:
        for site, result in zip(sites, workers.map(crawl_site, sites)):
            docs, counts, reasons = result
            for doc in docs:
                if doc["id"] in published:
                    counts["skipped"] += 1
                    reasons["duplicate"] += 1
                else:
                    published[doc["id"]] = doc
                    counts["indexed"] += 1
                    counts[doc["type"]] += 1
            all_stats[site["id"]] = {
                "name": site["name"], **{key: counts[key] for key in (
                    "list_pages", "list_errors", "discovered", "indexed", "html", "pdf", "docx", "doc", "skipped", "failed",
                )}, "reasons": dict(sorted(reasons.items())),
            }
            print(json.dumps({site["id"]: all_stats[site["id"]]}, ensure_ascii=False), flush=True)
    with (out_dir / "corpus.jsonl").open("w", encoding="utf-8", newline="\n") as output:
        for doc_id in sorted(published):
            output.write(json.dumps(published[doc_id], ensure_ascii=False, sort_keys=True) + "\n")
    totals = {key: sum(site[key] for site in all_stats.values()) for key in ("indexed", "html", "pdf", "docx", "doc")}
    report = {"totals": totals, "sites": all_stats}
    (out_dir / "coverage.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report
