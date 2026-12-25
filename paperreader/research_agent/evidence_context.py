"""Build bounded, auditable evidence views without cutting a quoted passage."""
import re
from itertools import zip_longest

from .citation_format import CITATION, UNVERIFIED, mask_unbound_markers, requests_pages, supply_pdf_pages
from .materials import pack, selectable
from .material_excerpts import configuration_spans, merged


def level(entry):
    default = {"academic": "题录", "web": "搜索摘要"}.get(entry.get("kind"), "原文")
    return entry.get("level") or default


def citations(text):
    return list(dict.fromkeys(int(m[1]) for m in CITATION.finditer(text)))


def compact(text, limit):
    if len(text) <= limit:
        return text
    lines = sorted(text.splitlines(), key=lambda line: not bool(CITATION.search(line)))
    kept = []
    for line in lines:
        if len(line) + 1 <= limit:
            kept.append(line)
            limit -= len(line) + 1
    return "\n".join(kept) + "\n〔部分发现未展开〕"


def findings(tasks, questions=()):
    # Local readers mirror some question updates for the trace. Send those
    # findings only once, retaining any task-specific claims and provenance.
    mirrored = {q["finding"] + "".join(f"【E{n}】" for n in q["refs"]) for q in questions
                if q.get("finding") and q.get("refs") and q.get("status") == "足够"}
    parts = []
    for i, task in enumerate(tasks, 1):
        answer = task["answer"]
        if task.get("collect_only"):
            answer = "\n".join(line for line in answer.splitlines() if line not in mirrored)
            if not answer:
                continue
        parts.append(f"任务 {i} · {task.get('title', '')}（{task.get('status', '')}）\n{compact(answer, 3600)}")
    return "\n\n".join(parts)


def local_batch(state):
    return [(i, task) for i, task in enumerate(state["tasks"], 1)
            if task.get("collect_only") and task["status"] == "已完成"]


def batch_order(state):
    """Interleave local rankings before filling the remaining space with earlier results."""
    batch = state.get("batch") or (state.get("reviews") or [{}])[-1].get("batch", [])
    rows = []
    for n, task in local_batch(state):
        if n not in batch:
            continue
        ranked = task.get("material_view", {}).get("ranked", [])
        if ranked:
            rows.append(ranked)
        # Keep the reference side visible even if the new paper alone fills the budget.
        # This is a coordinator comparison, not a dependency of the retrieval worker.
        target = task.get("compare_with")
        if target:
            original = state["tasks"][target-1]
            rows.append(original.get("cited") or original.get("material_view", {}).get("visible", []))
    return (n for group in zip_longest(*rows) for n in group if n is not None)


def local_context(state, evidence, visible, excerpts=()):
    from .materials import missed_pages
    entries = []
    for i, task in local_batch(state):
        view = task.get("material_view", {})
        order = view.get("ranked", task["refs"])
        view["visible"] = [n for n in order if n in visible]
        view["skipped"] = [n for n in order if n not in visible]
        view.pop("excerpts", None)
        selected = [entry for entry in excerpts if entry["ref"] in view["visible"]]
        if selected:
            view["excerpts"] = selected
        omitted = missed_pages(evidence, view["skipped"], 0, selected, view["visible"])
        if omitted:
            view["omitted_pages"] = omitted
        else:
            view.pop("omitted_pages", None)
        entries.append(dict(task=i, role=task.get("role", "资料研究"), question=task["question"], goals=task["goals"],
                            refs=view["visible"], skipped=len(view["skipped"]),
                            notes=task.get("reading_notes", [])[:3]))
    return entries


def commit_findings(state, claims, visible):
    """Associate only in-scope references with a task. Cross-source designs stay on the question."""
    for i, task in local_batch(state):
        allowed = set(task["refs"]) & visible
        rows = [(c["claim"], c["refs"]) for c in claims if c["task"] == i and c["support"] == "直接支持"]
        rows += [(q["finding"], q["refs"]) for q in state.get("questions", [])
                 if q["goal"] in task["goals"] and q.get("finding") and q["status"] == "足够"]
        lines = [text + "".join(f"【E{n}】" for n in refs) for text, refs in rows
                 if refs and set(refs).union(citations(text)) <= allowed]
        if lines:
            task["answer"] = "\n".join(dict.fromkeys(lines))
            task["cited"] = citations(task["answer"])


def evidence_view(state, evidence, emit, *, budget=24000, restrict=None, first=(), expand=()):
    # Numbering never changes, including when new evidence jumps to the front.
    checks = state.get("source_checks", []) if restrict is None else []
    priority = [*first, *(row["ref"] for row in checks), *state.get("new_refs", []), *batch_order(state)]
    for question in state.get("questions", []):
        priority.extend(question.get("against", []))
        priority.extend(question.get("refs", []))
    for claim in state.get("claims", []):
        priority.extend(claim["refs"])
    for task in state["tasks"]:
        priority.extend(citations(task["answer"]))
    # Use the task-specific ordering before falling back to raw insertion order.
    for task in state["tasks"]:
        priority.extend(task.get("material_view", {}).get("visible", []))
    order = [n for n in dict.fromkeys(priority + list(range(1, len(evidence)+1)))
             if 1 <= n <= len(evidence) and (restrict is None or n in restrict)]
    saved = {entry["ref"]: entry["spans"] for task in state["tasks"]
             for entry in task.get("material_view", {}).get("excerpts", [])}
    pinned = {}
    if restrict is None:
        if state.get("purpose") == "apply":
            # Reuse already retrieved configuration pages on the first decision.
            for n in dict.fromkeys(priority):
                if n in order and evidence[n-1].get("kind") == "paper":
                    spans = configuration_spans(evidence[n-1])
                    if spans:
                        pinned[n] = spans
        for row in [*checks, *state.get("implementation_sources", [])]:
            pinned.setdefault(row["ref"], []).extend(row.get("spans", []))
        saved.update({n: merged(spans) for n, spans in pinned.items() if spans})
    else:
        saved.update({entry["ref"]: entry["spans"] for entry in state.get("delivery_view", {}).get("excerpts", [])})
        # Reserve the writer's excerpts before whole pages consume space needed
        # by the other editable blocks.
        for n in first:
            if n in saved and n in order and n not in expand:
                pinned[n] = saved[n]
    # Restricted reviews must see the original or a previously delivered excerpt.
    focus = {n for n in set(priority).intersection(order)
             if restrict is None and (n in saved or selectable(evidence[n-1]))}
    query = " ".join(task.get("query", "") + " " + task.get("question", "") for task in state["tasks"])
    body, view = pack(evidence, order, budget, query, focus=focus, byte_limit=False, saved=saved, pinned=pinned)
    emit("trace", f"原文回读 · {len(view['visible'])}/{len(order)} · "
         f"其中节选 {len(view.get('excerpts', []))} · 未展开 {len(view['skipped'])}")
    return body, view


def visible_citations(text, visible):
    return CITATION.sub(lambda m: m[0] if int(m[1]) in visible else UNVERIFIED,
                        mask_unbound_markers(text))


def evidence_number(value):
    """Convert only an unambiguous E-number. Membership still needs validation."""
    if isinstance(value, str) and re.fullmatch(r"E[1-9][0-9]{0,8}", value):
        return int(value[1:])
    return value


def review_claims(entries, visible, evidence, count):
    claims = []
    for item in entries[:40] if isinstance(entries, list) else []:
        if not isinstance(item, dict):
            continue
        task, claim = item.get("task"), item.get("claim")
        if type(task) is not int or not 1 <= task <= count or not isinstance(claim, str) or not claim.strip():
            continue
        inline = citations(claim)
        numbers = item.get("refs", inline)
        numbers = [evidence_number(n) for n in numbers] if isinstance(numbers, list) else []
        refs = [n for n in numbers if type(n) is int and n in visible]
        support = item.get("support")
        if (support not in ("直接支持", "间接支持", "冲突") or not refs or len(refs) != len(numbers)
                or not set(inline).issubset(refs)
                or not any(level(evidence[n-1]) == "原文" for n in refs)):
            support = "待核验"
        claims.append(dict(task=task, claim=visible_citations(claim.strip()[:400], visible),
                           refs=list(dict.fromkeys(refs)), support=support))
    return claims


def quality_text(state):
    if not state.get("quality"):
        return ""
    claims = state.get("claims", [])
    supported = sum(c["support"] == "直接支持" for c in claims)
    parts = [state["quality"]]
    goals = state.get("requirements", [])
    if state.get("publication") and goals:
        met = sum(g.get("status") == "已满足" for g in goals)
        parts = ["终审通过" if state["publication"].get("verdict") == "PASS" else "限定交付",
                 f"{met}/{len(goals)} 项验收目标已满足"]
    elif claims:
        parts.append(f"{supported}/{len(claims)} 项主张有直接依据")
    if state.get("stop_reason"):
        parts.append(state["stop_reason"])
    return " · ".join(parts)
