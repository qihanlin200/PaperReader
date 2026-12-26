"""Public HTTPS GET only. Credentials are scoped to one tool and endpoint."""
from http.client import HTTPSConnection, HTTPException
from ipaddress import ip_address
import json
import socket
import ssl
from time import monotonic
from urllib.parse import quote, quote_plus, urlencode, urlsplit

from lumileaf.services.identity import KEYRING_SERVICE
from lumileaf.services.lazy import keyring
from lumileaf.services.retrieval import terms
from .openapi_tools import MAX_BYTES, ToolError, check_url, request_parts, parse_document
from .storage import content_id


def account(entry):
    return "openapi-" + content_id([entry.id, entry.address, entry.operation["auth"]])


def credential(entry, value=None):
    try:
        name = account(entry)
        if value is None:
            return keyring.get_password(KEYRING_SERVICE, name) or ""
        if value:
            if not value.isascii() or not value.isprintable() or len(value) > 4096:
                raise ToolError("密钥必须为可打印的 ASCII 字符")
            keyring.set_password(KEYRING_SERVICE, name, value)
        elif keyring.get_password(KEYRING_SERVICE, name):
            keyring.delete_password(KEYRING_SERVICE, name)
    except keyring.errors.KeyringError:
        raise ToolError("无法访问系统钥匙串") from None


def _public_ip(host):
    records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not records:
        raise ToolError("无法解析公网地址")
    for record in records:
        ip = ip_address(record[4][0])
        if (not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback
                or ip.is_link_local or ip.is_unspecified or ip.is_private
                or (ip.version == 6 and (ip.is_site_local or ip.ipv4_mapped or ip.sixtofour or ip.teredo))):
            raise ToolError("只允许访问公网 HTTPS 接口")
    return records[0][4][0]


class _PublicConnection(HTTPSConnection):
    def connect(self):
        # Pin the validated address while retaining the DNS name for TLS and Host.
        address = _public_ip(self.host)
        sock = socket.create_connection((address, 443), self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except Exception:
            sock.close()
            raise


def _get(url, query, headers, check):
    parsed = check_url(url, document=True)
    target = quote(parsed.path or "/", safe="/%:@-._~!$&'()*+,;=")
    if parsed.query:
        target += "?" + quote(parsed.query, safe="%&=+/:,;@?")
    elif query:
        target += "?" + urlencode(query)
    if len(target) > 8192:
        raise ToolError("请求参数过长")
    check()
    conn = _PublicConnection(parsed.hostname, timeout=12, context=ssl.create_default_context())
    try:
        conn.connect()
        check()
        conn.request("GET", target, headers={"User-Agent": "LumiLeaf/1.1", "Accept-Encoding": "identity",
                                             **headers})
        with conn.getresponse() as response:
            if 300 <= response.status < 400:
                raise ToolError("不跟随重定向，请使用最终 HTTPS 地址")
            if not 200 <= response.status < 300:
                raise ToolError(f"GET 返回 HTTP {response.status}，请检查接口、参数或认证")
            if response.getheader("Content-Encoding", "identity").lower() != "identity":
                raise ToolError("不支持压缩响应")
            data = bytearray()
            deadline = monotonic() + 20
            while True:
                check()
                chunk = response.read1(65536)
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > MAX_BYTES or monotonic() > deadline:
                    raise ToolError("响应超过 2 MiB 或读取超时")
            return response.status, bytes(data)
    except (OSError, HTTPException, UnicodeError, OverflowError):
        raise ToolError("HTTPS 请求失败，请检查域名、证书和网络") from None
    finally:
        conn.close()


def online_document(url):
    _, data = _get(url, {}, {}, lambda: None)
    return parse_document(data, base=url)


def invoke(entry, values, check=lambda: None):
    spec = entry.operation
    url, query = request_parts(spec, values)
    if entry.address != spec["server"] + spec["path"]:
        raise ToolError("工具地址与定义不一致")
    headers = {"Accept": spec["mime"]}
    auth = spec["auth"]
    secret = ""
    check()
    if auth:
        secret = credential(entry)
        if not secret:
            raise ToolError("请先在工具详情中保存密钥")
        if auth["type"] == "bearer":
            headers["Authorization"] = "Bearer " + secret
        elif auth["in"] == "header":
            headers[auth["name"]] = secret
        else:
            query[auth["name"]] = secret
    # Evidence URLs never contain credentials or query values.
    status, data = _get(url, query, headers, check)
    check()
    try:
        text = data.decode("utf-8-sig").strip()
        if "json" in spec["mime"].lower() and text:
            text = json.dumps(json.loads(text), ensure_ascii=False, indent=2)
        if "\x00" in text:
            raise ValueError
    except (ValueError, RecursionError):
        raise ToolError("响应不是预期的 UTF-8 文本或 JSON") from None
    if secret:
        for value in (secret, quote(secret, safe=""), quote_plus(secret), json.dumps(secret)[1:-1]):
            text = text.replace(value, "[已隐藏]")
    if not text:
        raise ToolError(f"HTTP {status} 未返回内容")
    return {"url": url, "status": status, "text": text}


def available(run, capabilities):
    policy = run.get("policy", {})
    if not run.get("web_search") or "openapi" not in policy.get("tools", []):
        return {}
    return {k: a for k, a in capabilities.get("get_tools", {}).items() if k in policy.get("get_tools", [])}


def describe(tools, question):
    """Only public metadata goes to the router. Keep addresses and secrets local."""
    query = set(terms(question))

    def relevance(entry):
        matches = query.intersection(terms(entry.name + " " + entry.description[:120]))
        return entry.name.casefold() in question.casefold(), len(matches)

    summaries = []
    size = 0
    for entry in sorted(tools.values(), key=relevance, reverse=True)[:6]:
        params = [dict(name=p["name"], type=p["type"], required=p["required"], meaning=p["description"][:50])
                  for p in entry.operation["params"]]
        data = json.dumps(dict(id=entry.id, name=entry.name, purpose=entry.description[:120], params=params),
                          ensure_ascii=False)
        if summaries and size + len(data) > 8000:
            continue
        summaries.append(data)
        size += len(data)
    return "[" + ",".join(summaries) + "]"


def retrieve(run, capabilities, limit, send):
    request = run["workflow"].get("openapi")
    if not request or run["workflow"].get("source") == "library":
        return None
    if not isinstance(request, dict) or not isinstance(request.get("id"), str):
        return []
    entry = available(run, capabilities).get(request["id"])
    if not entry:
        return []
    values = request.get("params", {})
    if not isinstance(values, dict) or any(
            type(v) not in (str, bool, int, float) or str(v).casefold() not in run["question"].casefold()
            for v in values.values()):
        send("trace", "GET 工具 · 仅允许使用本次提问中的参数")
        return []

    def dispatch():
        request_parts(entry.operation, values)
        limit.before_dispatch()
        limit.allowance.charge("searches")
        send("trace", f"调用工具 · GET · {entry.name} · {urlsplit(entry.address).hostname}")
        result = invoke(entry, values, limit.before_dispatch)
        send("trace", f"工具结果 · {entry.name} · 返回 {len(result['text'])} 字符")
        return [dict(id=entry.id + "-" + content_id(values), kind="web", level="接口返回",
                     title=entry.name, url=result["url"], text=result["text"], tool=entry.id)]

    try:
        # The same router selection may be used by several research branches.
        return limit.allowance.search(entry.id, ["openapi", values], dispatch)
    except ToolError as exc:
        send("trace", f"GET 工具 · {entry.name} · {exc}")
        return []
