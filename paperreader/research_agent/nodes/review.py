"""Independent draft review. A reviewer selects text, never authors published text."""
from paperreader.services.analysis import ModelContextLimitError

from ..decisions import fits, record
from ..review_read import readable_sources, repair_available, return_to_source
from ..synthesis import paragraph_sources
from ..evidence_context import citations
from ..review_materials import ReviewSpaceError, review_plan, review_sources
from ..review_protocol import (bind_review, check_batch, encode, read_record, repair_metadata,
                               review_form, review_instruction)
from ..inquiry import review_goals
from ..incremental_review import local_context, local_plan, save_baseline
from ..path_events import enter_path
from ..policy import Exhausted
from ..storage import content_id
from ..publication import (ReviewFormatError, invalid_citation_blocks, normalize_check_blocks,
                           normalize_partition, release)
from ..delivery import paper_only, purpose, purpose_prompt
from ..revisions import close_conflicts, issue_context, open_issues, register_conflicts, review_issues, split_blocks


def _basis(run, state, evidence):
    return content_id([
        run.get("id"), run.get("epoch"), run.get("policy"), run["question"],
        state["goal_version"], state["plan_version"], state["requirements"],
        state.get("conflicts"), state.get("contract"), state.get("subject"), state.get("focus"),
        state.get("questions"), state.get("claims"), state.get("review_read"), run.get("scope"),
        purpose(state), state.get("new_refs"), state.get("delivery_view", {}).get("reread"), evidence,
    ])


def fingerprint(run, state, draft, evidence):
    return content_id([_basis(run, state, evidence), state.get("issue_ledger"),
                       state.get("revision_history"), state.get("draft_blocks"), draft])


def withhold(state, publish, emit, reason):
    for key in ("publication", "approval", "mindmap"):
        state.pop(key, None)
    for goal in state.get("requirements", []):
        if goal["status"] == "已满足":
            goal["status"] = "待复核"
    state["quality"] = "待核验"
    state["withheld"] = reason
    record(state, "withhold", reason)
    emit("trace", f"未发布 · {reason}")
    publish("未发布")
    return {"route": "end", "result": ("未发布", f"本轮调查已结束，未发布结论。{reason}")}


def validate(result, goals, blocks, originals, conflicts, issues=None):
    """Compatibility entry point for local diagnostics of archived reviews."""
    try:
        result = bind_review(result, dict(goals=goals, conflicts=conflicts or [], ledger=[]))
        normalized = normalize_partition(result, blocks, originals)
        decision = release(normalize_check_blocks(normalized, len(blocks)), goals, blocks, originals, conflicts)
    except ValueError as exc:
        if issues is not None:
            issues.append(str(exc))
        return None
    return decision["text"], decision["checked"]


def scoped_review(state, result):
    """Strip unrelated requests without ever converting a rejection into approval."""
    if result.get("verdict") != "REWORK":
        return result
    issues = result.get("issues", [])
    if not isinstance(issues, list):
        return result
    keep = [i for i in issues if not paper_only(state, i, "reason")]
    read = result.get("read")
    unrelated_read = paper_only(state, read, "criterion") or paper_only(state, result, "reason")
    if len(keep) == len(issues) and not unrelated_read:
        return result
    if not keep:
        return None
    # The ordinary read validator still requires an open issue for the selected goal.
    return dict(result, issues=keep, read=None if unrelated_read else read, reason="")


def checked_read_missing(read, decision):
    check = decision["checked"][read["question"]]
    return check["status"] == "已满足" and not set(read["refs"]).intersection(check["refs"])


def review_node(graph_state, *, run, state, evidence, publish, emit, assess, limit, sources=(),
                model_config=None):
    draft = graph_state["summary"]
    state["draft"] = draft
    register_conflicts(state)
    blocks = state.get("draft_blocks") or split_blocks(draft)
    state["draft_blocks"] = blocks
    enter_path(state, "audit")
    emit("trace_scope", "audit")
    publish("审查")
    stamp = fingerprint(run, state, draft, evidence)
    cited = citations(draft)
    mode = purpose(state)
    order, protected = review_sources(state, evidence, cited)
    originals = set(order)
    invalid = sorted(invalid_citation_blocks(blocks, originals))
    missing = [n for n in cited if n not in originals]
    checks = state.setdefault("final_reviews", [])
    audit = dict(snapshot=stamp, verdict="未完成", purpose=mode, requested=cited,
                 visible=[], skipped=order + missing, invalid_blocks=invalid, batches=[])
    checks.append(audit)
    reread = [n for n in state.get("delivery_view", {}).get("reread", []) if n in cited]
    if reread:
        audit["reread"] = reread
    if "\n\n".join(blocks) != draft and blocks != split_blocks(draft):
        return withhold(state, publish, emit, "待审草稿与段落快照不一致，需重新核对。")
    if not any(i not in invalid and citations(b) for i, b in enumerate(blocks, 1)):
        reason = "正文缺少可回读的原文引用。"
        if invalid:
            reason += "请核对引用编号、原文范围和页码，涉及段落 " + "、".join(f"B{i}" for i in invalid) + "。"
        audit.update(verdict="未发布", failure="引用校验", error=reason)
        return withhold(state, publish, emit, audit["error"])
    focus = {"apply": "方案可用性", "paper_review": "论文论证与证据", "general": "答复与原问的一致性"}[mode]
    emit("trace", f"独立审查 · {focus} · {len(cited)} 条引用")
    goals = review_goals(state)
    # The complete contract stays in the release fingerprint. Send the
    # canonical request and goals once, with only distinct question text.
    contract = {k: v for k, v in (state.get("contract") or {}).items() if k not in ("goals", "request")}
    goal_text = {g["id"]: g["text"] for g in goals}
    questions = []
    for q in state.get("questions", []):
        item = {k: q[k] for k in ("id", "goal", "required", "against") if k in q}
        if q.get("question") != goal_text.get(q["id"]):
            item["question"] = q.get("question")
        questions.append(item)
    revision = (state.get("revision_history") or [{}])[-1]
    context = dict(request=run["question"], subject=state.get("subject", ""),
                   contract=contract, ledger=issue_context(state), questions=questions,
                   changed_blocks=revision.get("blocks", []) if isinstance(revision, dict) else [],
                   goals=goals,
                   conflicts=state.get("conflicts", []), blocks={f"B{i}": b for i, b in enumerate(blocks, 1)},
                   citations={f"B{i}": [f"E{n}" for n in citations(b)] for i, b in enumerate(blocks, 1)},
                   purpose=mode, invalid_blocks=invalid, evidence="", skipped=missing)
    can_repair = repair_available(state, run, limit) and fits(limit, 3)
    readable = readable_sources(state, run, limit, sources, evidence, originals) if can_repair else {}
    context["can_repair"] = can_repair
    context["readable"] = {f"E{n}": src["kind"] for n, src in readable.items()}
    read = state.get("review_read")
    if read:
        context["additional_read"] = {k: read[k] for k in ("question", "criterion", "refs")}
    if reread:
        context["reread"] = [f"E{n}" for n in reread]
    plan = (local_plan(state, context, checks[-2], _basis(run, state, evidence), order, protected)
            if not reread and len(checks) >= 2 and checks[-2].get("baseline_id") else None)
    full_context, full_order = context, order
    if plan:
        prior_id = content_id([checks[-2], plan])
        context = local_context(context, plan)
        order = [n for n in order if n not in plan["reused_refs"]]
        audit.update(incremental=plan, skipped=list(order), baseline_review=len(checks)-1)
        emit("trace", f"局部复审 · 核对 {len(plan['blocks'])}/{len(blocks)} 段 · "
             f"沿用已核实原文 {len(plan['reused_refs'])} 条")
    context["form"] = review_form(context)
    instruction = review_instruction(state, context)

    def request_review(send=assess):
        raw = read_record(send(instruction, encode(context)))
        audit["protocol"] = "form" if "coverage" in raw else "legacy"
        if isinstance(raw.get("coverage"), list):
            audit["coverage"] = raw["coverage"]
        if raw.get("verdict") == "REWORK" and raw.get("remaining_checked") is True:
            audit["remaining_checked"] = True
        return bind_review(raw, context)

    def review_batches(reduced=False):
        batches, estimate = review_plan(state, evidence, order, protected, instruction, context,
                                        model_config, reduced=reduced)
        audit["input_estimate"] = estimate
        if len(batches) > 1:
            if not fits(limit, len(batches)):
                raise ReviewSpaceError(f"完整核对引用需要 {len(batches)} 批，剩余时间或调用额度不足。")
            if not fits(limit, len(batches) + 2):
                context.update(readable={}, can_repair=False)
        emit("trace", f"终审原文 · {len(order)} 条 · {len(batches)} 批 · "
             f"节选 {sum(len(row[2]) for row in batches)} 条")
        for index, (refs, body, excerpts) in enumerate(batches, 1):
            limit.check()
            if stamp != fingerprint(run, state, draft, evidence):
                raise ReviewSpaceError("分批审查期间依据或目标发生变化。")
            context["evidence"] = body
            batch = dict(visible=refs, chars=len(body), excerpts=excerpts)

            def send(system, text):
                # A refused dispatch or a provider context error saw no usable input.
                response = assess(system, text)
                audit["batches"].append(batch)
                audit["visible"].extend(refs)
                audit["skipped"] = [n for n in audit["skipped"] if n not in refs]
                if excerpts:
                    audit.setdefault("excerpts", []).extend(excerpts)
                return response

            if index == len(batches):
                return request_review(send)
            rejection = check_batch(send, context, refs, purpose_prompt(state))
            if rejection:
                batch["verdict"] = "REWORK"
                return bind_review(rejection, context) if plan else rejection
            batch["verdict"] = "PASS"
            context.setdefault("prechecked", []).extend(f"E{n}" for n in refs)

    def dispatch():
        try:
            return review_batches()
        except ModelContextLimitError:
            if context.get("prechecked") or not fits(limit, 1):
                raise
            audit["context_retry"] = True
            emit("trace", "模型反馈上下文不足 · 重新按原文段落分配")
            return review_batches(reduced=True)

    try:
        raw = dispatch()
        if plan and raw == {"verdict": "FULL_REVIEW"}:
            if not fits(limit, 1):
                raise ReviewSpaceError("局部复审无法判断全文一致性，余量不足以完整复核。")
            emit("trace", "修改影响超出局部范围 · 重新核对全文")
            audit["local_attempt"] = {k: audit.pop(k) for k in (
                "incremental", "baseline_review", "batches", "input_estimate", "excerpts") if k in audit}
            plan, context, order = None, full_context, full_order
            audit.update(visible=[], skipped=list(order), batches=[])
            context["form"] = review_form(context)
            instruction = review_instruction(state, context)
            raw = dispatch()
        result = scoped_review(state, raw)
        if result is not raw:
            audit["scope_adjusted"] = True
            emit("trace", "忽略与用户方案无关的论文评议")
        if result is None:
            # No relevant edit to make. Only a fresh explicit review can release the same draft.
            limit.check()
            if (audit["skipped"] != missing or not fits(limit, 1) or limit.finish.is_set() or state.get("closing")
                    or any(r.get("refocused") for r in checks)
                    or stamp != fingerprint(run, state, draft, evidence)):
                return withhold(state, publish, emit, "缺少针对用户目标的有效审查。")
            audit["refocused"] = True
            context.update(readable={}, can_repair=repair_available(state, run, limit) and fits(limit, 3))
            instruction += "前次意见偏离用户目标。仅按用户方案的可用性、遗漏和事实准确性重新独立判断，不追加论文评议。"
            result = scoped_review(state, request_review())
            if result is None or result.get("read"):
                return withhold(state, publish, emit, "未获得针对用户目标的有效审查。")
    except (ReviewSpaceError, ModelContextLimitError) as exc:
        reason = str(exc) if isinstance(exc, ReviewSpaceError) else "模型上下文不足，未完成全部引用核对。"
        audit.update(failure="终审上下文", error=reason, verdict="未发布")
        return withhold(state, publish, emit, reason)
    except ReviewFormatError as exc:
        audit.update(failure="记录校验", error=str(exc), verdict="未发布")
        return withhold(state, publish, emit, "记录校验未通过。" + str(exc))
    except Exhausted:
        return withhold(state, publish, emit, "审查额度不足。")
    except Exception as exc:
        limit.check()
        return withhold(state, publish, emit, f"审查无法完成（{type(exc).__name__}）。")
    limit.check()
    if stamp != fingerprint(run, state, draft, evidence):
        return withhold(state, publish, emit, "审查期间依据或目标发生变化，需重新核对。")
    if plan and prior_id != content_id([checks[-2], plan]):
        return withhold(state, publish, emit, "复审期间已核对的段落记录发生变化。")
    # A reused source supports the sealed draft only. It is not a new read permission.
    reused = plan["reused_refs"] if plan and result.get("verdict") == "PASS" else []
    originals.intersection_update(audit["visible"] + reused)
    if result.get("verdict") in ("PASS", "LIMITED") and not originals.issuperset(reread):
        audit.update(verdict="未发布", failure="引用校验", error="上游引用未完成原文回读。")
        return withhold(state, publish, emit, audit["error"])
    reason = result.get("reason")
    reason = reason.strip()[:400] if isinstance(reason, str) else ""
    audit["reason"] = reason
    verdict = result.get("verdict")
    audit["model_verdict"] = verdict if verdict in ("PASS", "LIMITED", "REWORK") else "无效"
    audit["batches"][-1]["verdict"] = audit["model_verdict"]
    if verdict == "REWORK":
        audit["verdict"] = verdict
        stop = review_issues(state, result, blocks, originals)
        audit["issues"] = [i["id"] for i in open_issues(state)]
        reason = reason or "；".join(i["reason"] for i in open_issues(state))[:400]
        audit["reason"] = reason
        if state.get("closing") or limit.finish.is_set():
            return withhold(state, publish, emit, "按当前依据收尾，草稿仍需修订。")
        if stop:
            return withhold(state, publish, emit, stop)
        if state.get("revision_count", 0) < run["policy"]["max_revisions"]:
            if not repair_available(state, run, limit):
                return withhold(state, publish, emit, "余量不足以完成局部修订和独立复审。")
            if result.get("read") not in (None, {}):
                failure = return_to_source(result["read"], state, run, limit, sources, evidence, originals, emit)
                if failure:
                    audit["read_error"] = failure
                    return withhold(state, publish, emit, failure)
            if audit.get("remaining_checked"):
                save_baseline(state, audit, context, _basis(run, state, evidence), result)
            state["revision_count"] = state.get("revision_count", 0) + 1
            state["review_feedback"] = reason
            record(state, "rework", reason)
            emit("trace", f"退回草稿 · {reason}")
            return {"route": "summarize"}
        return withhold(state, publish, emit, "已达修订上限，仍有未解决的审查意见。")
    normalized = (normalize_partition(result, blocks, originals)
                  if len(goals) == len(state["requirements"]) else result)
    if normalized is not result:
        audit["normalized"] = "完整段落分组"
        emit("trace", "校正审查记录 · 从获准段落提取原文引用")
    else:
        normalized = normalize_check_blocks(result, len(blocks))
        if normalized is not result:
            audit["normalized"] = "段落编号"
            emit("trace", "本地校正 · 统一审查段落编号")
    args = goals, blocks, originals, state.get("conflicts")
    application = mode == "apply"
    try:
        try:
            decision = release(normalized, *args, application=application, request=run["question"])
        except ReviewFormatError as exc:
            entries = normalized.get("checks")
            if (plan or verdict not in ("PASS", "LIMITED") or not isinstance(entries, list) or not entries
                    or any(not isinstance(c, dict) or type(c.get("goal")) is not int
                           or c.get("status") not in ("met", "missing") for c in entries)
                    or sorted(c["goal"] for c in entries) != sorted(g["id"] for g in goals)):
                raise
            audit["correction"] = str(exc)
            emit("trace", f"补正审查记录 · {exc}")
            try:
                corrected = repair_metadata(normalized, context, exc, assess)
            except ReviewFormatError:
                raise
            except Exhausted as failure:
                raise ReviewFormatError(f"{exc}剩余额度不足，未补正审查记录。") from failure
            except Exception as failure:
                limit.check()
                raise ReviewFormatError(f"{exc}无法补正审查记录（{type(failure).__name__}）。") from failure
            limit.check()
            if stamp != fingerprint(run, state, draft, evidence):
                return withhold(state, publish, emit, "补正期间依据或目标发生变化，需重新核对。")
            decision = release(corrected, *args, application=application, request=run["question"])
            audit["corrected"] = True
    except ValueError as exc:
        audit["failure"] = "记录校验" if isinstance(exc, ReviewFormatError) else "内容核验"
        audit.update(error=str(exc), verdict="未发布")
        return withhold(state, publish, emit, audit["failure"] + "未通过。" + str(exc))
    verdict = decision["verdict"]
    if read and checked_read_missing(read, decision):
        return withhold(state, publish, emit, "补读问题的获准段落未使用新材料，无法确认已补齐。")
    if decision["excluded"]:
        audit["excluded"] = decision["excluded"]
        emit("trace", "限定交付 · 已隔离存疑段落 " + "、".join(f"B{i}" for i in decision["excluded"]))
    resolved = result.get("resolved")
    resolved = resolved if isinstance(resolved, list) else []
    if verdict == "LIMITED":
        if result.get("issues"):
            review_issues(state, result, blocks, originals)
        for item in open_issues(state):
            if item["id"] in resolved and len(checks) not in item["rounds"]:
                continue
            if not item["block"] or item["block"] in decision["approved"]:
                return withhold(state, publish, emit, "拟交付段落仍有未解决的问题。")
    for issue in open_issues(state):
        if verdict == "PASS" or (issue["id"] in resolved and len(checks) not in issue["rounds"]):
            issue["status"] = "已解决"
    close_conflicts(state, decision["closed"])
    audit["resolutions"] = decision["closed"]
    text, checked = decision["text"], decision["checked"]
    for goal in state["requirements"]:
        goal.update(checked[goal["id"]])
    if verdict == "LIMITED":
        text = "以下只列出已核实的部分。\n\n" + text
        missing = [g["text"] for g in goals if checked[g["id"]]["status"] != "已满足"]
        gap = "、".join(missing) or "完整请求仍有未覆盖的部分"
        if decision["excluded"]:
            gap += "。未交付的存疑段落 " + "、".join(f"B{i}" for i in decision["excluded"])
        state["gap"] = gap
    else:
        state.pop("gap", None)
        state.pop("stop_reason", None)
    audit.update(verdict=verdict, checks=[dict(item, goal=i) for i, item in checked.items()],
                 cited=citations(text))
    # Publication checks the actual draft independently of provisional research findings.
    audit["question_checks"] = [
        dict(question=q["id"], goal=q["goal"], research=q["status"], version=q.get("version", 0),
             refs=q.get("refs", []), release=checked[q["id"]]["status"],
             blocks=checked[q["id"]].get("blocks", []), release_refs=checked[q["id"]].get("refs", []))
        for q in state.get("questions", []) if q["id"] in checked]
    state["delivery_view"]["cited"] = citations(text)
    state["delivery_view"]["paragraphs"] = paragraph_sources(blocks, checked, decision["approved"], evidence)
    state["quality"] = "主张已核实" if verdict == "PASS" else "部分核实"
    enter_path(state, "result")
    state["approval"] = dict(verdict=verdict, snapshot=fingerprint(run, state, draft, evidence),
                             answer_id=content_id(text), cited=citations(text))
    record(state, "approve", verdict)
    emit("trace", "独立审查 · " + ("全部通过" if verdict == "PASS" else "限定通过"))
    emit("trace_scope", "result")
    return {"route": "deliver", "summary": text}
