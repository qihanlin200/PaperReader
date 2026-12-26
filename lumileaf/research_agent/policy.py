"""User limits for the existing read-only research tools. Never grants access."""
import json
from copy import deepcopy
from pathlib import Path
from threading import Lock
from concurrent.futures import Future

from .storage import content_id


PAPER_MCP = {"mcp.arx", "mcp.oa"}
WEB_MCP = {"mcp.ctx", "mcp.git", "mcp.hf", "mcp.brightdata"}
MCP = PAPER_MCP | WEB_MCP
TOOLS = {"library", "crossref", "web", "openapi"} | MCP
REPORT_TOOLS = ("local.mer", "local.visual_explainer", "local.quarto")
LOCAL_TOOLS = {"local.pdf", "local.table", "local.stat", "local.chart", "local.check",
               "local.html", "local.match", "local.bib", *REPORT_TOOLS}
DEFAULTS = {"parallelism": 3, "max_searches": 8, "max_supplements": 2,
            "max_revisions": 1, "max_model_calls": 36}
MINIMUM = {"parallelism": 1, "max_model_calls": 0}


def read_policy(root, project):
    path = Path(root) / "research-policy.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or set(data) - {"global", "projects"}
            or not isinstance(data.get("projects", {}), dict)):
        raise ValueError("研究权限文件必须包含全局或课题设置")
    return resolve(data.get("global", {}), data.get("projects", {}).get(project, {}))


def resolve(*layers):
    """Omission means inheritance. Empty allowlists are binding."""
    policy = dict(DEFAULTS, tools=sorted(TOOLS))
    for layer in layers:
        if not isinstance(layer, dict):
            raise ValueError("研究设置格式错误")
        for key, value in layer.items():
            if key in DEFAULTS:
                if type(value) is not int or value < MINIMUM.get(key, 0):
                    raise ValueError(f"无效的研究上限 {key}")
                policy[key] = min(value, policy[key])
            elif key in ("tools", "skills", "sources", "local_tools", "get_tools"):
                if not isinstance(value, list) or any(not isinstance(v, str) or not v for v in value):
                    raise ValueError(f"无效的权限清单 {key}")
                if key == "tools" and set(value) - TOOLS:
                    raise ValueError("未注册的研究工具")
                if key == "local_tools" and set(value) - LOCAL_TOOLS:
                    raise ValueError("未注册的本地工具")
                policy[key] = sorted(set(value).intersection(policy.get(key, value)))
            else:
                raise ValueError(f"未知研究设置 {key}")
    return policy


def policy_guard(root, project, policy):
    """An in-flight request may not gain rights. A narrower file stops further dispatch."""
    def valid():
        try:
            return resolve(policy, read_policy(root, project)) == policy
        except (ValueError, OSError):
            return False
    return valid


def skill_enabled(policy, name):
    return "skills" not in policy or name in policy["skills"]


def report_tools(policy):
    """An explicit local allowlist, including an empty one, applies to output too."""
    if not skill_enabled(policy, "answer_layout"):
        return frozenset()
    return frozenset(REPORT_TOOLS).intersection(policy.get("local_tools", REPORT_TOOLS))


def permitted_sources(sources, policy):
    return [s for s in sources if "library" in policy["tools"]
            and ("sources" not in policy or s["id"] in policy["sources"])]


class Exhausted(Exception):
    """A dispatch was denied before consuming its resource."""


class Allowance:
    """One run shares counters across workers and reserves a final review call."""

    def __init__(self, policy, previous):
        self.policy = policy
        self.counts = {k: previous.get(k, 0) for k in ("searches", "model_calls")}
        self.lock = Lock()
        self.pending = {}

    def snapshot(self):
        with self.lock:
            return dict(self.counts)

    def charge(self, name, reserve=0):
        with self.lock:
            if self.counts[name] + reserve >= self.policy["max_" + name]:
                raise Exhausted("模型调用已达上限" if name == "model_calls" else "外部查询已达上限")
            self.counts[name] += 1

    def search(self, query, channels, action):
        # Only share a retrieval within the same run and exact tool scope.
        key = content_id([channels, " ".join(query.split())])
        with self.lock:
            future = self.pending.get(key)
            owner = future is None
            if owner:
                future = self.pending[key] = Future()
        if owner:
            try:
                future.set_result(action())
            except Exception as exc:
                future.set_exception(exc)
                with self.lock:
                    self.pending.pop(key, None)
        return deepcopy(future.result())
