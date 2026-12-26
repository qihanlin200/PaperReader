"""Configure local stdio clients without copying any bearer secret to the clipboard."""
import json
from pathlib import Path
import shutil
import subprocess

from .codex_bridge import command
from .external_access import ENV_FILE


def connection(store, identifier):
    line = command()
    return dict(command=line[0], args=line[1:] + ["mcp"], env={ENV_FILE: str(store.key_path(identifier))})


def register_codex(store):
    executable = shutil.which("codex")
    if not executable:
        executable = next((p for p in ("/opt/homebrew/bin/codex", "/usr/local/bin/codex")
                           if Path(p).is_file()), None)
    if not executable:
        raise ValueError("未找到 Codex CLI。可使用「添加应用」复制 MCP 配置。")

    def invoke(*args):
        return subprocess.run([executable, "mcp", *args], check=True, text=True, timeout=12,
                              cwd=Path.home(), capture_output=True, stdin=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout

    existing = next((s for s in json.loads(invoke("list", "--json")) if s["name"] == "lumileaf"), None)
    if existing:
        transport = existing.get("transport", {})
        for client in store.clients():
            config = connection(store, client["id"])
            if (not client["revoked"] and client["name"] == "Codex"
                    and all(transport.get(k) == v for k, v in config.items())):
                return client["id"]
        raise ValueError("Codex 已有同名配置。请检查后用 codex mcp remove lumileaf 移除旧配置，再重新接入。")
    identifier = store.pair("Codex")
    config = connection(store, identifier)
    try:
        invoke("add", "lumileaf", "--env", f"{ENV_FILE}={config['env'][ENV_FILE]}",
               "--", config["command"], *config["args"])
    except Exception:
        store.revoke(identifier)
        raise
    return identifier


def probe():
    """Check the actual executable and handshake without calling a data tool."""
    messages = [
        {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                                                      "clientInfo": {"name": "LumiLeaf", "version": "1"}}},
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/list"},
    ]
    raw = "".join(json.dumps(dict(message, jsonrpc="2.0")) + "\n" for message in messages)
    result = subprocess.run(command() + ["mcp"], input=raw, capture_output=True, text=True, timeout=10,
                            check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    hello, listing = [json.loads(line) for line in result.stdout.splitlines()]
    if hello["result"]["serverInfo"]["name"] != "lumileaf":
        raise ValueError("服务身份不匹配。")
    return len(listing["result"]["tools"])
