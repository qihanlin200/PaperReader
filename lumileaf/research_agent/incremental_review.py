"""Reuse an explicit, draft-bound review of unchanged text. Never reuse a verdict."""
from .evidence_context import citations
from .publication import ReviewFormatError, block_ids, block_number
from .revisions import open_issues, split_blocks
from .storage import content_id


def _seal(audit, basis, ledger):
    # The only permitted ledger transition during a local edit is 待修订 -> 待验证.
    return content_id([basis, ledger, audit["snapshot"], audit["coverage"], audit["visible"],
                       audit["issues"], audit["baseline"]])


def save_baseline(state, audit, context, basis, result):
    """REWORK alone says nothing about the paragraphs the reviewer didn't mention."""
    if (not audit.get("remaining_checked") or audit.get("scope_adjusted") or audit.get("refocused")
            or audit.get("incremental") or audit["invalid_blocks"] or audit["skipped"]
            or context["purpose"] == "paper_review" or context["conflicts"] or state.get("review_read")
            or "checks" in result or result.get("covers_request") is True):
        return
    issues = open_issues(state)
    goals = context["goals"]
    affected = {i["goal"] for i in issues}
    blocks = state["draft_blocks"]
    rows = audit.get("coverage")
    findings = result.get("issues")
    if (not affected or not affected <= {g["id"] for g in goals}
            or not isinstance(findings, list) or not 0 < len(findings) <= 32
            or not isinstance(rows, list) or len(rows) != len(goals)
            or any(i["status"] != "待修订" for i in issues)):
        return
    try:
        # review_issues tolerates incomplete legacy locations; reuse cannot.
        locations = {(i["goal"], i["block"]) for i in issues}
        for item in findings:
            if (not isinstance(item, dict) or type(item.get("goal")) is not int
                    or not isinstance(item.get("reason"), str) or not item["reason"].strip()):
                return
            group = [block_number(item.get("block")), *block_ids(item.get("related_blocks", []), len(blocks))]
            if any((item["goal"], n) not in locations for n in group):
                return
        for goal, row in zip(goals, rows):
            if not block_ids(row, len(blocks)) and goal["id"] not in affected:
                return
    except ReviewFormatError:
        return
    targets = {i["block"] for i in issues}
    audit["baseline"] = dict(draft=content_id(blocks), hashes=[content_id(b) for b in blocks],
                             target_refs=sorted({n for i in targets for n in citations(blocks[i-1])}))
    pending = [dict(i, status="待验证") if i in issues else i for i in state["issue_ledger"]]
    audit["baseline_id"] = _seal(audit, basis, pending)


def local_plan(state, context, previous, basis, order, protected):
    """Fail back to a complete review on missing, stale or ambiguous provenance."""
    history = state.get("revision_history")
    if (not history or context["purpose"] == "paper_review" or context["invalid_blocks"]
            or context["conflicts"] or state.get("review_read") or previous.get("verdict") != "REWORK"
            or not previous.get("baseline_id") or previous.get("remaining_checked") is not True
            or previous.get("skipped") != [] or previous.get("invalid_blocks") != []):
        return
    if not all(k in previous for k in ("snapshot", "coverage", "visible", "issues", "baseline")):
        return
    if previous["baseline_id"] != _seal(previous, basis, state["issue_ledger"]):
        return
    change, base = history[-1], previous["baseline"]
    blocks = state["draft_blocks"]
    issues = open_issues(state)
    targets = {i["block"] for i in issues}
    if (not targets or not isinstance(change, dict)
            or change.get("issues") != previous["issues"] or change.get("blocks") != sorted(targets)
            or change.get("before") != base["draft"] or change.get("after") != content_id(blocks)
            or len(blocks) != len(base["hashes"]) or split_blocks(state["draft"]) != blocks):
        return
    changed = {i for i, b in enumerate(blocks, 1) if content_id(b) != base["hashes"][i-1]}
    if not changed or not changed <= targets:
        return

    # Follow both the old and the new citations, including counterevidence and
    # text copied from a non-adjacent paragraph. Keep neighboring prose for context.
    linked = protected.union(base["target_refs"], *(citations(blocks[i-1]) for i in targets))
    focus = targets | {i for i, b in enumerate(blocks, 1) if linked.intersection(citations(b))}
    for item in issues:
        source = block_number(item.get("reuse", {}).get("source"))
        if source and source <= len(blocks):
            focus.add(source)
    affected = {i["goal"] for i in issues}
    mapping = [block_ids(row, len(blocks)) for row in previous["coverage"]]
    for goal, row in zip(context["goals"], mapping):
        if goal["id"] in affected:
            focus.update(row)
    visible = focus | {n for i in targets for n in (i-1, i+1) if 1 <= n <= len(blocks)}
    # Never ask for a new mapping if some of that goal's support is hidden.
    while True:
        size = len(visible)
        for row in mapping:
            if visible.intersection(row):
                visible.update(row)
        if size == len(visible):
            break
    if len(visible) == len(blocks):
        return
    required = protected.union(*(citations(blocks[i-1]) for i in visible))
    reused = [n for n in order if n not in required]
    if not set(reused) <= set(previous["visible"]):
        return
    # Only goals with entirely independent support may carry their old mapping.
    # Other rows must be freshly attributed to visible paragraphs.
    fixed = [row if g["id"] not in affected and not visible.intersection(row) else None
             for g, row in zip(context["goals"], mapping)]
    return dict(blocks=sorted(visible), changed=sorted(changed), focus=sorted(focus),
                fixed=fixed, reused_refs=reused)


def local_context(context, plan):
    keys = {f"B{i}" for i in plan["blocks"]}
    data = dict(context, incremental=plan, changed_blocks=plan["changed"])
    for field in ("blocks", "citations"):
        data[field] = {k: v for k, v in context[field].items() if k in keys}
    reused = {f"E{n}" for n in plan["reused_refs"]}
    data["readable"] = {k: v for k, v in context["readable"].items() if k not in reused}
    return data
