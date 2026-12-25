"""Run with python -m scripts.research_eval from the repository root."""
import argparse
import json
import math
from pathlib import Path

from .fixtures import samples
from .history import history_samples, load_run
from .report import baseline_stack, change_baseline, make_report, read_report, save_report, selected


def labels(values):
    result = {}
    for value in values:
        task, refs = value.split("=")
        key = int(task)
        if key in result:
            raise ValueError("同一任务请合并为一组标注")
        result[key] = sorted(set(int(n) for n in refs.split(",")))
    return result


def main(argv=None):
    cli = argparse.ArgumentParser(description="PaperReader 本地持续评测，无网络和真实模型请求。")
    cli.add_argument("--out", type=Path, default=Path("build/research-eval"))
    commands = cli.add_subparsers(dest="action", required=True)
    suite = commands.add_parser("suite", help="运行固定题和反例，包含 18 篇论文的 11 道评分回归题")
    suite.add_argument("--strategy", choices=("merged", "separate"), help="默认沿用当前离线基线策略，否则 merged")
    suite.add_argument("--repeat", type=int, default=3)
    history = commands.add_parser("history", help="只读历史记录，按需重放选材")
    history.add_argument("archive", type=Path)
    history.add_argument("--run", required=True)
    history.add_argument("--target", action="append", default=[], metavar="TASK=E1,E2",
                         help="从 1 起的任务和证据序号，例如 3=145,154")
    history.add_argument("--prices", nargs=2, type=float, metavar=("INPUT", "OUTPUT"),
                         help="同币种每百万输入、输出 Token 的价格")
    history.add_argument("--rubric", type=Path, help="可选本地 JSON 评分标注")
    history.add_argument("--ratings", type=Path, help="可选两份独立人工评分")
    for sub in (suite, history):
        sub.add_argument("--baseline", type=Path, help="与同组报告逐样例对照")
    commands.add_parser("accept", help="将报告选为离线评测基线").add_argument("folder", type=Path)
    commands.add_parser("rollback", help="退回上一个离线评测基线")
    args = cli.parse_args(argv)
    root = args.out
    try:
        if args.action in ("accept", "rollback"):
            print("当前离线基线", change_baseline(root, getattr(args, "folder", None)))
            return 0
        prices = getattr(args, "prices", None)
        baseline = read_report(args.baseline) if args.baseline else None
        if args.action == "suite":
            if not 1 <= args.repeat <= 100:
                cli.error("重复次数须为 1 到 100")
            from .context18.suite import check
            context_checks = check()
            active = selected(root, baseline_stack(root))
            strategy = args.strategy or (active["strategy"] if active else "merged")
            if baseline is None:
                baseline = active
            rows = samples(strategy, args.repeat)
        else:
            if prices and not all(math.isfinite(x) and x >= 0 for x in prices):
                cli.error("价格须为非负有限数")
            strategy = "history"
            rubric = json.loads(args.rubric.read_text(encoding="utf-8")) if args.rubric else {}
            ratings = json.loads(args.ratings.read_text(encoding="utf-8")) if args.ratings else None
            if args.ratings and (not isinstance(ratings, dict) or not ratings):
                cli.error("评分文件格式不正确")
            rows = history_samples(load_run(args.archive, args.run), labels(args.target), prices, rubric, ratings)
        rows = list(rows)
        try:
            report = make_report(rows, strategy, prices, baseline)
        except ValueError as exc:
            if baseline is None:
                raise
            report = make_report(rows, strategy, prices)
            report.update(passed=False, incompatible=True)
            folder = save_report(root, report)
            cli.error(f"{exc}。本次记录保存在 {folder}")
        folder = save_report(root, report)
        if args.action == "suite":
            (folder / "context18.json").write_text(
                json.dumps(context_checks, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print("上下文自进化评分回归通过", len(context_checks["cases"]), "题",
                  context_checks["samples"], "个样例，模型调用 0")
        print("通过" if report["passed"] else "未通过", len(report["rows"]), "条记录", folder)
        return 0 if report["passed"] else 1
    except (ValueError, OSError, KeyError, TypeError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
