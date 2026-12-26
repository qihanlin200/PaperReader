"""Run with python -B -m scripts.research_eval.context50 --help."""
import argparse
from pathlib import Path

from . import ANCHORS, CASES, INDEX, check, handbook
from .live import prepare, run
from .score import score, check_examples


def main(argv=None):
    cli = argparse.ArgumentParser(description="Context50 端砚 × GPT 研究能力对照")
    sub = cli.add_subparsers(dest="cmd", required=True)
    verify = sub.add_parser("check", help="离线检查题库，导出题册")
    verify.add_argument("--out", type=Path, default=Path("build/context50/handbook"))
    setup = sub.add_parser("prepare", help="校验 18 篇原文并冻结输入")
    setup.add_argument("folder", type=Path)
    setup.add_argument("--pdfs", type=Path, required=True)
    setup.add_argument("--ids", nargs="+", choices=INDEX, default=list(INDEX))
    setup.add_argument("--model", default="gpt-6.3-astra", help="GPT 侧 Codex 模型")
    live = sub.add_parser("run", help="执行准备好的批次，同一题不会隐式重发")
    live.add_argument("folder", type=Path)
    live.add_argument("--live", action="store_true", required=True, help="真实双端调用，会使用模型额度")
    live.add_argument("--workers", type=int, choices=range(1, 5), default=2)
    live.add_argument("--resume-duanyan", choices=INDEX, help="只查询已发出的端砚会话")
    report = sub.add_parser("score", help="离线评分，可合并匿名评审")
    report.add_argument("folder", type=Path)
    report.add_argument("--review", type=Path)
    report.add_argument("--regrade", action="store_true", help="仅评分规则变化时显式离线复评，仍核对原始题面")
    args = cli.parse_args(argv)
    try:
        counts = check()
        if args.cmd == "check":
            handbook(args.out)
            check_examples(args.out)
            print("题数", len(CASES), "判据", sum(len(c["criteria"]) for c in CASES),
                  "锚点", len(ANCHORS), "难度分布", dict(counts), args.out)
            return 0
        root = args.folder.resolve()
        if args.cmd == "prepare":
            prepare(root, args.pdfs.resolve(), args.ids, args.model)
            print("18 篇 PDF 核验通过，已冻结", len(args.ids), "题，模型请求 0")
            return 0
        ok = True
        if args.cmd == "run":
            ok = run(root, args.workers, args.resume_duanyan)
        result = score(root, getattr(args, "review", None), getattr(args, "regrade", False))
        name = "reviewed" if getattr(args, "review", None) else "report"
        print("配对", result["paired"], "/", result["total"], root/"reports"/(name+".md"))
        return int(not ok or result["paired"] != result["total"])
    except (ValueError, KeyError, TypeError, RuntimeError, OSError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
