"""One source-bound return from independent review, using the ordinary local reader."""
from .decisions import fits, record
from .delivery import paper_only, purpose
from .evidence_context import evidence_number
from .inquiry import clean
from .materials import supplement_refs
from .operations import local_passages
from .paper_reading import reading_requests
from .revisions import open_issues


def repair_available(state, run, limit):
    return (not state.get("closing") and not limit.finish.is_set()
            and not state.get("revision_count") and run["policy"]["max_revisions"] > 0
            and fits(limit, 1))


def readable_sources(state, run, limit, sources, evidence, originals):
    cap = min(run["policy"]["max_supplements"],
              run.get("workflow_profile", {}).get("max_supplements", 1))
    if (not repair_available(state, run, limit) or state.get("review_read_used")
            or state.get("supplement_count", 0) >= cap):
        return {}
    local = {s["id"]: s for s in sources if s["kind"] in ("paper", "text")}
    readable = {}
    for n in sorted(originals):
        row = evidence[n-1]
        source = local.get(row.get("id"))
        if source and row.get("kind") == source["kind"]:
            readable[n] = source
    return readable


def return_to_source(read, state, run, limit, sources, evidence, originals, emit):
    """A model may identify a gap, never supply a path, URL or new permission."""
    if not isinstance(read, dict):
        return "无效的补读请求。"
    if paper_only(state, read, "criterion"):
        return "本轮解决用户问题，不追加论文评议。"
    number, ref = read.get("question"), evidence_number(read.get("ref"))
    question = next((q for q in state.get("questions", []) if q["id"] == number), None)
    criterion = clean(read.get("criterion"))
    if (type(number) is not int or not question or not question["required"] or not criterion
            or type(ref) is not int or not any(i["goal"] in (question["goal"], number) for i in open_issues(state))):
        return "补读未关联必要问题、退回目标或可验证的完成条件。"
    allowed = readable_sources(state, run, limit, sources, evidence, originals)
    if ref not in allowed:
        return "补读对象不在本轮可用原文内，或已达补读上限。"
    source = allowed[ref]
    query = clean(read.get("query"))
    mode = read.get("mode")
    request = None
    if mode == "search":
        if not query:
            return "补读未指定检索词。"
    elif mode in ("section", "algorithm", "table", "appendix", "pages"):
        try:
            request = reading_requests(dict(reads=[dict(read, document=1)]), [source])[0]
        except ValueError:
            return "补读对象或页码无效。"
    else:
        return "补读须指定一项具体对象。"
    limit.before_dispatch()
    if not limit.current_scope():
        return "资料版本已变化，停止补读。"
    receipt = dict(question=number, goal=question["goal"], ref=ref, mode=mode, query=query,
                   criterion=criterion, review=len(state["final_reviews"]), refs=[])
    if request:
        receipt["object"] = request
    state["review_read_used"] = True
    state["review_read"] = receipt
    state["supplement_count"] = state.get("supplement_count", 0) + 1
    record(state, "review_read", criterion, question=number, ref=ref)
    emit("trace", f"定向补读 · 问题 {number} · {source['title'][:60]} · {criterion}")
    candidates = local_passages([source], query or criterion, limit, emit, request=request)
    if limit.finish.is_set() or not limit.current_scope():
        return "收尾或资料发生变化，未采用补读结果。"
    # A passage already seen by the reviewer is not new information.
    reopen = set(range(1, len(evidence)+1)) - originals
    refs, reused = supplement_refs(evidence, candidates, query or criterion, "", reopen=reopen,
                                   maximum=8 if request else 4, prefer_methods=purpose(state) == "apply")
    receipt.update(refs=refs, reopened=reused)
    if not refs:
        return "定向补读没有找到新材料，未批准原草稿。"
    state["new_refs"] = refs
    state["plan_version"] += 1
    emit("trace", f"补读取得 {len(refs)} 段相关材料，交给原段落一次修订")
    return ""
