"""Versioned, content-free evaluation reports and a reversible offline baseline."""
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from paperreader.research_agent.storage import atomic_write, content_id
from .metrics import compare, summarize


def revision():
    root = Path(__file__).resolve().parents[2]
    files = [p for folder in ("paperreader/research_agent", "scripts/research_eval")
             for p in (root / folder).rglob("*.py") if "bundled_skills" not in p.parts]
    files.append(root / "paperreader/services/retrieval.py")
    return content_id([(p.relative_to(root).as_posix(), content_id(p.read_text(encoding="utf-8")))
                       for p in sorted(files)])


def make_report(rows, strategy, prices=None, baseline=None):
    rows = list(rows)
    groups = {}
    for row in rows:
        name = "/".join([row["split"], row["cache"]]) if row["mode"] == "fixture" else row["mode"]
        groups.setdefault(name, []).append(row)
    report = dict(schema=1, strategy=strategy, revision=revision(), prices=prices,
                  created=datetime.now(timezone.utc).isoformat(), rows=rows,
                  groups={name: summarize(group) for name, group in groups.items()})
    if baseline:
        report["baseline"] = content_id(baseline)
        report["differences"] = compare(baseline, report)
    report["passed"] = bool(rows) and not any(r["issues"] for r in rows) and not any(
        d["regressions"] for d in report.get("differences", []))
    return report


def markdown(report):
    lines = ["# PaperReader 持续评测", "",
             f"**{'通过' if report['passed'] else '未通过'}**　策略 `{report['strategy']}`　代码 `{report['revision'][:12]}`",
             "", "固定响应只验证程序行为。回放次数代表模拟请求，离线耗时不能用于预测线上交付时间。"
             if report["strategy"] != "history" else
             "历史记录按原始用量统计。选材回放只重建输入，不调用模型。轨迹跨度仅供参考。", "",
             "| 分组 | 样本 | 未通过 | 调用中位数 | 耗时中位数 ms | P90 ms | 正式完成率 |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    def show(value):
        return "—" if value is None else str(value)
    for name, group in report["groups"].items():
        metrics = group["distributions"]
        elapsed = metrics["elapsed_ms"]
        lines.append(f"| {name} | {group['samples']} | {group['failed']} | {show(metrics['calls']['median'])} | "
                     f"{show(elapsed['median'])} | {show(elapsed['p90'])} | {show(group['completion_rate'])} |")
    lines.extend(["", "预期拒绝也计入尝试总数。是否通过按各题预设结果判断。缺失值以 — 表示。"])
    if report["strategy"] != "history":
        lines.extend(["", "## 各场景的模拟请求次数", "", "| 场景 | 样本 | 中位数 | 最大值 | 未通过 |",
                      "|---|---:|---:|---:|---:|"])
        cases = {}
        for row in report["rows"]:
            cases.setdefault(row["key"].split("/")[0], []).append(row)
        for name, samples in cases.items():
            stats = summarize(samples)
            calls = stats["distributions"]["calls"]
            lines.append(f"| {name} | {len(samples)} | {show(calls['median'])} | {show(calls['worst'])} | {stats['failed']} |")
    if report.get("incompatible"):
        lines.extend(["", "对照条件不一致，已保留本次记录，未做差值比较。"])
    if "differences" in report:
        changes = report["differences"]
        delta = sum(d["delta"].get("calls", 0) for d in changes)
        counted = [d for d in changes if "calls" in d["delta"]]
        change = f"调用总数变化 {delta:+}" if len(counted) == len(changes) else "调用记录不全"
        lines.extend(["", "## 相对基线", "", f"配对 {len(changes)} 次，{change}。"])
        for item in changes:
            if item["regressions"]:
                lines.append(f"- {item['key']} 退化项为 {', '.join(item['regressions'])}")
    lines.extend(["", "## 逐次结果", "", "| 样本 | 状态 | 调用 | 耗时 ms | 必答覆盖 | 检查 |",
                  "|---|---|---:|---:|---:|---|"])
    details = []
    for r in report["rows"]:
        lines.append(f"| {r['key']} | {r['status']} | {show(r.get('calls'))} | {show(r.get('elapsed_ms'))} | "
                     f"{show(r.get('goal_coverage'))} | {', '.join(r['issues']) or '通过'} |")
        if r["mode"] == "history":
            details.extend(["", f"轨迹跨度 {show(r['trace_span_ms'])} ms，输入 {show(r['prompt_tokens'])} Token，"
                          f"输出 {show(r['completion_tokens'])} Token，预计费用 {show(r['estimated_cost'])}。", ""])
            if "reader_score" in r:
                details.append(f"人工评分 {r['reader_score']}，有分歧的维度数 {r['disagreements']}。")
        if r["mode"] == "selection" and "sent" in r:
            details.extend(["", f"**{r['key']}**　候选 {r['candidates']} 段。目标 {r['required_refs']}，原请求完整匹配 "
                          f"{show(r['historical_matches'])}，本次未送入 {r['missing']}，输入 {r['input_bytes']} 字节。", ""])
    return "\n".join(lines + details) + "\n"


def save_report(root, report):
    folder = root / (datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:8])
    folder.mkdir(parents=True)
    atomic_write(folder / "report.json", json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    atomic_write(folder / "report.md", markdown(report))
    return folder


def read_report(path):
    return json.loads((path / "report.json" if path.is_dir() else path).read_text(encoding="utf-8"))


def baseline_stack(root):
    path = root / "baselines.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def selected(root, stack):
    if stack:
        item = stack[-1]
        report = read_report(root / item["folder"])
        if item["hash"] != content_id(report):
            raise ValueError("已选基线内容发生变化")
        return report


def change_baseline(root, folder=None):
    """Only evaluation defaults change. Never rewrite a report or a live research policy."""
    stack = baseline_stack(root)
    if folder is None:
        if len(stack) < 2:
            raise ValueError("没有可回退的前一版基线")
        stack.pop()
        selected(root, stack)
    else:
        if folder.resolve().parent != root.resolve():
            raise ValueError("基线必须来自同一评测目录")
        report = read_report(folder)
        if report.get("strategy") not in ("merged", "separate") or not report["passed"]:
            raise ValueError("仅允许选用通过的离线样例报告")
        from .fixtures import CASES
        rows = report["rows"]
        required = {f"{case}/{order}/{cache}/{i}" for case in CASES for order in ("normal", "reverse")
                    for cache in ("cold", "warm") for i in (1, 2, 3)}
        if not required <= {r["key"] for r in rows} or any(r["issues"] for r in rows):
            raise ValueError("基线需要全量开发题和留出题，冷、热缓存各至少三轮")
        previous = selected(root, stack)
        if previous and any(d["regressions"] for d in compare(previous, report)):
            raise ValueError("发现逐题退化，保持原基线")
        stack.append(dict(folder=folder.name, hash=content_id(report)))
    atomic_write(root / "baselines.json", json.dumps(stack, indent=2))
    return stack[-1]["folder"]
