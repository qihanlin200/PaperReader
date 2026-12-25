#!/usr/bin/env python3
"""Offline, reproducible pairwise evaluation of reader-facing reports."""
import argparse
import csv
import hashlib
import html
import json
import math
from pathlib import Path
import re
import statistics
import sys

if __package__:
    from .review_match import DIMS, matched, segment
else:
    from review_match import DIMS, matched, segment

AGENTS = {"paperreader": "PaperReader", "duanyan": "端砚"}
STATUS = {"completed": "完整交付", "partial": "部分交付", "withheld": "未发布",
          "failed": "失败", "missing": "无记录", "invalid": "记录不一致"}
DELIVERED = {"completed", "partial"}
METRICS = ["elapsed_s", "model_calls", "input_tokens", "output_tokens"]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def keyed(rows):
    results = {}
    for row in rows:
        k = row["case_id"]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", k) or k in results:
            raise ValueError("题号重复或非法")
        results[k] = row
    if not results:
        raise ValueError("题单为空")
    return results


def freeze(cases):
    inputs = [cases / name for name in ("questions.jsonl", "grader.json", "corpus.json")]
    questions = keyed(json.loads(line) for line in inputs[0].read_text(encoding="utf-8").splitlines() if line.strip())
    locked, corpus = load(inputs[1]), load(inputs[2])
    if locked.get("question_sha256") != sha(inputs[0].read_bytes()):
        raise ValueError("实际题单内容与评分表的 SHA-256 不符")
    if (not corpus.get("corpus_id") or locked.get("corpus_id") != corpus["corpus_id"]
            or locked.get("page_base") != 1 or corpus.get("page_base") != 1):
        raise ValueError("资料集或 PDF 页码口径不一致")
    grading = keyed(locked["cases"])
    documents = {r["file"]: r["pages"] for r in corpus["documents"]}
    anchors = [rule for rubric in grading.values() for rule in rubric["checks"] if rule.get("sources")]
    if questions.keys() != grading.keys():
        raise ValueError("题目和评分表未一一对应")
    for key, rubric in grading.items():
        rubric["question"] = questions[key]["question"]
        rubric["source_rules"] = anchors
        if not rubric["question"] or {r["dimension"] for r in rubric["checks"]} != set(DIMS):
            raise ValueError(key + " 问题为空或评分维度不完整")
        ids = set()
        for rule in rubric["checks"] + rubric.get("errors", []):
            if rule["id"] in ids or not rule["label"] or not isinstance(rule["all"], list) or not rule["all"]:
                raise ValueError(key + " 评分项名称或条件无效")
            ids.add(rule["id"])
            if rule.get("scope", "local") not in ("local", "document"):
                raise ValueError(key + " 匹配范围无效")
            for pattern in rule["all"] + rule.get("exclude", []):
                if re.search(pattern, "", flags=re.I):
                    raise ValueError(key + " 评分项可以匹配空串")
            for src in rule.get("sources", []):
                if src["file"] not in documents or not src["pages"] or any(
                        type(n) is not int or not 1 <= n <= documents[src["file"]] for n in src["pages"]):
                    raise ValueError(key + " 标注来源不在材料范围内")
    inputs.extend([Path(__file__), Path(__file__).with_name("review_match.py")])
    return grading, {p.name: sha(p.read_bytes()) for p in inputs}


def count(flags):
    flags = list(flags)
    return dict(hits=sum(flags), total=len(flags),
                rate=round(sum(flags) / len(flags), 4) if flags else None)


def inspect_answer(text, rubric, citations):
    blocks = segment(text, rubric.get("source_rules", rubric["checks"]), citations)
    checks = [matched(rule, blocks) for rule in rubric["checks"]]
    risks = [matched(rule, blocks) for rule in rubric.get("errors", [])]
    summary = {dim: count(c["hit"] for c in checks if c["dimension"] == dim) for dim in DIMS}
    summary["coverage"] = count(c["hit"] for c in checks)
    summary["sources"] = count(c["source_hit"] for c in checks if c["expected"])
    return dict(sha256=sha(text.encode()), chars=len(text), summary=summary, checks=checks,
                risks=risks, alerts=[r["id"] for r in risks if r["hit"]])


def read_body(folder, name):
    if not name or not isinstance(name, str):
        raise ValueError("缺少正文文件名")
    target = (folder / name).resolve()
    if folder.resolve() not in target.parents or not target.is_file() or target.stat().st_size > 16_000_000:
        raise ValueError("正文路径越界、缺失或超过 16 MB")
    text = target.read_bytes().decode("utf-8")
    if not text.strip():
        raise ValueError("正文为空")
    return text


def observe(rubric, agent, runs):
    case = rubric["case_id"]
    folder = runs / case / agent
    path = folder / "result.json"
    basic = dict(case_id=case, agent=agent)
    if runs.resolve() not in path.resolve().parents:
        return dict(basic, status="invalid", issue="记录指向运行目录外")
    if not path.is_file():
        return dict(basic, status="missing", issue="找不到 result.json")
    try:
        result = load(path)
        if (result["case_id"] != case or result["agent"] != agent or result["question"] != rubric["question"]):
            raise ValueError("题号、系统或实际问题不一致")
        if result["status"] not in ("completed", "partial", "withheld", "failed"):
            raise ValueError("未知的交付状态")
        row = dict(basic, status=result["status"], model=result.get("model"), receipt_sha256=sha(path.read_bytes()))
        for field in METRICS:
            value = result.get(field)
            if value is not None and (type(value) not in (float, int) or value < 0 or not math.isfinite(value)
                                      or (field != "elapsed_s" and type(value) is not int)):
                raise ValueError("计量项无效 " + field)
            row[field] = value
        delivered = row["status"] in DELIVERED
        if not delivered and result.get("report_file"):
            raise ValueError("未交付记录不能包含正式报告")
        body_kind = "report" if delivered else "draft"
        name = result.get(body_kind + "_file")
        if delivered or name:
            text = read_body(folder, name)
            row[body_kind] = inspect_answer(text, rubric, result.get("citations") or {})
            row["body_file"] = str(Path(case, agent, name))
        return row
    except (ValueError, KeyError, TypeError, OSError, AttributeError) as exc:
        return dict(basic, status="invalid", issue=str(exc)[:180])


def time_summary(rows):
    result = {}
    for k in METRICS:
        values = [r[k] for r in rows if r.get(k) is not None]
        result[k] = dict(n=len(values), total=sum(values) if values and len(values) == len(rows) else None,
                         median=statistics.median(values) if values else None)
    return result


def existing_metrics(rows, project, ratings):
    """Optional PaperReader aggregate and hash-bound double reader evaluation."""
    if not project:
        if ratings:
            raise ValueError("--ratings 需要 --paperreader-root")
        return {}
    if not (project / "scripts" / "research_eval" / "metrics.py").is_file():
        raise ValueError("指定目录中没有 scripts/research_eval")
    sys.path.insert(0, str(project.resolve()))
    from scripts.research_eval.metrics import summarize
    from scripts.research_eval.history import reader_scores

    pending = load(ratings) if ratings else {}
    result = {}
    for agent in AGENTS:
        compatible = []
        for r in rows:
            if r["agent"] != agent:
                continue
            answer = r.get("report")
            key = r["case_id"] + "/" + agent
            if answer and key in pending:
                scores = reader_scores(answer["sha256"], pending.pop(key))
                if not scores:
                    raise ValueError("双人评分不完整")
                r["human"] = scores
            compatible.append(dict(mode="benchmark", status={"completed": "已完成", "partial": "部分完成"}.get(
                r["status"], STATUS[r["status"]]), issues=[r["issue"]] if "issue" in r else [],
                elapsed_ms=round(1000 * r["elapsed_s"]) if r.get("elapsed_s") is not None else None,
                calls=r.get("model_calls"), prompt_tokens=r.get("input_tokens"), completion_tokens=r.get("output_tokens"),
                reader_score=r.get("human", {}).get("reader_score"),
                content_coverage=answer["summary"]["coverage"]["rate"] if answer else None))
        result[agent] = summarize(compatible)
    if pending:
        raise ValueError("评分记录与正式报告未一一对应")
    return result


def evaluate(cases, runs, project=None, ratings=None):
    grading, fingerprints = freeze(cases)
    rows = [observe(rubric, agent, runs) for rubric in grading.values() for agent in AGENTS]
    stats = existing_metrics(rows, project, ratings)
    pairs = []
    for case in grading:
        first, second = [r for r in rows if r["case_id"] == case]
        eligible = first["status"] == second["status"] == "completed"
        pair = dict(case_id=case, eligible=eligible, only={}, shared_misses=[])
        if eligible:
            hits = [{c["id"] for c in row["report"]["checks"] if c["hit"]} for row in (first, second)]
            pair["only"] = {first["agent"]: sorted(hits[0] - hits[1]), second["agent"]: sorted(hits[1] - hits[0])}
            pair["shared_misses"] = sorted({c["id"] for c in grading[case]["checks"]} - hits[0] - hits[1])
        pairs.append(pair)
    paired_ids = [p["case_id"] for p in pairs if p["eligible"]]
    summary = {}
    for agent in AGENTS:
        side = [r for r in rows if r["agent"] == agent]
        paired = [r for r in side if r["case_id"] in paired_ids]
        scores = {}
        for k in [*DIMS, "coverage", "sources"]:
            values = [r["report"]["summary"][k]["rate"] for r in paired]
            scores[k] = round(statistics.mean(values), 4) if values and None not in values else None
        summary[agent] = dict(completed=count(r["status"] == "completed" for r in side),
                              all_metrics=time_summary(side), paired_metrics=time_summary(paired),
                              paired_rates=scores)
    for case in paired_ids:
        pair = [r.get("human", {}) for r in rows if r["case_id"] == case]
        if pair[0] and pair[1] and pair[0]["rating_schema"] != pair[1]["rating_schema"]:
            raise ValueError("双方人工评分维度不一致")
    return dict(schema=1, fingerprints=fingerprints, rows=rows, summary=summary, pairs=pairs,
                paired_ids=paired_ids, paperreader_metrics=stats,
                questions={k: r["question"] for k, r in grading.items()})


def fraction(counter):
    return f'{counter["hits"]}/{counter["total"]}' if counter["total"] else "—"


def display(n):
    if n is None:
        return "—"
    return f"{n:,.2f}" if type(n) is float else f"{n:,}"


def cell(s):
    return html.escape(str(s)).replace("|", "&#124;").replace("\n", " ").replace("\x60", "ˋ")


def markdown(data):
    paired = "、".join(data["paired_ids"]) or "无"
    lines = ["# 研究报告自动评测", "",
             "本轮比对 " + str(len(data["pairs"])) + " 道问题。双方都完整交付的题目有 " + paired + "。"
             "按题分开看正式结果和草稿。每项等权，表内分数为命中的标注数 / 该维度标注数。",
             "", "## 实际交付与运行代价", "",
             "| 系统 | 完整交付 | 全部尝试累计秒 | 调用 | 输入 token | 输出 token | 配对题平均覆盖 | 配对题平均出处对应 |",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for agent, label in AGENTS.items():
        s = data["summary"][agent]
        metrics = [display(s["all_metrics"][k]["total"]) for k in METRICS]
        rates = [s["paired_rates"][k] for k in ("coverage", "sources")]
        values = [f"{rate:.1%}" if rate is not None else "—" for rate in rates]
        lines.append("| " + " | ".join([label, fraction(s["completed"]), *metrics, *values]) + " |")
    lines.extend(["", "累计项包括失败尝试，任一用量缺失时该项显示 —。每题耗时可重叠，累计秒不能代表整组墙钟时长。"
                  "配对平均按题等权，仅计双方都完整交付的题。模型上报的缓存、调用与 token 口径可能不同。", "",
                  "| 题号 | 系统 | 交付 | 模型 | 秒 | 调用 | 输入 token | 输出 token |",
                  "|---|---|---|---|---:|---:|---:|---:|"])
    for r in data["rows"]:
        row = [r["case_id"], AGENTS[r["agent"]], STATUS[r["status"]], cell(r.get("model") or "—"),
               *[display(r.get(k)) for k in METRICS]]
        lines.append("| " + " | ".join(row) + " |")
    for kind, title in (("report", "正式报告"), ("draft", "未发布草稿诊断")):
        selected = [r for r in data["rows"] if kind in r]
        if not selected:
            continue
        lines.extend(["", "## " + title, "",
                      "| 题号 | 系统 | 交付 | " + " | ".join(DIMS.values()) + " | 合计 | 出处对应 | 待核疑点 |",
                      "|---|---|---|---:|---:|---:|---:|---:|---:|---|"])
        for r in selected:
            s = r[kind]["summary"]
            row = [r["case_id"], AGENTS[r["agent"]], STATUS[r["status"]],
                   *[fraction(s[k]) for k in [*DIMS, "coverage", "sources"]], "、".join(r[kind]["alerts"]) or "—"]
            lines.append("| " + " | ".join(row) + " |")
    lines.extend(["", "自动覆盖只说明评分条件的文字命中。出处对应要求内容命中且局部有指定论文和 PDF 页码。"
                  "同义改写、表格跨行、否定语气、多个事实同段等可能导致误差。需结合报告原文和评阅意见判断方案是否可实施。"
                  "待核疑点独立列出，不自动扣分。", "", "## 逐题对照"])
    for pair in data["pairs"]:
        case = pair["case_id"]
        lines.extend(["", "### " + case, "", cell(data["questions"][case]), ""])
        if pair["eligible"]:
            for agent in AGENTS:
                lines.append("- 仅 " + AGENTS[agent] + " 自动命中 " + ("、".join(pair["only"][agent]) or "无"))
            lines.append("- 双方均未自动命中 " + ("、".join(pair["shared_misses"]) or "无"))
        else:
            lines.append("双方未同时完整交付，本题不进入配对平均。")
        for r in data["rows"]:
            if r["case_id"] != case:
                continue
            a = r.get("report") or r.get("draft")
            lines.extend(["", "#### " + AGENTS[r["agent"]] + " · " +
                          ("仅诊断草稿" if "draft" in r else STATUS[r["status"]]), ""])
            if not a:
                lines.append(cell(r.get("issue", "无可检查正文。")))
                continue
            if r.get("human"):
                h = r["human"]
                lines.append(f'双人归一评分 {h["reader_score"]:.1%}，有分歧的维度数为 {h["disagreements"]}。')
            missed = [c["id"] + " " + c["label"] for c in a["checks"] if not c["hit"]]
            cite_miss = [c["id"] for c in a["checks"] if c["hit"] and c["source_hit"] is False]
            risks = [c["label"] for c in a["risks"] if c["hit"]]
            lines.extend(["- 未自动命中项　" + cell("、".join(missed) or "无"),
                          "- 命中内容但未对上指定出处　" + cell("、".join(cite_miss) or "无"),
                          "- 需人工核对　" + cell("、".join(risks) or "无"),
                          "- 追溯文件　" + cell(r["body_file"]) + "，SHA-256 前 12 位 " + a["sha256"][:12]])
    lines.extend(["", "详见 [逐项证据](checks.csv) 和 [机器可读结果](report.json)。"
                  "逐项证据列出正文行号和规范化后的文本。复核原句请直接查看原报告。"])
    return "\n".join(lines) + "\n"


def safe_csv(value):
    s = str(value)
    return "'" + s if s.lstrip().startswith(("=", "+", "-", "@")) else s


def save(data, out):
    out.mkdir(parents=True, exist_ok=True)
    with (out / "checks.csv").open("w", encoding="utf-8-sig", newline="") as file:
        csvout = csv.writer(file)
        csvout.writerow("题号 系统 状态 类型 项目 维度 规则 命中 出处对应 预期文档与PDF页 识别出处 起始行 规范化片段".split())
        for r in data["rows"]:
            a = r.get("report") or r.get("draft")
            if not a:
                continue
            for rule in [*a["checks"], *a["risks"]]:
                refs = sorted({ref["file"] + "#" + str(ref["page"]) for b in rule["evidence"] for ref in b["refs"]})
                expected = [ref["file"] + "#" + str(ref["page"]) for ref in rule["expected"]]
                values = (r["case_id"], r["agent"], r["status"], "report" if "report" in r else "draft",
                          rule["id"], rule["dimension"], rule["label"], int(rule["hit"]),
                          "" if rule["source_hit"] is None else int(rule["source_hit"]),
                          " / ".join(expected), " / ".join(refs),
                          " / ".join(str(b["line"]) for b in rule["evidence"]),
                          " / ".join(b["normalized"] for b in rule["evidence"]))
                csvout.writerow(map(safe_csv, values))
    (out / "report.md").write_text(markdown(data), encoding="utf-8")
    (out / "report.json").write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                                     encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=Path("cases"))
    parser.add_argument("--runs", type=Path, default=Path("runs"))
    parser.add_argument("--out", type=Path, default=Path("reports/automatic"))
    parser.add_argument("--paperreader-root", type=Path, help="可选。可信的 PaperReader 项目根目录，复用统计与双人评分接口")
    parser.add_argument("--ratings", type=Path, help="可选。按题号/系统编号提供两份外部评分")
    parser.add_argument("--require-complete", action="store_true", help="任何结果未完整交付时也返回 1")
    args = parser.parse_args()
    try:
        data = evaluate(args.cases, args.runs, args.paperreader_root, args.ratings)
        save(data, args.out)
    except (ValueError, TypeError, KeyError, AttributeError, OSError, re.error, ImportError) as exc:
        parser.error(str(exc))
    for row in data["rows"]:
        print(row["case_id"], row["agent"], row["status"], row.get("issue", ""))
    print("配对完整交付", len(data["paired_ids"]), "/", len(data["pairs"]), "报告", args.out / "report.md")
    return int(any(r.get("issue") or (args.require_complete and r["status"] != "completed") for r in data["rows"]))


if __name__ == "__main__":
    sys.exit(main())
