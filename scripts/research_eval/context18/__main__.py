"""python -m scripts.research_eval.context18 check | score | run | intent | intent-score"""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import shutil

from .evaluate import load, sha
from .suite import HERE, CASES, check, score, require


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def stage(root, pdfs):
    """Stage a new isolated run. A previously started directory is never overwritten."""
    check()
    docs = load(CASES/"corpus.json")["documents"]
    for doc in docs:
        name = doc["file"]
        require(Path(name).name == name and sha((pdfs/name).read_bytes()) == doc["sha256"],
                "PDF 文件或版本不符 " + name)
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    shutil.copytree(CASES, root/"cases")
    shutil.copyfile(CASES/"corpus.json", root/"corpus.json")
    write(root/"verification/execution-manifest.json", docs)
    (root/"tools").mkdir()
    for name in ("evaluate.py", "review_match.py", "verify_batch.py", "run_live.py", "batch.py"):
        shutil.copyfile(HERE/name, root/"tools"/name)
    files = {str(f.relative_to(root)): sha(f.read_bytes()) for f in sorted(root.rglob("*")) if f.is_file()}
    write(root/"verification/frozen.json", dict(at=datetime.now().astimezone().isoformat(), hashes=files))


def main(argv=None):
    cli = argparse.ArgumentParser(description="上下文自进化评测，默认只做离线核验。")
    sub = cli.add_subparsers(dest="command", required=True)
    smoke = sub.add_parser("check", help="检查 11 题和正反样例")
    smoke.add_argument("--out", type=Path, default=Path("build/research-eval/context18/check.json"))
    for command, help_text in (("score", "核验并评分现有记录"), ("run", "准备新批次，显式授权后运行两端"),
                               ("intent", "仅评测 LumiLeaf 自动分流"), ("intent-score", "离线复评自动分流")):
        live = command in ("run", "intent")
        task = sub.add_parser(command, help=help_text)
        task.add_argument("folder", type=Path)
        if command in ("run", "score"):
            task.add_argument("--baseline", type=Path, help="同一评分版本的完整 report.json")
        task.add_argument("--pdfs", type=Path, required=live)
        if live:
            task.add_argument("--live", action="store_true", help="实际请求 11 题，产生模型用量")
            task.add_argument("--workers", type=int, choices=range(1, 6), default=4)
        else:
            task.add_argument("--out", type=Path)
    args = cli.parse_args(argv)
    try:
        if args.command == "check":
            results = check()
            write(args.out, results)
            print("11 题", results["checks"], "项", results["risks"], "条风险规则，22 个样例通过，模型调用 0")
            return 0
        root = args.folder.resolve()
        project = None
        rc = 0
        if args.command in ("run", "intent"):
            project = HERE.parents[2]
            pdfs = args.pdfs.resolve()
            if getattr(args, "baseline", None):
                baseline = load(args.baseline)
                require(baseline.get("validation", {}).get("verified")
                        and check()["fingerprints"] == baseline["fingerprints"], "基线不匹配")
            stage(root, pdfs)
            if not args.live:
                print("材料核验通过，离线预演已完成。实跑请使用新目录和 --live。")
                return 0
            env = dict(os.environ, LUMILEAF_PROJECT=str(project), LUMILEAF_CONTEXT_PDFS=str(pdfs))
            cmd = [sys.executable, "-Bu", str(root/"tools/batch.py"), "--live", "--workers", str(args.workers)]
            if args.command == "intent":
                cmd.append("--intent")
            rc = subprocess.call(cmd, cwd=root, env=env)
            if not (root/"verification/start.json").is_file():
                return rc or 1
        if args.command in ("intent", "intent-score"):
            from .intent_eval import score_intent
            out = getattr(args, "out", None) or root/"reports/intent"
            result = score_intent(root, out, args.pdfs)
            print("研究模式", result["mode_hits"], "/11，目的", result["purpose_hits"],
                  "/11，同时正确", result["joint_hits"], "/11", out/"report.md")
            return int(bool(rc or result["joint_hits"] != 11))
        out = getattr(args, "out", None) or root/"reports/continuous"
        result = score(root, out, args.baseline, args.pdfs, project)
        print("配对完整交付", len(result["paired_ids"]), "/11，核验记录", result["validation"]["records"],
              "，交付或计量等异常", len(result["validation"]["issues"]),
              "，退化或不可比较", len(result["regressions"]), out/"report.md")
        return int(bool(rc or not result["validation"]["passed"] or result["regressions"]))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
