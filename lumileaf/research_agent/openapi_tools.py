"""OpenAPI 3.x import/export for a small, explicit subset of read-only HTTP operations."""
import json
import math
import re
from urllib.parse import quote, unquote, urljoin, urlsplit
from uuid import uuid4

MAX_BYTES = 2 * 1024 * 1024
NO_PARAMS = "无参数"
NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,79}")
PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_.-]*)\}")
SECRET = re.compile(r"(?i)^(?:access[-_]?token|api[-_]?key|key|secret|token|password|auth|authorization|signature)$")
METHOD_FIELDS = {"_method", "x-http-method", "x-method-override", "x-http-method-override"}
TYPES = ("string", "integer", "number", "boolean")


class ToolError(ValueError):
    """Safe to display. Never include arbitrary response bodies or credential values."""


def check_url(url, *, document=False):
    if (not isinstance(url, str) or len(url) > 2048 or "\\" in url or "#" in url
            or any(c.isspace() or not c.isprintable() or c in '<>"' for c in url)):
        raise ToolError("请输入有效的公开 HTTPS 地址")
    try:
        u = urlsplit(url)
        valid = (u.scheme == "https" and u.hostname and u.username is None and u.port in (None, 443)
                 and not re.search(r"[%{}]", u.netloc) and u.hostname.isascii()
                 and (document or "?" not in url))
    except ValueError:
        valid = False
    if not valid:
        raise ToolError("仅允许公开 HTTPS 地址，端口为 443，接口地址不能包含凭据、查询串或片段")
    if any(p in (".", "..") for p in unquote(u.path).split("/")):
        raise ToolError("接口路径不能包含相对路径段")
    return u


def _deref(doc, obj):
    seen = set()
    while isinstance(obj, dict) and "$ref" in obj:
        ref = obj["$ref"]
        if not isinstance(ref, str) or not ref.startswith("#/") or ref in seen or len(seen) >= 20:
            raise ToolError("仅支持文档内部、无循环的引用")
        seen.add(ref)
        obj = doc
        for part in ref[2:].split("/"):
            if not isinstance(obj, dict):
                raise ToolError("无法解析内部引用")
            obj = obj.get(part.replace("~1", "/").replace("~0", "~"))
    if not isinstance(obj, dict):
        raise ToolError("无效的 OpenAPI 对象或引用")
    return obj


def _text(value, length=500):
    return " ".join(value.split())[:length] if isinstance(value, str) else ""


def _auth(doc, op):
    security = op.get("security", doc.get("security", []))
    if security == [] or security == [{}]:
        return {}
    if not isinstance(security, list) or len(security) != 1 or len(security[0]) != 1:
        raise ToolError("只支持单一 API Key 或 Bearer 认证")
    key = next(iter(security[0]))
    scheme = _deref(doc, doc["components"]["securitySchemes"][key])
    if scheme.get("type") == "http" and scheme.get("scheme", "").lower() == "bearer":
        return {"type": "bearer"}
    if scheme.get("type") == "apiKey":
        return {"type": "apiKey", "in": scheme["in"], "name": scheme["name"]}
    raise ToolError("不支持该认证方式")


def auth_label(auth):
    if not auth:
        return "无需认证"
    if auth["type"] == "bearer":
        return "Bearer Token"
    return ("请求头" if auth["in"] == "header" else "查询参数") + " · " + auth["name"]


def _parameter(doc, raw):
    p = _deref(doc, raw)
    name, loc = p["name"], p["in"]
    schema = _deref(doc, p.get("schema", {}))
    if ("content" in p or schema.keys() & {"oneOf", "allOf", "anyOf", "not", "items", "properties"}
            or p.get("style", "simple" if loc == "path" else "form") != ("simple" if loc == "path" else "form")):
        raise ToolError("仅支持普通路径参数和查询参数")
    kind = schema.get("type", "string")
    if kind not in TYPES:
        raise ToolError("仅支持字符串、数值和布尔参数")
    result = dict(name=name, location=loc, required=loc == "path" or bool(p.get("required")),
                  description=_text(p.get("description"), 160), type=kind)
    for k in ("enum", "minimum", "maximum", "minLength", "maxLength"):
        if k in schema:
            result[k] = schema[k]
    return result


def validate(spec):
    if not isinstance(spec, dict) or set(spec) != {"server", "path", "operationId", "params", "mime", "auth"}:
        raise ToolError("GET 接口配置不完整")
    server, path = spec["server"], spec["path"]
    check_url(server)
    if (not isinstance(path, str) or not path.startswith("/") or path.startswith("//")
            or re.search(r"[{}]", PLACEHOLDER.sub("", path)) or "{" in server or "}" in server):
        raise ToolError("请检查接口路径与占位符")
    check_url(server + path)
    if not isinstance(spec["operationId"], str) or not spec["operationId"].strip() or len(spec["operationId"]) > 200:
        raise ToolError("操作标识无效")
    if (not isinstance(spec["mime"], str) or len(spec["mime"]) > 128
            or not re.fullmatch(r"text/[\w.+-]+|application/(?:[\w.-]+\+)?(?:json|xml)|application/(?:csv|yaml)",
                                spec["mime"], re.ASCII | re.IGNORECASE)):
        raise ToolError("仅支持 JSON、XML 或文本响应")
    auth = spec["auth"]
    if auth not in ({}, {"type": "bearer"}):
        if (not isinstance(auth, dict) or set(auth) != {"type", "in", "name"} or auth["type"] != "apiKey"
                or auth["in"] not in ("header", "query") or not isinstance(auth["name"], str)
                or not NAME.fullmatch(auth["name"])):
            raise ToolError("仅支持 Bearer 或请求头、查询参数中的 API Key")
        if auth["name"].lower() in METHOD_FIELDS:
            raise ToolError("认证字段不能覆盖请求方法")
        if auth["in"] == "header" and auth["name"].lower() in {
                "host", "cookie", "connection", "transfer-encoding", "content-length", "upgrade",
                "accept-encoding", "proxy-authorization", "accept", "user-agent", "te", "trailer", "expect"}:
            raise ToolError("不允许使用此认证请求头")
    params = spec["params"]
    if not isinstance(params, list) or len(params) > 40:
        raise ToolError("每个工具最多支持 40 个参数")
    names, paths = set(), set()
    for p in params:
        if (not isinstance(p, dict) or not isinstance(p.get("name"), str) or not NAME.fullmatch(p["name"])
                or p.get("location") not in ("query", "path") or p.get("type") not in TYPES
                or type(p.get("required")) is not bool or not isinstance(p.get("description"), str)):
            raise ToolError("参数只支持具名的 path 和 query 标量")
        name = p["name"]
        if (name in names or SECRET.fullmatch(name) or name.lower() in METHOD_FIELDS
                or name == auth.get("name")):
            raise ToolError("参数名重复、包含凭据字段或覆盖请求方法。请改用认证配置")
        names.add(name)
        if p["location"] == "path":
            paths.add(name)
        if "enum" in p and (not isinstance(p["enum"], list) or not 0 < len(p["enum"]) <= 256
                            or any(type(v) not in (str, int, float, bool)
                                   or (isinstance(v, float) and not math.isfinite(v))
                                   or (isinstance(v, str) and len(v) > 1024) for v in p["enum"])):
            raise ToolError("参数枚举无效")
        for k in ("minimum", "maximum", "minLength", "maxLength"):
            if k in p and (type(p[k]) not in (int, float)
                           or (isinstance(p[k], float) and not math.isfinite(p[k]))
                           or (k.endswith("Length") and (type(p[k]) is not int or p[k] < 0))):
                raise ToolError("参数范围无效")
    if set(PLACEHOLDER.findall(path)) != paths:
        raise ToolError("路径参数与地址中的占位符不一致")


def _from_operation(doc, path, item, base):
    op = _deref(doc, item["get"])
    if "requestBody" in op:
        raise ToolError("不支持带请求体的 GET")
    servers = op.get("servers", item.get("servers", doc.get("servers"))) or [{"url": "/"}]
    server = servers[0]["url"]
    if not isinstance(server, str) or "{" in server or not server or any(c.isspace() for c in server):
        raise ToolError("请将服务地址变量替换为实际域名")
    server = urljoin(base, server).rstrip("/")
    params = {}
    for owner in (item, op):
        for raw in owner.get("parameters", []):
            param = _parameter(doc, raw)
            params[param["location"], param["name"]] = param
    responses = op.get("responses", {})
    response = next((v for k, v in responses.items() if str(k).startswith("2")), responses.get("default", {}))
    content = _deref(doc, response).get("content", {})
    mime = next((k for k in content if "json" in k), next(iter(content), "application/json"))
    if mime == "*/*":
        mime = "application/json"
    opid = _text(op.get("operationId"), 200) or "get_" + re.sub(r"\W+", "_", path).strip("_")[:120]
    name = _text(op.get("summary"), 48) or opid[:48]
    desc = _text(op.get("description"), 1024) or name
    spec = dict(server=server, path=path, operationId=opid, params=list(params.values()),
                auth=_auth(doc, op), mime=mime)
    validate(spec)
    return name, desc, spec


def parse_document(data, base=""):
    """Return supported GETs and per-operation reasons for skipped endpoints."""
    if len(data) > MAX_BYTES:
        raise ToolError("OpenAPI 文档不能超过 2 MiB")
    try:
        text = data.decode("utf-8-sig") if isinstance(data, bytes) else data
        if text.lstrip().startswith("{"):
            doc = json.loads(text)
        else:
            import yaml
            try:
                if any(isinstance(t, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken)) for t in yaml.scan(text)):
                    raise ToolError("请展开 YAML 锚点和别名后再导入")
                doc = yaml.safe_load(text)
            except yaml.YAMLError:
                raise ToolError("YAML 文档格式错误") from None
    except ToolError:
        raise
    except (ValueError, RecursionError, OverflowError):
        raise ToolError("请提供 UTF-8 编码的 OpenAPI JSON 或 YAML 文件") from None
    if (not isinstance(doc, dict) or not re.fullmatch(r"3\.[012]\.\d+", str(doc.get("openapi")))
            or not isinstance(doc.get("paths"), dict)):
        raise ToolError("需要包含 paths 的 OpenAPI 3.0、3.1 或 3.2 文档")
    accepted, skipped = [], []
    expanded_size = 0
    for path, raw in doc["paths"].items():
        try:
            item = _deref(doc, raw)
            if "get" not in item:
                skipped.append(f"{str(path)[:100]} · 无 GET 操作")
                continue
            operation = _from_operation(doc, path, item, base)
            expanded_size += len(json.dumps(operation, ensure_ascii=False).encode("utf-8"))
            accepted.append(operation)
        except ToolError as exc:
            skipped.append(f"{str(path)[:100]} · {exc}")
        except (KeyError, TypeError, ValueError, AttributeError, IndexError):
            skipped.append(f"{str(path)[:100]} · 接口定义不完整")
        if expanded_size > MAX_BYTES * 2:
            raise ToolError("引用展开后超过 4 MiB，请拆分文档")
        if len(accepted) > 300:
            raise ToolError("单次导入最多支持 300 个 GET 接口，请拆分文档")
    if not accepted:
        raise ToolError("没有可导入的只读 GET 接口。\n" + "\n".join(skipped[:4]))
    return accepted, skipped


def manual(url, params, output, auth, original=None):
    """Retain imported types and required fields when editing an operation."""
    parsed = check_url(url)
    if original and url == original["server"] + original["path"]:
        server, path = original["server"], original["path"]
    else:
        server, path = "https://" + parsed.netloc, parsed.path or "/"
    old = {p["name"]: p for p in original["params"]} if original else {}
    paths = set(PLACEHOLDER.findall(path))
    names = [] if params == NO_PARAMS else [v for v in re.split(r"[\s,，、]+", params) if v]
    names += [k for k in sorted(paths) if k not in names]
    entries = []
    for name in names:
        location = "path" if name in paths else "query"
        p = old.get(name, {})
        if p.get("location") != location:
            p = dict(name=name, location=location, required=name in paths, type="string", description="")
        entries.append(p)
    mime = {"json": "application/json", "text": "text/plain", "文本": "text/plain", "html": "text/html",
            "xml": "application/xml", "csv": "text/csv"}.get(output.lower(), output)
    spec = dict(server=server, path=path, operationId=original["operationId"] if original else "get_" + uuid4().hex,
                params=entries, mime=mime, auth=auth)
    validate(spec)
    return spec


def make_entry(name, description, spec, key=None):
    from .capabilities import Entry, validate_profile
    validate(spec)
    fields = ", ".join(p["name"] for p in spec["params"]) or NO_PARAMS
    entry = Entry(key or "user." + uuid4().hex, "tool", name, "OpenAPI", "settings", False,
                  description, f"{fields}|{spec['mime']}|只读 GET",
                  address=spec["server"] + spec["path"], operation=spec)
    validate_profile(entry)
    return entry


def export_document(entry, yaml_format=False):
    spec = entry.operation
    validate(spec)
    params = []
    for p in spec["params"]:
        schema = {k: v for k, v in p.items() if k in ("type", "enum", "minimum", "maximum", "minLength", "maxLength")}
        params.append({"name": p["name"], "in": p["location"], "required": p["required"],
                       "description": p["description"], "schema": schema})
    op = dict(operationId=spec["operationId"], summary=entry.name, description=entry.description,
              parameters=params, responses={"200": {"description": "OK", "content": {spec["mime"]: {}}}})
    doc = dict(openapi="3.1.0", info={"title": entry.name, "version": "1.0.0"},
               servers=[{"url": spec["server"]}], paths={spec["path"]: {"get": op}})
    if spec["auth"]:
        auth = spec["auth"]
        scheme = {"type": "http", "scheme": "bearer"} if auth["type"] == "bearer" else auth
        doc["components"] = {"securitySchemes": {"ToolAuth": scheme}}
        op["security"] = [{"ToolAuth": []}]
    if yaml_format:
        import yaml
        return yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
    return json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def checked_value(p, value):
    name = p["name"]
    if type(value) not in (str, int, float, bool):
        raise ToolError(f"{name} 必须是单个参数值")
    text = str(value).strip()
    if not text or len(text) > 1024 or any(ord(c) < 32 for c in text):
        raise ToolError(f"{name} 为空、过长或含控制字符")
    try:
        if p["type"] == "boolean":
            value = {"true": True, "false": False}[text.lower()]
            text = text.lower()
        elif p["type"] in ("number", "integer"):
            if not re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?", text):
                raise ValueError
            value = int(text) if p["type"] == "integer" else float(text)
            if not math.isfinite(value) or not p.get("minimum", -math.inf) <= value <= p.get("maximum", math.inf):
                raise ValueError
        else:
            value = text
            if not p.get("minLength", 0) <= len(text) <= p.get("maxLength", 1024):
                raise ValueError
        if "enum" in p and value not in p["enum"]:
            raise ValueError
    except (KeyError, ValueError, OverflowError):
        raise ToolError(f"{name} 的类型、范围或枚举值不符合接口定义") from None
    return text


def request_parts(spec, values):
    validate(spec)
    if not isinstance(values, dict) or set(values) - {p["name"] for p in spec["params"]}:
        raise ToolError("包含未授权的参数")
    path, query = spec["path"], {}
    for p in spec["params"]:
        key = p["name"]
        if key not in values or values[key] == "":
            if p["required"] or p["location"] == "path":
                raise ToolError(f"请填写必填参数 {key}")
            continue
        value = checked_value(p, values[key])
        if p["location"] == "path":
            if value in (".", "..") or any(c in value for c in "/\\%?#"):
                raise ToolError("路径参数需为单个路径段")
            path = path.replace("{" + key + "}", quote(value, safe=""))
        else:
            query[key] = value
    return spec["server"] + path, query
