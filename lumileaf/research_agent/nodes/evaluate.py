"""Let the principal agent update its questions and select the next bounded action."""
import json

from ..context_capacity import request_with_evidence
from ..synthesis import collect_solutions
from ..catalog import catalog_window
from ..delivery import paper_only, purpose, purpose_prompt
from ..inquiry import DECISION_GUIDE, decision_guide, describe, apply_updates, incorporate, accept_focus, reading_guide
from ..operations import json_object
from ..paper_reading import navigation, reading_requests
from ..materials import ranked_candidates
from ..decisions import (advance, can_branch, decision_delta, decision_inputs, fits, followup, remaining_calls,
                         supplement_budget, update_findings)
from ..evidence_context import local_batch, local_context, commit_findings
from ..evidence_context import citations, evidence_number, evidence_view, findings, review_claims, visible_citations


def newly_needed(state, previous, review, evidence):
    """A task's first-hand passages can otherwise lose to earlier high-ranked claims."""
    if not previous:
        return []
    seen = {ref for r in state.get("reviews", []) for ref in r.get("visible", [])}
    first = list(state.get("new_refs", []))
    for i, task in enumerate(state["tasks"], 1):
        view = task.get("material_view", {})
        if i in review.get("batch", []):
            first.extend(n for n in task.get("cited", []) + view.get("visible", []) if n not in seen)
        if (task.get("status") == "已完成" and view.get("omitted_pages") and previous.get("gap")
                and (i == previous.get("target") or i in previous.get("batch", []))):
            missing = [n for n in view.get("skipped", []) if n not in seen and evidence[n-1].get("reading")]
            candidates = [evidence[n-1] for n in missing]
            ranked = ranked_candidates(candidates, previous["gap"] + " " + task.get("query", ""),
                                       prefer_methods=purpose(state) == "apply")
            first.extend(missing[n-1] for n in ranked[:2])
    return list(dict.fromkeys(first))[:12]


def missed_documents(tasks, window, evidence):
    """Recover only within the completed task's attempted PDFs and the displayed catalog."""
    missed = {}
    for n, task in enumerate(tasks, 1):
        if task.get("status") != "已完成":
            continue
        selected = task.get("documents")
        attempted = {r["id"] for r in task.get("reads", [])} or set(selected or [])
        hits = {evidence[i-1]["id"] for i in task.get("refs", []) if evidence[i-1].get("kind") == "paper"}
        docs = [i for i, src in window if src["kind"] == "paper" and src["id"] not in hits
                and (not selected or src["id"] in selected)
                and (src["id"] in attempted or not attempted and not task.get("refs"))]
        if docs:
            missed[n] = docs
    return missed


def decision_instruction(state, run, *, collected, pending, budget, broaden, pdf, missed):
    """Describe only actions that the scheduler can actually take this turn."""
    parts = [DECISION_GUIDE, purpose_prompt(state), decision_guide(state),
             reading_guide(state, run.get("question", "")), run.get("domain_evaluate_prompt", "")]
    if collected:
        parts.extend(("本地任务只取材，请直接读原文，跨来源归纳到对应问题。",
                      run.get("domain_draft_prompt", "")))
    if pending:
        parts.append('必要问题可由待办解决时优先 continue，可用 redirect={"task":2,"question":"调整后问题","query":"检索词"} 调整一项本地待办。')
        if state.get("focus") and not state.get("frame", {}).get("inventory"):
            parts.append("用户调整重点后可用 defer=[任务号] 暂停无关待办。")
    if budget:
        parts.append("仅当缺口会改变答案时补查一次。action 选 deepen 深读、counterexample 核对反例"
                     + ("、broaden 横向比较（documents 填授权资料序号）" if broaden else "") + "。"
                     "补查才填 gap、query、gap_kind（mechanism/adaptation/choice/failure/paper_review）"
                     "和 impact、gain（高/中/低）。")
        if len(state["tasks"]) > 1:
            parts.append("补查须填责任任务号 target。")
        if pdf or missed:
            parts.append('可用 read 定向补读 PDF，mode 选 section/table/algorithm/appendix 配原名 query，'
                         '或 pages 配 start、end 页码，或 full。read 已定位时省略外层 query。')
        if pdf:
            parts.append('已见 PDF 用 {"ref":1,"mode":"section","query":"原章节名"}，ref 为本次可见原文编号。')
        if missed:
            parts.append('首次未命中的 PDF 改用 {"document":1,"mode":"pages","start":2}。'
                         '限该任务可重定位的资料序号，选不同对象，目录仅供导航，不猜页码。')
    return "".join(parts)


def decision_context(state, run, visible, view, review, *, collected, pending, catalog, omissions, budget):
    """One copy of each instruction. Evidence is sent verbatim after this metadata."""
    data = {}
    seen = set()
    for label, value in (("用户原话", run.get("question")), ("本轮对象", state.get("subject")),
                         ("目标", state.get("goal")), ("交付目标", state.get("delivery", {}).get("outcome"))):
        if value and value.strip() not in seen:
            seen.add(value.strip())
            data[label] = value
    data["验收项（初始问题号同目标号）"] = [
        {k: g[k] for k in ("id", "kind", "text", "verify") if k in g}
        for g in state.get("requirements", [])]
    data["本地任务与可见原文"] = [{k: v for k, v in row.items() if v or k == "refs"} for row in collected]
    data["原文定位线索（须读原文）"] = [
        {k: row[k] for k in ("ref", "goals", "kind", "page", "label") if k in row}
        for row in state.get("source_checks", []) if row["ref"] in visible]
    data["待办"] = pending
    data["授权资料"] = catalog
    data["未展开的指定页与补查限制"] = omissions
    data["补查材料编号（含重读）"] = state.get("new_refs")
    data["未展开"] = view["skipped"]
    data["待解释的分歧"] = state.get("conflicts")
    if review.get("delta") and len(state.get("reviews", [])) > 1:
        data["本轮变化"] = {k: v for k, v in review["delta"].items() if v and k != "pending"}
    data = {k: v for k, v in data.items() if v}
    data["剩余补查"] = budget
    parts = [json.dumps(data, ensure_ascii=False, separators=(",", ":"))]
    current = describe(state, visible)
    if current != "{}":
        parts.append("当前问题和用户最新重点：" + current)
    notes = findings(state["tasks"], state.get("questions", []))
    if notes:
        parts.append("发现：" + notes)
    return visible_citations("\n".join(parts), visible)


def evaluate_node(_, *, state, evidence, call, emit, run=None, sources=(), limit=None, model_config=None):
    run = run or {}
    tasks = state["tasks"]
    if (not any(task["answer"] for task in tasks) and not local_batch(state)
            and not (state.get("tracking_questions") and evidence)):
        state["quality"] = "待核验"
        return {"route": "summarize"}
    emit("trace", "研究决策 · 已有哪些答案，下一步还缺什么")
    reviews = state.get("reviews") or [{}]
    review = reviews[-1]
    previous = next((r for r in reversed(reviews[:-1]) if r.get("inputs")), {})
    first = newly_needed(state, previous, review, evidence)
    view = dict(visible=list(range(1, len(evidence)+1)), skipped=[])
    if limit and limit.finish.is_set():
        state["closing"] = True
    visible = set(view["visible"])
    omissions = [(i, t["material_view"]["omitted_pages"]) for i, t in enumerate(tasks, 1)
                 if t.get("material_view", {}).get("omitted_pages")]
    pending = [(i, t["title"], t.get("question", "")) for i, t in enumerate(tasks, 1)
               if t.get("status") == "待执行"]
    # One decision here and one more after the read, then writing and independent review.
    budget = supplement_budget(state, run)
    if state.get("closing") or state.get("no_gain", 0) >= 2 or remaining_calls(limit) < 4:
        budget = 0
    window = catalog_window(sources, run.get("question", "")) if budget else []
    broaden = bool(window and can_branch(tasks, run) and any(t.get("status") == "已完成" for t in tasks))
    catalog = [(i, s["title"]) for i, s in window] if broaden else []
    pdf = any(evidence[n-1].get("kind") == "paper" for n in visible)
    missed = missed_documents(tasks, window, evidence) if budget else {}
    if missed:
        choices = {i for docs in missed.values() for i in docs}
        if not broaden:
            catalog = [(i, s["title"]) for i, s in window if i in choices]
        hints = navigation([(i, s) for i, s in window if i in choices],
                           limit.before_dispatch if limit else lambda: None, run.get("question", ""),
                           cache=getattr(limit, "papers", None))
        omissions.append(("首次未命中，可重定位的任务编号及其资料序号", missed, hints))
    if state.get("missed_query"):
        omissions.append(("补查无新增依据，仅当有不同路径时继续", state["missed_query"]))
    audit = purpose(state) == "paper_review"

    def prepare(room):
        body, batch = evidence_view(state, evidence, emit, first=first, budget=room, byte_limit=True,
                                    restrict=remaining if batches else None)
        refs = set(batch["visible"])
        local = local_context(state, evidence, refs, batch.get("excerpts", []))
        system = decision_instruction(state, run, collected=local, pending=pending, budget=budget,
                                      broaden=broaden, pdf=pdf, missed=missed)
        prompt = decision_context(state, run, refs, batch, review, collected=local, pending=pending,
                                  catalog=catalog, omissions=omissions, budget=budget)
        if batches:
            prompt += "\n此前批次的判断仅供衔接，新增事实只引用本批原文：" + json.dumps(
                [r.get("assessment") for r, _ in batches if isinstance(r.get("assessment"), str)], ensure_ascii=False)
        return system, prompt + "\n证据：", body, batch

    while True:
        focus = limit.focus() if limit else ""
        accept_focus(state, focus, emit)
        inputs = decision_inputs(state, run, evidence, view)
        baseline = previous.get("inputs", {})
        review["delta"] = decision_delta(baseline, inputs)
        if baseline == inputs and (not limit or limit.focus() == focus):
            review.update(visible=previous["visible"], skipped=previous.get("skipped", []))
            action = "continue" if advance(state, {}, emit, limit) else "summarize"
            review.update(inputs=inputs, reused=previous.get("id"), decision=action,
                          assessment=state.get("assessment", ""), gap=state.get("gap", ""))
            emit("trace", "复用研究判断 · 原文、任务与问题均无变化")
            if action == "continue":
                return {"route": "subtask", "cursor": review["next_tasks"][0]-1}
            return {"route": action}
        remaining = set(view["visible"])
        batches = []
        while True:
            raw, batch = request_with_evidence(model_config, prepare, call, emit)
            result = json_object(raw)
            batches.append((result, batch))
            remaining.difference_update(batch["visible"])
            if (not remaining or state.get("closing") or not fits(limit, 3)
                    or (limit and limit.focus() != focus)):
                break
            emit("trace", f"分批研读 · 继续读取余下 {len(remaining)} 段原文")
        if not limit or limit.focus() == focus:
            break
        emit("trace", "重点已改变 · 丢弃旧决策，按最新要求重新判断")
        if remaining_calls(limit) < 3:
            accept_focus(state, limit.focus(), emit)
            state["stop_reason"] = "重点已更新，余量仅够成文与审查"
            return {"route": "summarize"}

    view = dict(visible=[n for _, b in batches for n in b["visible"]], skipped=sorted(remaining))
    spans = [s for _, b in batches for s in b.get("excerpts", [])]
    if spans:
        view["excerpts"] = spans
    review.update(view, batches=[b for _, b in batches])
    if remaining:
        emit("trace", f"研究判断尚未展开 {len(remaining)} 段，保留原文供写作调用")
    visible = set(view["visible"])
    collected = local_context(state, evidence, visible, spans)
    if collected:
        emit("trace", f"合并阅读与决策 · {len(collected)} 项本地任务 · {len(visible)} 段原文")

    def field(name):
        value = result.get(name)
        return visible_citations(value.strip(), visible) if isinstance(value, str) else ""

    state.pop("stop_reason", None)
    assessments = [visible_citations(r["assessment"].strip(), set(b["visible"])) for r, b in batches
                   if isinstance(r.get("assessment"), str)]
    state["assessment"] = review["assessment"] = "\n".join(dict.fromkeys(assessments))
    claims = [c for r, b in batches for c in review_claims(r.get("claims"), set(b["visible"]), evidence, len(tasks))]
    for claim in claims:
        owner = tasks[claim["task"]-1]
        docs = owner.get("documents")
        if docs and run.get("library_only") and not any(
                evidence[n-1].get("id") in docs for n in claim["refs"]):
            claim["support"] = "待核验"
    # Omitting a redundant claim list must not silently resolve an earlier dispute.
    if not any(r.get("claims") for r, _ in batches):
        claims.extend(dict(c) for c in state.get("claims", []) if c.get("support") == "冲突")
    state["claims"] = review["claims"] = claims
    query = field("query")
    target = result.get("target")
    if ("target" not in result and len(tasks) == 1 and tasks[0].get("status") == "已完成"
            and result.get("action") in ("deepen", "broaden", "counterexample")):
        target = 1
    if state.get("questions") and not isinstance(result.get("updates"), list):
        review.setdefault("diagnostics", []).append(dict(field="updates", reasons=["缺少必要字段"]))
    for record, batch in batches:
        apply_updates(state, record, evidence, set(batch["visible"]), review)
    collect_solutions(state, batches, evidence, review, emit)
    unresolved = [c for c in claims if c["support"] != "直接支持"]
    if type(target) is not int or not 1 <= target <= len(tasks):
        target = unresolved[0]["task"] if len(unresolved) == 1 else None
    gap = field("gap")
    if paper_only(state, result, "gap", "reason", "query") or paper_only(state, result.get("read"), "criterion"):
        result = dict(result, gap_kind="paper_review", read=None)
        gap = query = ""
    if audit and unresolved and not gap:
        gap = unresolved[0]["claim"]
    read = result.get("read")
    request = None
    if read is not None:
        ref = evidence_number(read.get("ref")) if isinstance(read, dict) else None
        source = evidence[ref-1] if type(ref) is int and ref in batches[-1][1]["visible"] else {}
        allowed = tasks[target-1].get("documents") if target else None
        if isinstance(read, dict) and "document" in read:
            doc = read["document"]
            if "ref" not in read and type(doc) is int and doc in missed.get(target, []):
                source = sources[doc-1]
            else:
                source = {}
        if source.get("kind") == "paper" and (not allowed or source["id"] in allowed):
            try:
                request = reading_requests(dict(reads=[dict(read, document=1)]), [source])[0]
                if "document" in read and request in tasks[target-1].get("reads", []):
                    request = None
            except ValueError:
                pass
        if request:
            query = query or request.get("query") or gap or "回读指定原文"
        else:
            emit("trace", "补读对象不可用或超出任务范围 · 不扩大检索")
            query = ""
    update_findings(state)
    question_gap = incorporate(state)
    if collected:
        commit_findings(state, claims, visible)
    gap = gap or question_gap
    raw_target = result.get("target")
    if raw_target is not None and (type(raw_target) is not int or not 0 <= raw_target <= len(tasks)):
        query = ""
    review.update(gap=gap, gap_kind=field("gap_kind"), target=target, query=query,
                  goal_version=state.get("goal_version"))
    state["gap"] = gap
    covered = {c["task"] for c in claims if c["support"] == "直接支持"}
    complete = all(isinstance(r.get("claims"), list) for r, _ in batches) and len(claims) == sum(
        len(r["claims"]) for r, _ in batches)
    missing = {n for task in tasks for n in citations(task["answer"]) if n not in visible}
    if missing and not gap:
        state["gap"] = review["gap"] = "未展开的引用 " + "、".join(f"E{n}" for n in sorted(missing))
    if complete and not missing and not gap and not unresolved and len(covered) == len(tasks) and all(
            t.get("status") == "已完成" for t in tasks):
        state["quality"] = "主张已核实"
    else:
        state["quality"] = "部分核实" if covered else "待核验"
    if audit:
        emit("trace", f"主张审查 · {state['quality']} · {len(claims)} 项" + (f" · {gap}" if gap else ""))
    else:
        emit("trace", "当前缺口 · " + gap if gap else "研究进展 · " + (state["assessment"] or "已汇总相关做法"))
    if audit and not query and not claims and not question_gap and not pending:
        state["stop_reason"] = "缺少逐项核验记录"
    action = followup(state, run, result, target, gap, query, emit, sources=sources,
                      limit=limit, request=request)
    review["decision"] = action
    review["inputs"] = decision_inputs(state, run, evidence, view)
    if action == "continue":
        return {"route": "subtask", "cursor": review["next_tasks"][0]-1}
    if action == "subtask":
        return {"route": action, "cursor": len(tasks)-1}
    return {"route": action}
