"""Bounded MCP client for PaperReader's built-in, read-only services."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from threading import Timer
from time import monotonic

from paperreader.services.lazy import httpx
from .capabilities import CATALOG
from .policy import MCP

VERSION = "2025-06-18"
MAX_BYTES = 2 * 1024 * 1024


class MCPError(ValueError):
    pass


def _result(message, number):
    if (not isinstance(message, dict) or message.get("id") != number
            or not isinstance(message.get("result"), dict)):
        raise MCPError("MCP 请求被拒绝或返回格式无效")
    return message["result"]


def _read_http(response, number, check):
    if response.status_code in (401, 403):
        raise MCPError("授权失效或无权访问，请重新授权")
    if response.status_code == 429:
        raise MCPError("已达到服务限额，请稍后再试")
    if response.status_code >= 300:
        raise MCPError(f"服务返回 HTTP {response.status_code}")
    if number is None:
        return
    size = 0
    deadline = monotonic() + 25
    sse = "text/event-stream" in response.headers.get("content-type", "")
    buffer = bytearray()
    data = []
    for chunk in response.iter_bytes():
        check()
        size += len(chunk)
        if size > MAX_BYTES or monotonic() > deadline:
            raise MCPError("MCP 响应超出大小或时间限制")
        buffer.extend(chunk)
        if not sse:
            continue
        while b"\n" in buffer:
            line, _, rest = buffer.partition(b"\n")
            buffer = bytearray(rest)
            line = line.rstrip(b"\r")
            if line.startswith(b"data:"):
                data.append(line[5:].lstrip())
            elif not line and data:
                msg = json.loads(b"\n".join(data))
                data.clear()
                if isinstance(msg, dict) and msg.get("id") == number:
                    return _result(msg, number)
    if sse:
        raise MCPError("服务未返回完整事件")
    return _result(json.loads(buffer), number)


def valid_repo(repo):
    return bool(re.fullmatch(r"[\w-]+/[\w.-]+", repo, re.ASCII) and repo.split("/")[1] not in (".", ".."))


def _check_github_scope(name, arguments, repo):
    """Unscoped calls can only search for public repositories, never inspect their contents."""
    if name == "search_repositories":
        query = arguments.get("query", "")
        if repo and query == f"is:public repo:{repo}":
            return
        if not repo and re.fullmatch(r'is:public in:name,description,readme "[\w. +#-]+"', query):
            return
    elif repo and name == "search_code":
        if re.fullmatch(r'repo:' + re.escape(repo) + r' "[\w. +#-]+"', arguments.get("query", "")):
            return
    elif repo and (arguments.get("owner"), arguments.get("repo")) == tuple(repo.split("/")):
        return
    raise MCPError("GitHub 查询超出了本次提问的公开仓库范围")


def _github_token():
    command = shutil.which("gh") or str(Path.home() / ".local/bin/gh")
    try:
        token = subprocess.check_output([command, "auth", "token", "--hostname", "github.com"],
                                        stderr=subprocess.DEVNULL, timeout=6, text=True).strip()
    except (OSError, subprocess.SubprocessError):
        token = ""
    if not token:
        raise MCPError("请先安装 GitHub CLI 并运行 gh auth login")
    return token


@contextmanager
def _remote(service, repo, check):
    headers = {"Accept": "application/json, text/event-stream"}
    with httpx.Client(timeout=18, follow_redirects=False) as client:
        if service == "mcp.git":
            check()
            if repo:
                if not valid_repo(repo):
                    raise MCPError("请指定有效的 GitHub 公开仓库")
                # No credentials on this check. Private repositories are never eligible.
                r = client.get("https://api.github.com/repos/" + repo)
                if r.status_code != 200 or r.json().get("private") is not False:
                    raise MCPError("无法确认公开仓库，请检查名称和 GitHub 限额")
            headers["Authorization"] = "Bearer " + _github_token()
        elif service == "mcp.brightdata":
            from .search import search_key
            check()
            token = search_key("Bright Data")
            if not token:
                raise MCPError("请先在「设置 → 搜索 API」保存 Bright Data API Key")
            headers["Authorization"] = "Bearer " + token
        elif service == "mcp.oa":
            from .openalex_auth import access_token
            check()
            headers["Authorization"] = "Bearer " + access_token()

        def send(msg):
            check()
            with client.stream("POST", CATALOG[service].address, headers=headers, json=msg) as r:
                result = _read_http(r, msg.get("id"), check)
                if msg.get("id") == 1 and r.headers.get("mcp-session-id"):
                    headers["Mcp-Session-Id"] = r.headers["mcp-session-id"]
                return result
        yield send, headers


def arxiv_command():
    name = "arxiv-mcp-server" + (".exe" if os.name == "nt" else "")
    local = Path(sys.prefix) / "arxiv-mcp" / ("Scripts" if os.name == "nt" else "bin") / name
    exe = str(local) if local.is_file() else shutil.which(name)
    if not exe:
        raise MCPError("未安装 arXiv MCP。请用 Python 3.12 安装 arxiv-mcp-server==0.8.2 并加入 PATH")
    return exe


@contextmanager
def _local(check):
    check()
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "LANG", "SSL_CERT_FILE",
                                      "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY") if k in os.environ}
    with tempfile.TemporaryDirectory() as folder:
        env.update(HOME=folder, USERPROFILE=folder, PYTHONNOUSERSITE="1", PYTHONUTF8="1")
        with subprocess.Popen([arxiv_command(), "--storage-path", folder], cwd=folder, env=env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
            def send(msg):
                check()
                proc.stdin.write(json.dumps(msg).encode() + b"\n")
                proc.stdin.flush()
                if "id" not in msg:
                    return
                for _ in range(32):
                    line = proc.stdout.readline(MAX_BYTES + 1)
                    if not line or len(line) > MAX_BYTES:
                        raise MCPError("arXiv MCP 未响应或结果过大")
                    reply = json.loads(line)
                    if isinstance(reply, dict) and reply.get("id") == msg["id"]:
                        return _result(reply, msg["id"])
                raise MCPError("arXiv MCP 未返回查询结果")

            timer = Timer(40, proc.kill)
            timer.start()
            try:
                yield send, {}
            finally:
                timer.cancel()
                if proc.poll() is None:
                    proc.kill()


@contextmanager
def session(service, options, check=lambda: None):
    if service not in MCP:
        raise MCPError("未注册的 MCP 服务")
    allowed = {step.partition("~")[2] for step in CATALOG[service].steps.split("|")}
    allowed.intersection_update(options["tools"])
    if service == "mcp.git" and not options.get("repo"):
        allowed.intersection_update({"search_repositories"})
    if not allowed:
        raise MCPError("没有已授权的工具")
    try:
        transport = _local(check) if service == "mcp.arx" else _remote(service, options.get("repo", ""), check)
        with transport as (send, headers):
            def rpc(method, params, number):
                msg = dict(jsonrpc="2.0", method=method, params=params)
                if number is not None:
                    msg["id"] = number
                return send(msg)

            info = rpc("initialize", dict(protocolVersion=VERSION, capabilities={},
                       clientInfo=dict(name="PaperReader", version="1.0")), 1)
            if info.get("protocolVersion") not in (VERSION, "2025-03-26", "2025-11-25"):
                raise MCPError("不支持的 MCP 协议版本")
            headers["MCP-Protocol-Version"] = info["protocolVersion"]
            rpc("notifications/initialized", {}, None)
            tools = {t["name"]: t.get("inputSchema", {}) for t in rpc("tools/list", {}, 2)["tools"]
                     if t["name"] in allowed}
            if not tools:
                raise MCPError("服务未提供已授权的只读工具")
            number = 2

            def invoke(name, arguments):
                nonlocal number
                if name not in tools:
                    raise MCPError("工具未授权或不可用")
                if service == "mcp.git":
                    _check_github_scope(name, arguments, options.get("repo", ""))
                number += 1
                result = rpc("tools/call", dict(name=name, arguments=arguments), number)
                if result.get("isError"):
                    raise MCPError(f"{name} 调用失败，请检查查询内容、授权或剩余额度")
                blocks = [block.get("text") or (block.get("resource") or {}).get("text")
                          for block in result.get("content", []) if isinstance(block, dict)]
                text = "\n".join(v for v in blocks if isinstance(v, str)).strip()
                if not text:
                    raise MCPError("服务没有返回文本")
                return text
            yield tools, invoke
    except MCPError:
        raise
    except (OSError, httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError) as exc:
        raise MCPError(f"MCP 通信失败（{type(exc).__name__}）") from None
