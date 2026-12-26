"""Read public pages via Bright Data MCP. Discovery stays with the SERP API."""
import json
import re
from urllib.parse import parse_qsl, urldefrag

from .mcp_client import MCPError, session
from .policy import Exhausted
from .search import public_address

SERVICE = "mcp.brightdata"
MAX_PAGES = 3
LINK = re.compile(r'https?://[^\s<>"\x27`，。；、！？「」《》（）]+', re.I)
PRIVATE_PARAM = re.compile(r"token|secret|password|credential|signature|session|api[-_]?key|^(key|sig|auth|code)$", re.I)


def question_links(question):
    """Only URLs supplied in the current question may skip discovery."""
    links = []
    for match in LINK.finditer(question):
        url = match[0].rstrip(".,;:!?]}")
        if url.endswith(")") and url.count(")") > url.count("("):
            url = url[:-1]
        url = url.partition("#")[0]
        if url not in links:
            links.append(url)
        if len(links) == MAX_PAGES:
            break
    return links


def _page_data(raw):
    # Hosted MCP may surround its JSON object with a notice and per-call markers.
    try:
        if raw.startswith("SECURITY NOTICE:"):
            _, marker, payload = raw.split("\n", 2)
            if not marker.startswith("====="):
                raise ValueError
            page, _ = json.JSONDecoder().raw_decode(payload.lstrip())
        else:
            page = json.loads(raw)
    except (ValueError, RecursionError):
        raise MCPError("网页正文格式无效") from None
    if not isinstance(page, dict) or not isinstance(page.get("content"), str) or not page["content"].strip():
        raise MCPError("未取得网页正文")
    return page


def fetch(url, options, check=lambda: None, charge=lambda: None):
    check()
    try:
        parsed = public_address(url)
        if any(PRIVATE_PARAM.search(k) for k, _ in parse_qsl(parsed.query)):
            raise ValueError
    except (ValueError, OSError):
        raise MCPError("请提供不含凭据、可公开访问的网页链接") from None

    charge()
    args = dict(url=url, format="markdown")
    parts = []
    title = ""
    with session(SERVICE, options, check) as (_, invoke):
        # The server splits long pages into 40k-character snapshots.
        for index in range(3):
            check()
            try:
                if index:
                    charge()
                page = _page_data(invoke("web_fetch", args).strip())
            except (Exhausted, MCPError):
                if parts:
                    break  # A failed continuation does not invalidate the first snapshot.
                raise
            if not index and isinstance(page.get("title"), str):
                title = page["title"].strip()[:180]
            parts.append(page["content"])
            cursor = page.get("next")
            if not isinstance(cursor, dict):
                break
            snapshot, start = cursor.get("snapshot_id"), cursor.get("start")
            if not isinstance(snapshot, str) or not snapshot or type(start) is not int or start <= args.get("start", 0):
                break
            args = dict(url=url, format="markdown", snapshot_id=snapshot, start=start)
    return title, "".join(parts).strip()


def read_pages(items, query, options, limit, send):
    """Keep SERP evidence on failure. Share each page across parallel research branches."""
    def charge():
        limit.before_dispatch()
        limit.allowance.charge("searches")
        send("trace", "调用工具 · MCP · Bright Data · web_fetch")

    results = []
    seen = set()
    for item in items:
        limit.before_dispatch()
        try:
            url = urldefrag(item["url"]).url
            if url in seen:
                continue
            seen.add(url)
            if len(seen) <= MAX_PAGES:
                title, markdown = limit.allowance.search(
                    url, [SERVICE, "web_fetch"], lambda: fetch(url, options, limit.before_dispatch, charge))
                limit.before_dispatch()
                item = dict(item, id=url, kind="web", url=url, original_url=url, level="原文",
                            title=title or item.get("title") or url, text=markdown,
                            mcp=SERVICE, tool="web_fetch")
        except (MCPError, Exhausted) as exc:
            send("trace", f"网页阅读 · Bright Data · {exc}")
        except ValueError:
            send("trace", "网页阅读 · 无效链接")
        if item.get("level"):
            results.append(item)
        if len(results) >= 5:
            break
    count = sum(row.get("level") == "原文" for row in results)
    send("trace", f"网页阅读 · Bright Data · {count} 条原文，{len(results) - count} 条搜索摘要")
    return results
