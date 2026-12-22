"""Map public search terms to approved MCP reads and citable evidence."""
import json
import re
from urllib.parse import quote

from . import brightdata
from .capabilities import CATALOG
from .mcp_client import session, MCPError, valid_repo
from .policy import Exhausted, PAPER_MCP, WEB_MCP

ARXIV = re.compile(r"(?<![\d.])\d{4}\.\d{4,5}(?:v\d+)?(?!\d)")
REPO = re.compile(r"[\w.-]+/[\w.-]+", re.ASCII)
SAMPLES = {"mcp.hf": "google-bert/bert-base-uncased", "mcp.ctx": "FastAPI",
           "mcp.arx": "1706.03762", "mcp.oa": "10.1038/nature14539", "mcp.git": "README.md"}


def available(run, capabilities):
    active = set()
    if run.get("paper_search"):
        active.update(PAPER_MCP)
    if run.get("web_search"):
        active.update(WEB_MCP)
    return {k: opt for k, opt in capabilities.get("mcp", {}).items()
            if k in active and k in run.get("policy", {}).get("tools", ()) and opt.get("tools")}


def method_hint(services):
    # Web reading is bound to actual SERP hits or the user's explicit URLs.
    services = {k: v for k, v in services.items() if k != brightdata.SERVICE}
    if not services:
        return ""
    github = ("GitHub 找开源实现用 search_repositories，target 只填原问题中的论文标题或关键词。"
              "仅在用户写出 GitHub 链接或 owner/repo 时使用仓库内工具，target 填文件路径、提交号或源码关键词。"
              if "mcp.git" in services else "")
    names = [f"{k} {CATALOG[k].name} {','.join(opt['tools'])}"
             for k, opt in services.items()]
    return ('如需这些公开来源，在 JSON 增加 mcp 数组，最多两项，格式为'
            '{"service":"mcp.arx","tool":"get_abstract","target":"1706.03762"}。'
            '只能选下列已授权工具。target 仅用提问中出现的公开标识、库名、文件路径、提交号或检索词。'
            '仅查本地时留空。Context7 查文档时填库名，Hugging Face 填组织/模型。'
            + github + "；".join(names))


GITHUB_LINK = re.compile(
    r"(?<![\w./@-])(?:https?://)?(?:www\.)?github\.com/([\w-]+/[\w.-]+)", re.I | re.ASCII)
GITHUB_SHORT = re.compile(r"(?<![\w./@-])([\w-]+/[\w.-]+)(?![\w./-])", re.ASCII)
FILE_PATH = re.compile(
    r"(?<![\w./-])(?:[\w.-]+/)*[\w.-]+\.(?:md|py|ts|js|rs|go|json|txt|cpp|h|java|ya?ml|toml|ipynb)\b",
    re.I | re.ASCII)


def github_repo(question):
    """Only the user's own question can select a repository, never agent-generated search text."""
    link = GITHUB_LINK.search(question)
    if link:
        return link[1].rstrip(".").removesuffix(".git")
    explicit = re.search(r"github|仓库|源码|代码|提交|readme|repo\b", question, re.I)
    if not explicit and re.search(r"hugging\s*face|\bhf\b|模型|数据集", question, re.I):
        return ""
    plain = re.sub(r"https?://[^\s，。、；]+", " ", question, flags=re.I)
    for match in GITHUB_SHORT.finditer(plain):
        repo = match[1].rstrip(".").removesuffix(".git")
        if not explicit and (repo.replace("/", "").isdigit() or repo.isupper()):
            continue
        if valid_repo(repo) and not FILE_PATH.fullmatch(repo):
            return repo
    return ""


def _github_request(question, tools, proposal):
    repo = github_repo(question)
    if not repo:
        if "search_repositories" not in tools:
            return None
        if proposal and proposal[0] == "search_repositories":
            return proposal
        if not re.search(r"github|开源(?:实现|仓库|项目|代码)", question, re.I):
            return None
        # Extract a short topic, never forward the whole question or a URL.
        quoted = re.search(r'[「“《"`]+([^」”》"`\n]{1,120})[」”》"`]+', question)
        terms = re.sub(r'https?://\S+|(?<![\w-])(?:on github|github|repositories|repository|search|find)(?![\w-])',
                       ' ', question, flags=re.I | re.ASCII)
        words = re.findall(r'[a-z0-9][a-z0-9.+#-]*', terms, re.I | re.ASCII)
        target = quoted[1] if quoted else " ".join(words[:12])
        if not target:
            target = re.sub(r"请|帮我|在|搜索|查找|寻找|相关|开源|实现|仓库|项目|代码|的", " ", terms).strip()
        return ("search_repositories", target[:120]) if target else None

    if proposal and proposal[0] != "search_repositories" and proposal[1].casefold() != repo.casefold():
        return proposal
    commit = re.search(r"\b[a-f0-9]{7,40}\b", question, re.I | re.ASCII)
    if commit and "get_commit" in tools:
        return "get_commit", commit[0]
    if "list_commits" in tools and re.search(r"提交|commits?", question, re.I):
        return "list_commits", repo
    rest = re.sub(r"(?:https?://)?(?:www\.)?github\.com/", "", question, flags=re.I)
    rest = re.sub(re.escape(repo) + r"(?:/blob/(?:main|master|HEAD)/)?", " ", rest, flags=re.I)
    path = FILE_PATH.search(rest)
    if path and "get_file_contents" in tools:
        return "get_file_contents", path[0]
    if "search_code" in tools:
        term = re.search(r"(?:搜索|搜一下|搜|查找|检索|定位|search for|search)\s*"
                         r"(?:源码|代码)?[：:\s`「“\"]*([\w.+#-]+)", rest, re.I | re.ASCII)
        if term:
            return "search_code", term[1]
    if "get_file_contents" in tools:
        return "get_file_contents", "README.md"
    if "search_repositories" in tools:
        return "search_repositories", repo
    return None


def requests_for(query, services, proposals, *, question=None):
    """No arbitrary URLs, raw tool arguments, history, or local evidence from the model."""
    question = query if question is None else question
    targets = {}
    for row in proposals[:2] if isinstance(proposals, list) else ():
        if not isinstance(row, dict):
            continue
        key, tool, target = (row.get(k) for k in ("service", "tool", "target"))
        if not all(isinstance(v, str) for v in (key, tool, target)):
            continue
        if (key != brightdata.SERVICE and key in services and tool in services[key]["tools"] and 0 < len(target) <= 150
                and target.casefold() in (question if key == "mcp.git" else query).casefold()):
            targets[key] = (tool, target)
    for key, opt in services.items():
        if key == "mcp.git":
            request = _github_request(question, opt["tools"], targets.pop(key, None))
            if request:
                targets[key] = request
            continue
        if key in targets:
            continue
        tools = opt["tools"]
        if key == "mcp.arx":
            paper = ARXIV.search(query)
            if paper:
                tool = ("export_citations" if re.search("引用|bibtex", query, re.I) else
                        "get_paper_outline" if re.search("大纲|目录|outline", query, re.I) else "get_abstract")
                targets[key] = (tool if tool in tools else tools[0], paper[0])
            elif "arxiv" in query.lower() and "search_papers" in tools:
                targets[key] = ("search_papers", query)
        elif key == "mcp.hf" and (re.search(r"hugging\s*face|\bhf\b", query, re.I)
                                 or (re.search("模型|数据集", query) and "github" not in query.lower())):
            match = REPO.search(re.sub(r"https?://huggingface.co/(?:datasets/)?", "", query))
            if match:
                targets[key] = ("hub_repo_details", match[0])
        elif key == "mcp.ctx":
            match = re.search(r"(?i)context7[：:\s]*(?:查询|查找|查)?\s*([a-z][\w.+-]*)", query, re.ASCII)
            if match:
                targets[key] = ("query-docs" if "query-docs" in tools else tools[0], match[1])
        elif key == "mcp.oa" and "openalex" in query.lower() and "search_works" in tools:
            targets[key] = ("search_works", query)
    return list(targets.items())[:2]


def _github(repo, tool, target):
    if tool == "search_repositories":
        if repo:
            query = f"is:public repo:{repo}"
        else:
            term = " ".join(re.findall(r"[\w.+#-]+", target)[:16])
            if not term:
                raise MCPError("需要仓库搜索词")
            query = f'is:public in:name,description,readme "{term}"'
        return dict(query=query, perPage=5), "https://github.com/search?type=repositories&q=" + quote(query)
    if not valid_repo(repo):
        raise MCPError("请在提问中指定公开仓库，例如 github/github-mcp-server")
    owner, project = repo.split("/")
    args = dict(owner=owner, repo=project)
    url = "https://github.com/" + repo
    if tool == "get_file_contents":
        if not re.fullmatch(r"[\w./-]+", target) or any(p in ("", ".", "..") for p in target.split("/")):
            raise MCPError("文件路径无效")
        args["path"] = target
        url += "/blob/HEAD/" + quote(target)
    elif tool == "get_commit":
        if not re.fullmatch("[a-fA-F0-9]{7,40}", target):
            raise MCPError("需要提交编号")
        args["sha"] = target
        url += "/commit/" + target
    elif tool == "list_commits":
        args["perPage"] = 5
        url += "/commits"
    elif tool == "search_code":
        term = " ".join(re.findall(r"[\w.+#-]+", target)[:6])
        if not term:
            raise MCPError("需要搜索词")
        args = dict(query=f'repo:{repo} "{term}"', perPage=5)
        url += "/search?q=" + quote(term)
    return args, url


def read(key, opt, tool, target, query, *, check=lambda: None, charge=lambda _: None):
    if key == brightdata.SERVICE or tool not in opt["tools"]:
        raise MCPError("未授权的工具")
    if key == "mcp.git":
        repo = github_repo(query)
        args, url = _github(repo, tool, target)
        opt = dict(opt, repo=repo)
    with session(key, opt, check) as (schemas, invoke):
        def call(name, args):
            if name not in schemas:
                raise MCPError("工具不可用或未授权")
            check()
            charge(name)
            return invoke(name, args)

        title = CATALOG[key].name + " · " + target[:100]
        level = "检索摘要"
        if key == "mcp.ctx":
            library = target
            if not target.startswith("/") or tool == "resolve-library-id":
                text = call("resolve-library-id", dict(libraryName=target, query=query))
                hit = re.search(r"library ID:\s*(/[\w./-]+)", text, re.I)
                if not hit:
                    raise MCPError("未匹配到文档库")
                library = hit[1]
            if not re.fullmatch(r"/[\w.-]+/[\w./-]+", library):
                raise MCPError("需指定有效的 Context7 库 ID")
            url = "https://context7.com" + library
            if tool == "query-docs":
                text = call(tool, dict(libraryId=library, query=query))
                level = "文档片段"
        elif key == "mcp.git":
            if repo:
                title = f"GitHub · {repo}" + (f" · {target[:100]}" if target != repo else "")
            text = call(tool, args)
            if tool == "get_file_contents":
                level = "源码片段"
        elif key == "mcp.hf":
            if not REPO.fullmatch(target) or ".." in target:
                raise MCPError("需要 Hugging Face 仓库 ID")
            dataset = bool(re.search("数据集|dataset", query, re.I))
            args = dict(repo_ids=[target])
            if dataset:
                args["repo_type"] = "dataset"
            text = call(tool, args)
            url = "https://huggingface.co/" + ("datasets/" if dataset else "") + target
        elif key == "mcp.arx":
            if tool == "search_papers":
                text = call(tool, dict(query=target, max_results=3))
                url = "https://arxiv.org/search/?searchtype=all&query=" + quote(target)
            else:
                if not ARXIV.fullmatch(target):
                    raise MCPError("需要 arXiv 编号")
                url = "https://arxiv.org/abs/" + target
                args = dict(paper_ids=[target]) if tool == "export_citations" else dict(paper_id=target)
                text = call(tool, args)
                if tool == "get_abstract":
                    paper = json.loads(text)
                    title = "arXiv · " + paper["title"]
                    text = paper["abstract"]
                    level = "摘要"
                elif tool == "export_citations":
                    text = json.loads(text)["bibtex"]
                    level = "题录"
        else:
            props = schemas.get(tool, {}).get("properties", {})
            if tool == "search_works":
                args = dict(query=target, limit=3)
            elif tool == "resolve_references":
                args = {"references": [target]}
            else:
                args = {"work_id" if "work_id" in props else "id": target}
            text = call(tool, args)
            url = "https://openalex.org/works?search=" + quote(target)
            level = "题录"
        if not isinstance(text, str) or not text.strip():
            raise MCPError("没有可用的证据")
        row = dict(id=url, url=url, kind="web" if key in WEB_MCP else "academic",
                   level=level, title=title[:180], text=text[:3600], mcp=key, tool=tool)
        if key == "mcp.arx" and tool != "search_papers":
            row["pdf_urls"] = ["https://arxiv.org/pdf/" + target]
        return row


def retrieve(query, run, capabilities, limit, send):
    services = available(run, capabilities)
    question = run.get("question", query)
    requests = requests_for(query, services, run["workflow"].get("mcp", []), question=question)
    if not requests:
        return None
    results = []
    for key, (tool, target) in requests:
        first = True

        def charge(name):
            nonlocal first
            if not first:
                limit.allowance.charge("searches")
            first = False
            send("trace", f"调用工具 · MCP · {CATALOG[key].name} · {name}")
        try:
            limit.before_dispatch()
            # Reserve the first read before even opening a connection.
            limit.allowance.charge("searches")
            row = read(key, services[key], tool, target, question if key == "mcp.git" else query,
                       check=limit.before_dispatch, charge=charge)
            limit.before_dispatch()
            results.append(row)
            send("trace", f"外部检索 · MCP · {row['title']}")
        except Exhausted as exc:
            send("trace", str(exc))
            break
        except MCPError as exc:
            send("trace", f"外部检索 · MCP · {CATALOG[key].name} · {exc}")
    return results


def probe(key, opt):
    """Use only fixed public examples, never a project's prompt or documents."""
    if key == brightdata.SERVICE:
        title, text = brightdata.fetch("https://www.w3.org/standards/", opt)
        return f"web_fetch · {title or 'W3C'} · 已读取 {len(text)} 字符"
    target = SAMPLES[key]
    tools = opt["tools"]
    preferred = {"mcp.git": "search_repositories", "mcp.oa": "get_work",
                 "mcp.ctx": "query-docs", "mcp.arx": "get_abstract"}.get(key)
    tool = preferred if preferred in tools else tools[0]
    if key == "mcp.ctx" and "resolve-library-id" not in tools:
        target = "/websites/fastapi_tiangolo"
    if key == "mcp.oa" and tool == "search_works":
        target = "attention is all you need"
    question = target + (" GET route" if key == "mcp.ctx" else "")
    if key == "mcp.git":
        if tool == "search_repositories":
            target = question = "github-mcp-server"
        else:
            question = "GitHub github/github-mcp-server"
    if key == "mcp.git" and tool == "get_commit":
        with session(key, dict(opt, repo=github_repo(question))) as (schemas, _):
            if tool in schemas:
                return "已验证 get_commit 权限。指定提交编号后可读取公开提交。"
    row = read(key, opt, tool, target, question)
    text = re.sub(r"(?m)^#{1,6} +|\*\*|`", "", row["text"])
    detail = " ".join(text.split())
    if len(detail) > 200:
        detail = detail[:197].rsplit(" ", 1)[0] + "…"
    return f"{tool} · {detail}"
