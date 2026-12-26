"""LumiLeaf's local MCP tools over newline-delimited UTF-8 JSON-RPC."""
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Event, Lock
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from lumileaf import __version__
from lumileaf.cli import CommandError, dispatch
from lumileaf.services.external_access import Denied

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MAX_LINE = 256 * 1024


class Empty(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Page(Empty):
    offset: int = Field(0, ge=0)
    limit: int = Field(20, ge=1, le=100)


class Papers(Page):
    query: str = Field("", max_length=500)


class Identifier(Empty):
    id: str = Field(min_length=1, max_length=128)


class Runs(Page, Identifier):
    pass


PaperId = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]


class Paper(Empty):
    id: PaperId


class Read(Paper):
    page: int = Field(1, ge=1)
    count: int = Field(1, ge=1, le=10)


class Find(Paper):
    query: str = Field(min_length=1, max_length=2000)
    limit: int = Field(8, ge=1, le=100)


class Report(Paper):
    mode: Literal["quick", "full", "deep"] = "quick"


class Analyze(Report):
    use_model: bool = Field(description="Must be true to confirm sending data to the configured model.")


class Research(Empty):
    paper: list[PaperId] = Field(min_length=1, max_length=50)
    question: str = Field(min_length=1, max_length=8000)
    use_model: bool = Field(description="Must be true to confirm a potentially multi-call model run.")


TOOLS = {
    "doctor": (Empty, "查看版本、论文与研究课题数量"),
    "papers": (Papers, "按标题搜索本机论文库，返回论文 ID"),
    "read": (Read, "按论文 ID 读取 PDF 原文，页码从 1 开始"),
    "find": (Find, "检索指定论文中的相关段落和页码"),
    "report": (Report, "读取已有快读、全文精读或分段精读报告"),
    "projects": (Empty, "列出本机研究课题"),
    "runs": (Runs, "按课题 ID 列出研究任务"),
    "result": (Identifier, "按任务 ID 读取已完成的研究报告和引用"),
    "analyze": (Analyze, "用户明确要求时调用已配置模型进行论文阅读，可能收费"),
    "research": (Research, "用户明确要求时用研究 Agent 分析指定本地论文，不联网搜索，可能多次收费"),
}


def tools():
    for action, (schema, description) in TOOLS.items():
        paid = action in ("analyze", "research")
        yield dict(name="lumileaf_" + action, description=description, inputSchema=schema.model_json_schema(),
                   annotations=dict(readOnlyHint=not paid, destructiveHint=False, idempotentHint=not paid,
                                    openWorldHint=paid))


def call(root, action, arguments, cancel):
    try:
        fields = TOOLS[action][0].model_validate(arguments).model_dump()
        if action in ("analyze", "research") and not fields["use_model"]:
            raise CommandError("请先确认使用 LumiLeaf 模型，设置 use_model=true。")
        result = dispatch(Namespace(command=action, **fields), root, channel="MCP", cancelled=cancel.is_set)
        return dict(content=[dict(type="text", text=json.dumps(result, ensure_ascii=False))], isError=False)
    except ValidationError:
        message = "工具参数无效，请核对参数类型、范围与必填项。"
    except (Denied, CommandError) as exc:
        message = str(exc)
    except Exception as exc:
        message = f"LumiLeaf 操作失败（{type(exc).__name__}）。"
    return dict(content=[dict(type="text", text=message)], isError=True)


def serve(root, source, sink):
    """Keep ping and cancellation responsive during a long or interactive tool call."""
    phase = "new"
    pending = {}
    lock = Lock()
    output = Lock()

    def send(identifier, result=None, *, code=None, message=""):
        reply = dict(jsonrpc="2.0", id=identifier)
        if code is None:
            reply["result"] = result
        else:
            reply["error"] = dict(code=code, message=message)
        with output:
            sink.write(json.dumps(reply, ensure_ascii=True, allow_nan=False).encode() + b"\n")
            sink.flush()

    def invoke(identifier, action, arguments, cancel):
        try:
            result = call(root, action, arguments, cancel)
            if not cancel.is_set():
                send(identifier, result)
        finally:
            with lock:
                pending.pop(identifier, None)

    def handle(request):
        nonlocal phase
        if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
            return send(None, code=-32600, message="Invalid request")
        identifier = request.get("id")
        method = request.get("method")
        params = request.get("params", {})
        if "id" not in request and isinstance(method, str):
            if method == "notifications/initialized" and phase == "starting":
                phase = "ready"
            elif method == "notifications/cancelled" and isinstance(params, dict):
                key = params.get("requestId")
                with lock:
                    if type(key) in (int, str) and key in pending:
                        pending[key].set()
            return
        if type(identifier) not in (int, str) or not isinstance(method, str):
            return send(None, code=-32600, message="Invalid request")
        if not isinstance(params, dict):
            return send(identifier, code=-32602, message="Invalid params")
        if method == "ping":
            return send(identifier, {})
        if method == "initialize" and phase == "new":
            version = params.get("protocolVersion")
            info = params.get("clientInfo")
            if (not isinstance(version, str) or not isinstance(params.get("capabilities"), dict)
                    or not isinstance(info, dict) or not all(isinstance(info.get(k), str) for k in ("name", "version"))):
                return send(identifier, code=-32602, message="Invalid initialization")
            phase = "starting"
            return send(identifier, dict(protocolVersion=version if version in VERSIONS else VERSIONS[0],
                                         serverInfo=dict(name="lumileaf", version=__version__),
                                         capabilities={"tools": {"listChanged": False}}))
        if phase != "ready":
            return send(identifier, code=-32002, message="Server not initialized")
        if method == "tools/list":
            return send(identifier, {"tools": list(tools())})
        if method != "tools/call":
            return send(identifier, code=-32601, message="Method not found")
        name, arguments = params.get("name"), params.get("arguments", {})
        action = name.removeprefix("lumileaf_") if isinstance(name, str) else None
        if name == action or action not in TOOLS or not isinstance(arguments, dict):
            return send(identifier, code=-32602, message="Unknown tool or invalid arguments")
        with lock:
            if identifier in pending or len(pending) >= 8:
                return send(identifier, code=-32600, message="Duplicate ID or too many calls")
            cancel = pending[identifier] = Event()
        worker.submit(invoke, identifier, action, arguments, cancel)

    with ThreadPoolExecutor(max_workers=1) as worker:
        try:
            while True:
                line = source.readline(MAX_LINE + 1)
                if not line:
                    break
                if len(line) > MAX_LINE:
                    send(None, code=-32600, message="Request too large")
                    break
                try:
                    request = json.loads(line.decode("utf-8"))
                except (ValueError, RecursionError):
                    send(None, code=-32700, message="Parse error")
                    continue
                handle(request)
        finally:
            with lock:
                for cancel in pending.values():
                    cancel.set()
    return 0
