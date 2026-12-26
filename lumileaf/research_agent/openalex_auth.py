"""Interactive OpenAlex OAuth for the desktop client. Tokens stay in the OS keyring."""
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import secrets
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit
import webbrowser

import keyring
from lumileaf.services.identity import KEYRING_SERVICE
from lumileaf.services.lazy import httpx
from .mcp_client import MCPError

HOST = "https://mcp.openalex.org"
ACCOUNT = "mcp-openalex"
_LOCK = threading.Lock()


def _post(path, **kwargs):
    try:
        response = httpx.post(HOST + path, timeout=12, **kwargs)
        response.raise_for_status()
        result = response.json()
        if isinstance(result, dict):
            return result
    except (httpx.HTTPError, ValueError):
        pass
    raise MCPError("OpenAlex 授权失败，请重新登录")


def _exchange(client, **grant):
    data = _post("/oauth/token", data=dict(client_id=client, resource=HOST + "/mcp", **grant))
    if not data.get("access_token"):
        raise MCPError("OpenAlex 没有返回访问令牌")
    data.update(client=client, expires=time.time() + int(data.get("expires_in", 3600)))
    data.setdefault("refresh_token", grant.get("refresh_token"))
    keyring.set_password(KEYRING_SERVICE, ACCOUNT, json.dumps(data))
    return data["access_token"]


def access_token():
    try:
        return _load_token()
    except keyring.errors.KeyringError:
        raise MCPError("无法读取或更新 OpenAlex 登录凭据") from None


def _load_token():
    with _LOCK:
        data = json.loads(keyring.get_password(KEYRING_SERVICE, ACCOUNT) or "{}")
        if data.get("expires", 0) > time.time() + 60:
            return data["access_token"]
        if data.get("refresh_token"):
            return _exchange(data["client"], grant_type="refresh_token", refresh_token=data["refresh_token"])
        raise MCPError("请在能力库登录 OpenAlex")


def disconnect():
    with _LOCK:
        if keyring.get_password(KEYRING_SERVICE, ACCOUNT):
            keyring.delete_password(KEYRING_SERVICE, ACCOUNT)


class LoginAttempt:
    """One browser flow. Reopening it keeps the verifier and listener in this worker."""

    def __init__(self):
        self.reopen = threading.Event()
        self.cancel = threading.Event()


def login(attempt=None, progress=lambda stage: None):
    attempt = attempt or LoginAttempt()
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    result = {}

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            url = urlsplit(self.path)
            params = parse_qs(url.query)
            if (url.path != "/callback" or params.get("state") != [state]
                    or params.get("iss", [HOST]) != [HOST]):
                self.send_error(400)
                return
            result["code"] = "" if "error" in params else params.get("code", [""])[0]
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            message = ("已收到授权，请返回 LumiLeaf 查看连接结果。" if result["code"] else
                       "未获得授权，请返回 LumiLeaf 重新尝试。")
            self.wfile.write(message.encode("utf-8"))

        def setup(self):
            super().setup()
            self.connection.settimeout(3)

    with HTTPServer(("127.0.0.1", 0), Callback) as server:
        server.timeout = 0.3
        redirect = f"http://127.0.0.1:{server.server_port}/callback"
        client = _post("/oauth/register", json=dict(
            client_name="LumiLeaf", redirect_uris=[redirect],
            grant_types=["authorization_code", "refresh_token"], response_types=["code"],
            token_endpoint_auth_method="none"))["client_id"]
        url = HOST + "/authorize?" + urlencode(dict(
            client_id=client, redirect_uri=redirect, response_type="code", scope="openalex:query",
            state=state, code_challenge=challenge, code_challenge_method="S256", resource=HOST + "/mcp"))
        deadline = time.monotonic() + 300
        attempt.reopen.set()
        while not result and time.monotonic() < deadline:
            if attempt.cancel.is_set():
                raise MCPError("已取消 OpenAlex 授权")
            if attempt.reopen.is_set():
                attempt.reopen.clear()
                if not webbrowser.open(url):
                    raise MCPError("无法打开默认浏览器")
                progress("waiting")
            server.handle_request()
    if attempt.cancel.is_set():
        raise MCPError("已取消 OpenAlex 授权")
    if not result:
        raise MCPError("授权已超时，请重新发起登录，并在 OpenAlex 授权页点击 Allow（允许）。")
    if not result.get("code"):
        raise MCPError("OpenAlex 未授予访问权限，请重新登录并确认授权。")
    progress("received")
    with _LOCK:
        _exchange(client, grant_type="authorization_code", code=result["code"],
                  redirect_uri=redirect, code_verifier=verifier)
