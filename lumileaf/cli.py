"""Headless LumiLeaf commands for Codex. Never enter the desktop startup path."""
import argparse
from contextlib import closing
import json
import logging
from pathlib import Path
import re
import sqlite3
import sys

# The installed skill launches this file with the project's interpreter in isolated mode.
if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lumileaf import __version__
from lumileaf.services.identity import DATA_DIR, KEYRING_SERVICE
from lumileaf.services.external_access import Denied, Grant


class CommandError(ValueError):
    """Safe to display to the caller."""


def _database(root):
    path = root / "library.sqlite3"
    if not path.is_file():
        raise CommandError("找不到论文库，请先在 LumiLeaf 中导入论文。")
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True))


def _papers(root, query, offset, limit):
    with _database(root) as db:
        rows = db.execute("SELECT id, title FROM paper_index WHERE removed=0 "
                          "ORDER BY favorite_rank DESC, rowid DESC")
        results = [dict(id=key, title=title) for key, title in rows
                   if query.casefold() in title.casefold()]
    return dict(total=len(results), papers=results[offset:offset + limit])


def _paper(root, key):
    if not re.fullmatch("[a-f0-9]{64}", key):
        raise CommandError("请使用 papers 返回的完整论文 ID。")
    with _database(root) as db:
        row = db.execute("SELECT data FROM papers JOIN paper_index USING(id) "
                         "WHERE id=? AND removed=0", (key,)).fetchone()
    if not row:
        raise CommandError("论文不存在或已移除。")
    paper = json.loads(row[0])
    if paper.get("removed") or paper["id"] != key:
        raise CommandError("论文记录不可用。")
    return paper


def _pdf(root, key):
    directory = root / "papers"
    path = directory / (key + ".pdf")
    if directory.is_symlink() or path.is_symlink() or not path.is_file():
        raise CommandError("论文原文件不可用。")
    return path


def _spaces(root):
    # ResearchStore.load() performs recovery writes for in-flight desktop jobs.
    path = root / "research-spaces.json"
    return json.loads(path.read_text("utf-8")) if path.exists() else []


def _references(items):
    result = []
    for index, item in enumerate(items, 1):
        ref = dict(tag=f"E{index}", title=item.get("title", ""), id=item.get("id", ""))
        if item.get("kind") == "paper" and isinstance(item.get("page"), int):
            ref["page"] = item["page"] + 1
        result.append(ref)
    return result


def _saved_research(root, args):
    spaces = _spaces(root)
    if args.command == "projects":
        return dict(projects=[dict(id=s["id"], name=s["name"], runs=len(s.get("runs", [])))
                              for s in spaces])
    for space in spaces:
        runs = space.get("runs", [])
        if args.command == "runs" and space["id"] == args.id:
            return dict(total=len(runs), runs=[dict(id=r["id"], question=r["question"], status=r["status"])
                        for r in list(reversed(runs))[args.offset:args.offset + args.limit]])
        if args.command == "result":
            for run in runs:
                if run["id"] == args.id:
                    if run["status"] != "已完成":
                        raise CommandError("研究尚未完成，没有可交付的报告。")
                    return dict(question=run["question"], answer=run["answer"],
                                references=_references(run.get("evidence", [])))
    raise CommandError("未找到对应的研究课题或任务。")


def _model(root):
    from lumileaf.services.lazy import keyring
    from lumileaf.services.profiles import active_profile, normalize_profiles

    path = root / "config.json"
    saved = json.loads(path.read_text("utf-8")) if path.exists() else {}
    profile = active_profile(normalize_profiles(saved))
    if not profile.get("model", "").strip():
        raise CommandError("请先在 LumiLeaf 设置中配置模型。")
    key = keyring.get_password(KEYRING_SERVICE, profile.get("key_account", "api")) or ""
    return profile, key, saved.get("theme", "dark")


def _research(root, args, grant):
    from lumileaf.research_agent import capabilities, RunLimit
    from lumileaf.research_agent.policy import policy_guard, read_policy, resolve
    from lumileaf.research_agent.service import execute_run, prepare_run

    # A new, transient research context has no desktop history or prior grants.
    project = "codex"
    sources = []
    for key in dict.fromkeys(args.paper):
        paper = _paper(root, key)
        sources.append(dict(id=key, title=paper["title"], kind="paper", path=str(_pdf(root, key))))
    settings = capabilities.runtime_settings(capabilities.load_profiles(root), project)
    ceiling = resolve(read_policy(root, project), {"tools": ["library"], "sources": list(dict.fromkeys(args.paper))})
    policy = capabilities.authorize_run(settings, ceiling, sources, False, False, lambda _: False)
    if ("library" not in policy["tools"] or "local.pdf" not in policy["local_tools"]
            or any(s["id"] not in policy["sources"] for s in sources)):
        raise CommandError("研究权限不允许读取全部指定论文，请检查能力库和研究权限。")
    config, key, theme = _model(root)
    run = prepare_run({"id": project}, sources, args.question, config, history="", policy=policy,
                      force_research=True, capability_version=capabilities.version(settings))
    class ExternalLimit(RunLimit):
        def is_set(self):
            return super().is_set() or grant.is_set()

    limit = ExternalLimit()
    limit.capabilities = settings
    policy_check = policy_guard(root, project, policy)
    limit.authorized = capabilities.live_guard(root, project, {}, settings, lambda: grant.valid() and policy_check())
    output = {}

    def receive(kind, event):
        if event["kind"] == "trace_usage":
            grant.usage(event["value"])
        if event["kind"] == "done":
            status, answer = event["value"]
            output.update(status=status, answer=answer, references=_references(run["evidence"]))

    execute_run(run, sources, config, key, theme, limit, receive)
    if output.get("status") not in ("已完成", "等待补充"):
        raise CommandError("研究未完成，状态为" + output.get("status", "未知"))
    return output


def dispatch(args, root, *, channel="CLI", cancelled=lambda: False):
    """One authorization boundary for the CLI and MCP, including paid operations."""
    if args.command == "install-skill":
        from lumileaf.services.codex_bridge import install
        try:
            return dict(skill=str(install()))
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
    grant = Grant(root, channel, args.command, cancelled)
    outcome = "失败"
    try:
        grant.authorize(args)
        result = _perform(args, root, grant)
        grant.check()
        outcome = "成功"
        return result
    except Denied:
        outcome = "拒绝"
        raise
    finally:
        grant.store.audit(grant.label, channel, args.command, outcome, grant.tokens)


def _perform(args, root, grant):
    if args.command == "doctor":
        count = _papers(root, "", 0, 0)["total"] if (root / "library.sqlite3").exists() else 0
        return dict(version=__version__, papers=count, projects=len(_spaces(root)))
    if args.command == "papers":
        return _papers(root, args.query, args.offset, args.limit)
    if args.command in ("projects", "runs", "result"):
        return _saved_research(root, args)
    if args.command == "research":
        return _research(root, args, grant)

    paper = _paper(root, args.id)
    info = dict(id=paper["id"], title=paper["title"])
    if args.command == "report":
        record = paper.get("analyses", {}).get(args.mode, {})
        report = record.get("report") or record.get("text")
        if not record and args.mode == "quick":
            report = paper.get("summary")
        if not report or (record and not record.get("complete")):
            raise CommandError("没有该模式的已完成阅读报告。")
        return dict(info, mode=args.mode, report=report)

    import fitz
    with fitz.open(_pdf(root, args.id)) as doc:
        info["pages"] = len(doc)
        if args.command == "read":
            if not 1 <= args.page <= len(doc):
                raise CommandError(f"页码应在 1 至 {len(doc)} 之间。")
            return dict(info, text=[dict(page=i + 1, text=doc[i].get_text())
                                   for i in range(args.page - 1, min(len(doc), args.page - 1 + args.count))])
        if args.command == "find":
            from lumileaf.services.retrieval import PassageIndex
            hits = PassageIndex(doc).ranked(args.query)
            return dict(info, matches=[dict(page=p.page + 1, text=p.text) for p in hits[:args.limit]])
        pages = [(i, page.get_text()) for i, page in enumerate(doc)]

    from lumileaf.services.analysis import run_analysis
    from lumileaf.services.network import complete
    config, key, theme = _model(root)
    def event(message):
        data = json.loads(message)
        if data["kind"] == "model_call":
            grant.usage(data["usage"])

    def checked_complete(*positional, **kwargs):
        grant.check()
        return complete(*positional, **kwargs)

    result = run_analysis(pages, config, key, args.mode, checked_complete, event, theme=theme, cancel=grant)
    return dict(info, mode=args.mode, report=result.get("report") or result["text"], scope=result["scope"])


def parser():
    cli = argparse.ArgumentParser(prog="lumileaf", description="LumiLeaf 本地论文阅读与研究")
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("mcp", help="启动本地 MCP stdio 服务")
    commands.add_parser("consent", help=argparse.SUPPRESS)
    commands.add_parser("doctor", help="检查论文库和研究空间")
    commands.add_parser("install-skill", help="安装 Codex 的 $lumileaf 技能")
    commands.add_parser("projects", help="列出已保存的研究课题")
    papers = commands.add_parser("papers", help="按标题检索论文")
    papers.add_argument("query", nargs="?", default="")
    runs = commands.add_parser("runs", help="列出课题中的研究任务")
    runs.add_argument("id")
    for command in (papers, runs):
        command.add_argument("--limit", type=int, default=20)
        command.add_argument("--offset", type=int, default=0)
    commands.add_parser("result", help="读取已完成的研究报告").add_argument("id")
    read = commands.add_parser("read", help="提取 PDF 原文，页码从 1 开始")
    read.add_argument("id")
    read.add_argument("--page", type=int, default=1)
    read.add_argument("--count", type=int, choices=range(1, 11), default=1)
    find = commands.add_parser("find", help="检索论文段落")
    find.add_argument("id")
    find.add_argument("query")
    find.add_argument("--limit", type=int, default=8)
    report = commands.add_parser("report", help="读取已完成的阅读报告")
    analyze = commands.add_parser("analyze", help="调用 LumiLeaf 当前模型生成阅读报告")
    for command in (report, analyze):
        command.add_argument("id")
        command.add_argument("--mode", choices=["quick", "full", "deep"], default="quick")
    research = commands.add_parser("research", help="调用 LumiLeaf 研究流程分析指定论文")
    research.add_argument("--paper", required=True, action="append")
    research.add_argument("--question", required=True)
    for command in (analyze, research):
        command.add_argument("--use-model", action="store_true", required=True,
                             help="允许向当前配置的模型发送所选材料，可能产生费用")
    return cli


def main(argv=None, *, root=None):
    if sys.platform == "win32" and getattr(sys, "frozen", False) and sys.stdout is None:
        # Windowed Windows builds may have a redirected standard handle but no Python stream.
        import os
        import ctypes
        import msvcrt
        handle = ctypes.windll.kernel32.GetStdHandle
        handle.restype = ctypes.c_void_p
        if handle(-11):
            sys.stdout = os.fdopen(msvcrt.open_osfhandle(handle(-11), os.O_WRONLY), "w", encoding="utf-8")
        if sys.stdin is None and handle(-10):
            sys.stdin = os.fdopen(msvcrt.open_osfhandle(handle(-10), os.O_RDONLY), "r", encoding="utf-8")
    args = parser().parse_args(argv)
    root = Path(root or DATA_DIR).absolute()
    if args.command == "mcp":
        from lumileaf.mcp_server import serve
        return serve(root, sys.stdin.buffer, sys.stdout.buffer)
    if args.command == "consent":
        from lumileaf.ui.external_access import consent
        return consent(json.loads(sys.stdin.buffer.readline(1024 * 128)), root)
    try:
        if not 1 <= getattr(args, "limit", 1) <= 100 or getattr(args, "offset", 0) < 0:
            raise CommandError("limit 应在 1 至 100 之间，offset 不能小于 0。")
        output = dispatch(args, root)
    except (CommandError, Denied) as exc:
        output = {"error": str(exc)}
    except Exception as exc:
        output = {"error": f"LumiLeaf 操作失败（{type(exc).__name__}），请检查数据、权限或模型配置。"}
    print(json.dumps(output, ensure_ascii=sys.platform == "win32"))
    return int("error" in output)


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    sys.exit(main())
