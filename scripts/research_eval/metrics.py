"""Deterministic observations. Missing telemetry is unknown, never free or instantaneous."""
from collections import Counter
from datetime import datetime
from math import ceil
import re
from statistics import median

from lumileaf.research_agent.evidence_context import citations, level
from lumileaf.research_agent.storage import content_id
from lumileaf.research_agent.operations import CITATION
from lumileaf.research_agent.revisions import split_blocks


def ratio(n, d):
    return round(n / d, 4) if d else None


def _trace_time(run):
    trace = run.get("trace", [])
    if len(trace) >= 2:
        try:
            start, stop = (datetime.fromisoformat(trace[i][0]) for i in (0, -1))
            if stop >= start:
                return int((stop - start).total_seconds() * 1000)
        except (TypeError, ValueError, IndexError, KeyError):
            pass
    return None


def performance(run, prices=None):
    state = run.get("workflow", {})
    timing = state.get("timing", {})
    requests = timing.get("requests", [])
    usage = state.get("usage", {}).get("model_calls")
    before = run.get("usage_before", {}).get("model_calls", 0)
    # Allowance is cumulative on resume. Timings and provider receipts are per attempt.
    calls = max(0, usage - before) if usage is not None else len(requests) or None
    receipts = ([r["usage"] for r in requests] if requests and all("usage" in r for r in requests)
                else list(run.get("trace_usage", {}).values()))

    def total(key):
        if calls is not None and len(receipts) == calls and all(
                type(r.get(key)) is int and r[key] >= 0 for r in receipts):
            return sum(r[key] for r in receipts)
        return None

    incoming, outgoing = total("prompt_tokens"), total("completion_tokens")
    cost = None
    if prices and incoming is not None and outgoing is not None:
        cost = round((incoming * prices[0] + outgoing * prices[1]) / 1_000_000, 8)
    cache = timing.get("page_cache", {})
    elapsed = timing.get("elapsed_ms")
    return dict(calls=calls, elapsed_ms=elapsed, trace_span_ms=_trace_time(run),
                stages_ms=timing.get("stages", {}), provider_ms=sum(
                    r["elapsed_ms"] for r in requests) if requests else None,
                first_chunk_ms=min((r["start_ms"] + r["first_ms"] for r in requests
                                    if r.get("first_ms") is not None), default=None),
                prompt_tokens=incoming, completion_tokens=outgoing, estimated_cost=cost,
                receipts=sum(bool(r) for r in receipts), cache_hits=cache.get("hits"), lookups=cache.get("lookups"),
                cache_rate=ratio(cache.get("hits", 0), cache.get("lookups")),
                supplements=state.get("supplement_count", 0), revisions=state.get("revision_count", 0))


def contains(text, words):
    """A numeric label must not match an E number, a longer number or a decimal fragment."""
    text = CITATION.sub("", text)
    for word in words:
        if re.fullmatch(r"-?\d+(?:\.\d+)?", word):
            if not re.search(r"(?<![\d.])" + re.escape(word) + r"(?!\d|\.\d)", text):
                return False
        elif word not in text:
            return False
    return True


def fact_checks(answer, evidence, facts):
    """A labelled observation, its condition and its source must occur in the same paragraph."""
    blocks = split_blocks(answer)
    present = correct = conditional = retained = wrong_source = 0
    for fact in facts:
        matches = [block for block in blocks if contains(block, fact["terms"])]
        refs = {i for i, e in enumerate(evidence, 1) if e.get("id") == fact["source"]
                and level(e) == "原文" and ("page" not in fact or e.get("page") == fact["page"] - 1)}
        attributed = [b for b in matches if refs.intersection(citations(b))]
        present += bool(matches)
        correct += bool(attributed)
        wrong_source += bool(matches and not attributed)
        if fact.get("conditions"):
            conditional += 1
            retained += any(contains(b, fact["conditions"]) for b in attributed)
    return dict(fact_match=ratio(present, len(facts)), attribution=ratio(correct, len(facts)),
                wrong_source=wrong_source, condition_retention=ratio(retained, conditional))


def quality(run, rubric=None):
    """Use the published answer, not private drafts or a model's opinion about its own work."""
    state = run.get("workflow", {})
    status = run.get("status", "未知")
    pub = state.get("publication") or {}
    delivered = status in ("已完成", "部分完成")
    answer = run.get("answer", "") if delivered else ""
    evidence = run.get("evidence", [])
    refs = citations(answer)
    approved = set(pub.get("cited", []))
    originals = {i for i, e in enumerate(evidence, 1) if level(e) == "原文"}
    checks = (state.get("final_reviews") or [{}])[-1].get("checks", [])
    goals = {g["id"] for g in state.get("requirements", [])}
    goals.update(q["id"] for q in state.get("questions", []) if q.get("required"))
    met = ({c["goal"] for c in checks if c.get("status") == "已满足"} if checks else
           {g["id"] for g in state.get("requirements", []) if g.get("status") == "已满足"})
    problems = []
    # A revision is delivered but has no second semantic verdict. Require a matching
    # edit record instead of crediting any goals as independently verified.
    revised = pub.get("verdict") == "REVISED"
    if revised:
        audits, edits = state.get("final_reviews", []), state.get("revision_history", [])
        if (status != "已完成" or len(audits) != 1 or audits[0].get("verdict") != "REWORK"
                or len(edits) != 1 or edits[0].get("after") != content_id(state.get("draft_blocks"))
                or answer != "\n\n".join(state.get("draft_blocks", []))):
            problems.append("revision")
        met = set()
    allowed = ("PASS", "REVISED") if status == "已完成" else ("LIMITED",)
    if delivered and (pub.get("verdict") not in allowed
                      or pub.get("answer_id") != content_id(answer) or not refs
                      or set(refs) != approved or not approved <= originals):
        problems.append("publication")
    if not delivered and pub:
        problems.append("unexpected_publication")
    if status == "已完成" and not revised and goals - met:
        problems.append("missing_goals")
    sources = {evidence[i-1].get("id") for i in refs if i in originals}
    # Literal checks are annotations for a frozen fixture, not semantic judgments.
    rubric = rubric or {}
    rules = rubric.get("require", {})
    covered = {k for k, words in rules.items() if words and contains(answer, words)}
    if set(rules) - covered:
        problems.append("missing_content")
    if any(contains(answer, [w]) for w in rubric.get("forbid", [])):
        problems.append("forbidden_claim")
    if rubric.get("status", status) != status:
        problems.append("status")
    if len(sources) < rubric.get("min_sources", 0):
        problems.append("source_count")
    facts = fact_checks(answer, evidence, rubric.get("facts", []))
    for metric in ("fact_match", "attribution", "condition_retention"):
        if facts[metric] is not None and facts[metric] < 1:
            problems.append(metric)
    return dict(status=status, issues=problems, **facts, goal_coverage=ratio(len(met & goals) if delivered else 0, len(goals)),
                required=len(goals), missing=sorted(goals - met if delivered else goals),
                content_coverage=ratio(len(covered), len(rules)), dimensions={k: k in covered for k in rules},
                sources=len(sources), citations=refs, answer_hash=content_id(answer) if delivered else None)


def summarize(rows):
    def dist(key, group=rows):
        data = sorted(r[key] for r in group if r.get(key) is not None)
        return dict(n=len(data), median=median(data) if data else None,
                    p90=data[ceil(.9*len(data))-1] if len(data) >= 10 else None,
                    worst=data[-1] if data else None)

    attempts = [r for r in rows if r["mode"] != "selection"]
    statuses = Counter(r["status"] for r in attempts)
    return dict(samples=len(rows), failed=sum(bool(r["issues"]) for r in rows),
                formal_ms=dist("elapsed_ms", [r for r in attempts if r["status"] == "已完成"]),
                statuses=dict(statuses), completion_rate=ratio(statuses["已完成"], len(attempts)),
                distributions={k: dist(k) for k in ("calls", "elapsed_ms", "trace_span_ms", "prompt_tokens",
                                                    "completion_tokens", "estimated_cost", "cache_rate",
                                                    "goal_coverage", "content_coverage", "recall", "delivery_rate",
                                                    "fact_match", "attribution", "condition_retention", "reader_score")})


def compare(baseline, current):
    """Pair the same fixture, order, cache state and replicate. No averaging away a failed case."""
    def keyed(report):
        if report["schema"] != 1 or not report["rows"]:
            raise ValueError("评测记录为空或格式不兼容")
        rows = {r["key"]: r for r in report["rows"]}
        if len(rows) != len(report["rows"]):
            raise ValueError("样例编号重复")
        return rows

    left, right = keyed(baseline), keyed(current)
    if left.keys() != right.keys() or baseline.get("prices") != current.get("prices"):
        raise ValueError("样例集合、重复次数或价格不一致，不能配对")
    differences = []
    for key, old in left.items():
        new = right[key]
        if old["fixture"] != new["fixture"] or old["mode"] != new["mode"]:
            raise ValueError("问题、材料、模型、预算或评分口径不一致，不能配对")
        worse, delta = [], {}
        if new["mode"] == "history" and not (old.get("versioned") and new.get("versioned")):
            raise ValueError("旧记录缺少资料或模型版本，不能做受控对比")
        if old.get("rating_schema") != new.get("rating_schema"):
            raise ValueError("人工评分维度不一致")
        quality_keys = ("goal_coverage", "content_coverage", "recall", "delivery_rate",
                        "fact_match", "attribution", "condition_retention", "reader_score")
        for metric in (*quality_keys, "calls", "elapsed_ms", "estimated_cost", "prompt_tokens", "completion_tokens"):
            a, b = old.get(metric), new.get(metric)
            if a is None:
                continue
            if b is not None:
                delta[metric] = round(b - a, 8)
            if metric in quality_keys:
                if b is None or b < a:
                    worse.append(metric)
            elif metric == "calls" and (b is None or b > a):
                worse.append(metric)
        if old["status"] in ("已完成", "部分完成") and new["status"] not in (old["status"], "已完成"):
            worse.append("completion")
        for name, ok in old.get("dimensions", {}).items():
            if ok and not new.get("dimensions", {}).get(name):
                worse.append(name)
        differences.append(dict(key=key, delta=delta, regressions=worse))
    return differences
