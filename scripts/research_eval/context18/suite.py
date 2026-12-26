"""Check all eleven rubrics, score verified runs, and compare per-case regressions."""
from collections import Counter
from pathlib import Path

from .evaluate import AGENTS, DIMS, evaluate, freeze, inspect_answer, load, save, sha
from .verify_batch import verify

HERE = Path(__file__).resolve().parent
CASES = HERE / "cases"
IDS = tuple([f"R{i:02}" for i in range(1, 9)] + ["CTX-01", "CTX-05", "CTX-06"])


def require(ok, message):
    if not ok:
        raise ValueError(message)


def check(cases=CASES):
    grading, hashes = freeze(cases)
    require(tuple(grading) == IDS, "11 题不完整或顺序有误")
    docs = load(cases / "corpus.json")["documents"]
    require(len(docs) == len({d["sha256"] for d in docs}) == len({d["file"] for d in docs}) == 18
            and sum(d["pages"] for d in docs) == 901, "资料集不匹配")
    fixtures = load(cases / "rule-fixtures.json")
    require(fixtures["rule_sha256"] == hashes["grader.json"], "回归样例与评分表版本不一致")
    expected = {(key, kind) for key in IDS for kind in ("positive", "negative")}
    coverage = {}
    for key, spec in grading.items():
        require(Counter(rule["dimension"] for rule in spec["checks"]) == {d: 3 for d in DIMS}
                and len(spec["errors"]) >= 2 and spec["reference"], key + " 评分项不完整")
        require(spec["purpose"] in ("apply", "general", "paper_review"), key + " 研究目的无效")
        coverage[key] = dict(mode="research", purpose=spec["purpose"], risks=len(spec["errors"]))
    for sample in fixtures["samples"]:
        key, kind = sample["case_id"], sample["kind"]
        require((key, kind) in expected, "重复或未知样例")
        expected.remove((key, kind))
        result = inspect_answer(sample["text"], grading[key], {})
        hits = [c["id"] for c in result["checks"] if c["hit"]]
        source_hits = result["summary"]["sources"]["hits"]
        require(hits == sample["hits"] and result["alerts"] == sample["alerts"]
                and source_hits == sample["sources"], key + " " + kind + " 命中或风险发生变化")
        if kind == "positive":
            require(len(hits) == 12 and not result["alerts"], key + " 正例误判")
        else:
            require(len(hits) <= 4 and result["alerts"], key + " 反例未被识别")
        coverage[key][kind] = dict(hits=len(hits), alerts=result["alerts"], source_hits=source_hits)
    require(not expected, "缺少正反例")
    return dict(cases=coverage, fingerprints=hashes, checks=len(IDS)*12, samples=len(fixtures["samples"]),
                risks=sum(x["risks"] for x in coverage.values()), model_calls=0)


def delta(report, baseline):
    """A missing measurement is never treated as zero. Only pair like-for-like runs."""
    require(report["fingerprints"] == baseline["fingerprints"], "评分器、题目或语料不同，请用同一版本重新评分")
    def rows(data):
        keyed = {(r["case_id"], r["agent"]): r for r in data["rows"]}
        require(len(keyed) == len(data["rows"]) and set(keyed) == {(c, a) for c in IDS for a in AGENTS},
                "基线或新批次存在未知、重复或漏失题目")
        return keyed
    previous = rows(baseline)
    changes = []
    for key, cur in rows(report).items():
        old = previous[key]
        same = cur.get("model") == old.get("model") and bool(cur.get("model"))
        both = same and cur["status"] == old["status"] == "completed"
        def diff(name):
            if same and all(r.get(name) is not None for r in (cur, old)):
                return round(cur[name]-old[name], 3)
        def hits(row):
            return {c["id"] for c in row["report"]["checks"] if c["hit"]}
        lost, gained = (sorted(hits(old)-hits(cur)), sorted(hits(cur)-hits(old))) if both else ([], [])
        changes.append(dict(case_id=key[0], agent=key[1], comparable=both, same_model=same, previous=old["status"],
                            current=cur["status"], lost=lost, gained=gained,
                            coverage_delta=len(gained)-len(lost) if both else None,
                            seconds_delta=diff("elapsed_s"), calls_delta=diff("model_calls")))
    return changes


def score(root, out, baseline=None, pdfs=None, project=None):
    """Verify source and receipts before admitting a comparison into a baseline."""
    fingerprints = check()["fingerprints"]
    for name in ("questions.jsonl", "corpus.json", "grader.json"):
        require(sha((root/"cases"/name).read_bytes()) == fingerprints[name], name + " 与当前套件不一致")
    validation = verify(root, pdfs, project)
    data = evaluate(CASES, root / "runs")
    errors = validation["errors"][:]
    if not validation["complete"]:
        errors.append("原始回执校验未通过，禁用配对汇总")
        data["paired_ids"] = []
        data["pairs"] = [dict(case_id=k, eligible=False) for k in IDS]
        for side in data["summary"].values():
            side["paired_rates"] = dict.fromkeys(side["paired_rates"])
            side["paired_metrics"] = {}
    for row in data["rows"]:
        if row["status"] != "completed" or not row.get("elapsed_s") or not row.get("model_calls"):
            errors.append(f"{row['case_id']} {row['agent']} {row['status']}，请检查交付与计量")
    data["validation"] = dict(passed=not errors, issues=errors, records=validation["validated_records"],
                              verified=validation["complete"] and all(
                                  r.get("elapsed_s") and r.get("model_calls") and not r.get("issue")
                                  for r in data["rows"]))
    changes = []
    if baseline:
        ref = load(baseline)
        require(ref.get("validation", {}).get("verified"), "基线必须包含全部有效回执和计量")
        if validation["complete"]:
            changes = delta(data, ref)
            data["changes"] = changes
    data["regressions"] = [r for r in changes if not r["same_model"] or
                           (r["previous"] == "completed" and r["current"] != "completed") or
                           (r["comparable"] and r["coverage_delta"] < 0)]
    save(data, out)
    status = "回执和计量完整" if data["validation"]["verified"] else "回执或计量未通过校验，以上仅供排查。"
    lines = ["", "## 回执与差异", "", status]
    lines += ["- " + msg for msg in errors]
    if changes:
        lines += ["", "增量按当前批次减基线计算，耗时及调用变化只展示。", "",
                  "|题号|系统|交付变化|覆盖项变化|耗时差（秒）|调用差|丢失项|新增项|", "|---|---|---|---:|---:|---:|---|---|"]
        for c in changes:
            vals = [c["case_id"], AGENTS[c["agent"]], c["previous"] + " → " + c["current"],
                    c["coverage_delta"], c["seconds_delta"],
                    c["calls_delta"], "、".join(c["lost"]), "、".join(c["gained"])]
            lines.append("|" + "|".join("—" if v is None else str(v) for v in vals) + "|")
    with (out/"report.md").open("a", encoding="utf-8") as fp:
        fp.write("\n".join(lines) + "\n")
    return data
