"""Project the actual plan, branch states and review passes into one execution graph."""


from .dependencies import dependencies, task_layers
from .evidence_context import quality_text
from .path_events import supplement_evidence, supplement_summary


def _draft_returns(state, visits):
    # REWORK can be denied by a closing request or an exhausted revision budget.
    if "path_transitions" in state:
        return sum("audit" in sources for sources in visits.get("draft", []))
    # Legacy snapshots publish on entry to review, before appending that audit.
    reviewed = state.get("final_reviews", [])
    step = state.get("path_step")
    returned = (state.get("publication") or {}).get("verdict") == "REVISED" or step == "draft" or (step == "audit" and not state.get("withheld") and
                                   state.get("phase") != "未发布")
    count = sum(r.get("verdict") == "REWORK" for r in (reviewed if returned else reviewed[:-1]))
    return min(count, state.get("revision_count", count))


def execution_path(run):
    state = run.get("workflow") or {}
    step = state.get("path_step")
    if not step:
        return []
    live = run["status"] == "运行中"
    pending = "待执行" if live else "未启动"
    current = "执行中" if live else run["status"]
    rows = []
    visits = {}
    for entry in state.get("path_transitions", []):
        visits.setdefault(entry["target"], []).append(entry["sources"])

    def add(nodes):
        parents = [n["id"] for n in rows[-1]] if rows else []
        for node in nodes:
            node.setdefault("depends_on", parents)
            if "path_transitions" in state:
                node["visits"] = visits.get(node["id"], [])
        rows.append(nodes)

    def main(identifier, title, label, status):
        add([dict(id=identifier, label=label, title=title, agent="主 Agent", status=status)])

    tasks = state.get("tasks", [])
    main("plan", "制定计划", "P", current if step == "plan" else "已完成")
    graph = dependencies(tasks)
    reviews = state.get("reviews", [])
    delegated = {r["spawned"] - 1 for r in reviews if r.get("spawned")}
    delegated.update(n-1 for r in reviews for n in r.get("next_tasks", []))
    # A batch check joins dispatched inputs, not every planned descendant.
    dispatched = set(state.get("batch") or [])
    dispatched.update(n for review in reviews for n in review.get("batch", []))
    deferred = {}
    original_refs = {}
    for review in reviews:
        for revision in review.get("revisions", []):
            if "previous" in revision:
                original_refs.setdefault(revision["task"]-1, revision["previous"])
    for layer in task_layers(tasks, batches=False):
        branches = []
        for i in layer:
            task = tasks[i]
            status = task["status"]
            if task.get("reused_from"):
                status = "已复用"
            elif status == "执行中":
                status = current
            elif status == "待执行":
                status = pending
            tag = chr(65 + i)
            parents = graph[i]
            detail = "依赖 " + "、".join(chr(65+p) for p in parents) if parents else "独立取证"
            if task.get("input_needs"):
                detail += " · " + "、".join(task["input_needs"].values())
            cited = original_refs.get(i, task.get("cited"))
            if cited:
                detail += " · 引用 " + "、".join(f"E{n}" for n in cited)
            branches.append(dict(id=f"task-{i+1}", label=tag, title=task["title"],
                                 agent=task.get("owner") or task.get("role") or f"研究 Agent {tag}", status=status, task=i,
                                 data_inputs=[f"task-{p+1}" for p in parents],
                                 depends_on=[f"task-{p+1}" for p in parents] or ["plan"],
                                 grouped=len(layer)>1, detail=detail,
                                 reused_from=task.get("reused_from")))
            if dispatched and status == pending and i+1 not in dispatched and i not in delegated:
                branches[-1]["awaiting_batch"] = True
            if i in original_refs:
                branches[-1]["refs"] = original_refs[i]
        deferred.update({b["task"]: b for b in branches if b["task"] in delegated})
        branches = [b for b in branches if b["task"] not in delegated]
        if branches:
            for node in branches:
                node["grouped"] = len(branches) > 1
            add(branches)

    def review_inputs():
        required = {p for i, parents in enumerate(graph) if i not in delegated for p in parents}
        return [f"task-{i+1}" for i in range(len(tasks)) if i not in required | delegated]

    if not reviews and tasks:
        main("check-1", "汇合评估", "评", pending)
        rows[-1][0]["depends_on"] = [f"task-{n}" for n in sorted(dispatched)] or review_inputs()
    known_tasks = set()
    for i, review in enumerate(reviews, 1):
        identifier = review["id"]
        status = current if step == identifier else "需补查" if review.get("followup") else "已完成"
        main(identifier, "汇合评估" if i == 1 else "再次评估", f"评{i}", status)
        check = rows[-1][0]
        if i == 1:
            check["depends_on"] = review_inputs()
        if review.get("batch"):
            check["depends_on"] = [f"task-{n}" for n in review["batch"]]
        # Use the decision snapshot rather than today's task statuses. A later
        # dispatch must never retroactively become an input to an earlier check.
        previous = reviews[i-2] if i > 1 else {}
        known_tasks.update(review.get("batch", []))
        if previous.get("spawned"):
            known_tasks.add(previous["spawned"])
        for sources in visits.get(identifier, []):
            known_tasks.update(int(p[5:]) for p in sources if p.startswith("task-") and p[5:].isdigit())
        recorded = review.get("input_tasks", (review.get("inputs") or {}).get("tasks"))
        if recorded is not None:
            known_tasks = {int(n) for n in recorded if str(n).isdigit()}
        check["data_inputs"] = [f"task-{n}" for n in sorted(known_tasks) if 1 <= n <= len(tasks)]
        if previous.get("followup") and not review.get("batch"):
            check["data_inputs"].extend([previous["id"], f"extra-{i-1}"])
        elif review.get("reused"):
            check["data_inputs"].append(review["reused"])
        check["agent"] = "主 Agent"
        check["detail"] = review.get("reason") or review.get("gap") or review.get("assessment", "")[:180]
        if review.get("spawned"):
            node = deferred[review["spawned"] - 1]
            node.update(depends_on=[identifier], grouped=False)
            add([node])
        if review.get("followup"):
            key = f"extra-{i}"
            fresh, reopened, count = supplement_evidence(review)
            finished = any(k in review for k in ("added", "added_refs", "new_refs", "reopened_refs"))
            status = ("已完成" if count or reopened else "无新增") if finished else (
                current if step == key else pending)
            tag = chr(64+review["target"]) if review.get("target") else ""
            main(key, ("定向补查 · " + tag) if tag else "定向补查", f"补{i}", status)
            extra = rows[-1][0]
            extra.update(added=count, reopened=len(reopened), added_refs=fresh,
                         reopened_refs=reopened, review=i, data_inputs=[],
                         evidence_summary=supplement_summary(review) if finished else "")
            if tag:
                extra["target_id"] = f"task-{review['target']}"
                extra["data_inputs"] = [extra["target_id"]]
            revisions = review.get("revisions", [])
            detail = supplement_summary(review, identifiers=True) if finished else ""
            if revisions:
                detail += " · 重做 " + "、".join(chr(64+r["task"]) + ("" if r["accepted"] else "（保留原发现）") for r in revisions)
            if review.get("skipped_revisions"):
                detail += " · 沿用 " + "、".join(chr(64+n) for n in review["skipped_revisions"])
            rows[-1][0]["detail"] = detail or review.get("query", "")
            if finished:
                extra["refs"] = list(dict.fromkeys([*review.get("new_refs", []), *fresh, *reopened]))
            first_revision = len(rows)
            for change in revisions:
                n = change["task"]
                main(f"revise-{i}-{n}", "重做 · " + tasks[n-1]["title"], "重" + chr(64+n),
                     "已完成" if change["accepted"] else "未采纳")
                rows[-1][0].update(agent=tasks[n-1].get("role", "资料研究"), changed=change.get("changed", change["accepted"]))
                before = "、".join(f"E{v}" for v in change.get("previous", [])) or "无"
                after = "、".join(f"E{v}" for v in change["cited"])
                rows[-1][0].update(detail=f"引用 {before} → {after}" if change["accepted"] else "保留原发现",
                                   task=n-1, refs=change["cited"] if change["accepted"] else change.get("previous", []))
            if i == len(reviews):
                for pos in state.get("pending_revision", []):
                    key = f"revise-{i}-{pos+1}"
                    main(key, "重做 · " + tasks[pos]["title"], "重" + chr(65+pos),
                         current if pos in state.get("active_revisions", []) or
                         ("active_revisions" not in state and step == key) else pending)
                    rows[-1][0].update(agent=tasks[pos].get("role", "资料研究"), task=pos)
            # Attempt order is not a dependency. Parallel calls may finish out of order.
            attempts = {row[0]["task"]: row[0] for row in rows[first_revision:]}
            extra["revisits_target"] = (review.get("target") or 0) - 1 in attempts
            for pos, node in attempts.items():
                node["review"] = i
                node["depends_on"] = [attempts[p]["id"] for p in graph[pos] if p in attempts] or [f"extra-{i}"]
        if review.get("next_tasks"):
            scheduled = [deferred[n-1] for n in review["next_tasks"]]
            for node in scheduled:
                node.update(depends_on=[rows[-1][0]["id"]], grouped=len(scheduled)>1)
            add(scheduled)
    if tasks and state.get("requirements"):
        reviewed = state.get("final_reviews", [])
        published = state.get("publication")
        drafting = step == "draft"
        count = _draft_returns(state, visits)
        main("draft", "综合草稿", "稿", current if drafting else "已完成" if reviewed or step in ("audit", "result") else pending)
        if count:
            rows[-1][0]["caption"] = f"第 {count} 次修订"
        status = current if step == "audit" else "需修订" if count and drafting else "已完成" if published or step == "result" else pending
        if step == "audit" and state.get("phase") == "未发布":
            status = "未通过"
            if (reviewed and reviewed[-1].get("failure") == "记录校验"
                    and reviewed[-1].get("model_verdict") in ("PASS", "LIMITED")):
                status = "记录异常"
        main("audit", "独立审查", "审", status)
        rows[-1][0].update(agent="独立审查", detail=state.get("withheld") or
                          (reviewed[-1].get("reason", "") if reviewed else "核对原始请求、草稿和证据"))
        if count:
            reasons = [r.get("reason", "") for r in reviewed if r.get("verdict") == "REWORK"][:count]
            rows[-1][0]["draft_returns"] = dict(count=count, reasons=reasons)
            if step == "audit" and status == "执行中":
                rows[-1][0].update(caption="复审", detail=f"正在复审第 {count} 次修订稿")
        delivery = published or state.get("approval") or {}
        status = "已完成" if published else current if step == "result" else pending
        if step == "result" and state.get("withheld"):
            status = "未发布"
        title = {"LIMITED": "限定交付", "REVISED": "交付修订稿"}.get(delivery.get("verdict"), "发布成果")
        main("result", title, "终", status)
        rows[-1][0]["detail"] = quality_text(state)
    elif tasks:
        main("result", "综合与交付", "终", current if step == "result" else pending)
        rows[-1][0]["detail"] = quality_text(state)
    return rows


def dependency_view(layers):
    """Fold attempts onto stable cards without altering the event log or scheduler DAG."""
    columns, returns, cards, aliases = [], [], {}, {}
    for layer in layers:
        column = []
        for item in layer:
            key = item["id"]
            node = dict(item, depends_on=list(dict.fromkeys(aliases.get(p, p) for p in item["depends_on"])))
            if key.startswith("extra-"):
                target = node.get("target_id")
                check = cards[node["depends_on"][0]]
                if target in cards and node["revisits_target"]:
                    aliases[key] = check["id"]
                    node["source_id"] = check["id"]
                    returns.append(node)
                    continue
                # Supplementing a collection can lead straight to reassessment.
                # A return arrow would imply a second execution of the task.
                node.pop("target_id", None)
                tag = cards[target]["label"] if target in cards else "全局"
                check.update(status="已完成", title=f"评估 · 需补查 {tag}")
                node.update(title=f"定向补查 {tag}", input_text=node["evidence_summary"])
                if node["status"] == "无新增":
                    node["caption"] = "无新增"
            if key.startswith("revise-"):
                original = f"task-{node['task']+1}"
                task = cards[original]
                task.update(trace_id=key, status=node["status"], attempt=task.get("attempt", 1)+1,
                            changed=node.get("changed"), detail=node.get("detail", task["detail"]))
                task.setdefault("attempt_ids", []).append(key)
                task["review"] = node["review"]
                # The next assessment follows the task outputs, never the last log entry.
                aliases[key] = node["depends_on"][0]
                continue
            if key.startswith("check-") and len(node["depends_on"]) == 1:
                parent = node["depends_on"][0]
                if parent.startswith("extra-"):
                    node["title"] = "补查后复评"
                if parent.startswith("check-") and item["depends_on"][0].startswith("revise-"):
                    check = cards[parent]
                    check.update(trace_id=key, status=node["status"], detail=node.get("detail", ""),
                                 data_inputs=node.get("data_inputs", []))
                    check.setdefault("attempt_ids", []).append(key)
                    aliases[key] = parent
                    continue
            column.append(node)
            cards[key] = node
        if column:
            columns.append(column)

    for link in returns:
        check = cards[link["source_id"]]
        check["label"] = "评"
        if (check.get("trace_id", check["id"]) == f"check-{link['review']}"
                and check["status"] == "需补查"):
            check.update(status="待执行", caption="复评")
        if check.get("attempt_ids"):
            check["caption"] = "复评"
    for task in cards.values():
        if "attempt" in task and task["status"] == "待执行":
            waiting = [cards[p]["label"] for p in task["depends_on"]
                       if cards[p]["status"] in ("待执行", "执行中")]
            if waiting:
                task["caption"] = "等待 " + "、".join(waiting)
    audit = cards.get("audit", {})
    feedback = audit.get("draft_returns")
    if feedback:
        caption = f"退回草稿 · 第 {feedback['count']} 次"
        returns.append(dict(id="return-draft", source_id="audit", target_id="draft",
                            trace_id="audit", label="退", title=caption, caption=caption,
                            agent=audit["agent"], status=cards["draft"]["status"],
                            detail="\n".join(f"第 {i} 次 · {reason}" for i, reason in enumerate(feedback["reasons"], 1))))

    _project_transitions(layers, cards, returns)
    _place_pending_batches(columns)
    # Keep data dependencies independent of control edges and folded visits.
    for key, node in cards.items():
        sources = dict.fromkeys(aliases.get(p, p) for p in node.get("data_inputs", []))
        inputs = node["data_inputs"] = [p for p in sources if p in cards and p != key]
        if inputs and not key.startswith("extra-"):
            labels = " · ".join(cards[p]["label"] for p in inputs)
            node["input_text"] = "输入  " + labels
            node["detail"] = "\n".join(filter(None, (node.get("detail"), node["input_text"])))
    return columns, returns


def _place_pending_batches(columns):
    """Keep the undispatched plan below the latest decision, without editing the trace."""
    future = {n["id"] for row in columns for n in row if n.get("awaiting_batch") and not n.get("traversed")}
    if not future:
        return
    # The coordinator moves a task after the deciding review only at dispatch.
    # Until then keep its preview (and descendants) before the writing phase.
    end = next((i for i, row in enumerate(columns) if row[0]["id"] in ("draft", "result")), len(columns))
    scheduled, planned = [], []
    for row in columns[:end]:
        current = [n for n in row if n["id"] not in future]
        waiting = [n for n in row if n["id"] in future]
        if current:
            scheduled.append(current)
        if waiting:
            planned.append(waiting)
    frontier = [n["id"] for n in scheduled[-1]]
    for row in planned:
        for node in row:
            # The review stands in for the completed batch. Original task inputs
            # remain in the tooltip and the scheduler's dependency graph.
            node["depends_on"] = [p for p in node["depends_on"] if p in future] or frontier
    tail = columns[end:]
    if tail and not tail[0][0].get("traversed"):
        parents = {p for row in planned for node in row for p in node["depends_on"]}
        tail[0][0]["depends_on"] = [n["id"] for row in planned for n in row if n["id"] not in parents]
    columns[:] = scheduled + planned + tail


def _project_transitions(layers, cards, returns):
    """Keep historical edges, but animate only inputs of the current attempt."""
    visible = {alias: n["id"] for n in cards.values() for alias in n.get("attempt_ids", [])}
    feedback = {(link["source_id"], link["target_id"]) for link in returns}
    for layer in layers:
        for item in layer:
            if "visits" not in item:
                continue
            key = visible.get(item["id"], item["id"])
            node = cards.get(key)
            if node is None:
                continue
            traversed = node.setdefault("traversed", [])
            for sources in item["visits"]:
                inputs = [visible.get(p, p) for p in sources]
                traversed.extend(p for p in inputs if p not in traversed)
                if node.get("trace_id", key) == item["id"]:
                    node["entered_from"] = inputs
    for key, node in cards.items():
        # With recorded dispatches, the inferred layout edge can be stale
        # (e.g. advancing after a supplement that found nothing). Keep the
        # plan only for unvisited steps or when only a return was recorded.
        parents = [p for p in node.get("traversed", []) if p in cards and p != key and (p, key) not in feedback]
        if parents:
            node["depends_on"] = parents


def trace_payload(run):
    nodes = [node for layer in execution_path(run) for node in layer]
    owners = run.get("trace_nodes", {})
    state = run.get("workflow") or {}
    return dict(version=3 if state.get("requirements") else 2,
                requirements=state.get("requirements", []), decisions=state.get("decisions", []),
                contract=state.get("contract"), issue_ledger=state.get("issue_ledger", []),
                revision_history=state.get("revision_history", []),
                final_reviews=state.get("final_reviews", []), publication=state.get("publication"),
                usage=state.get("usage"), session_id=run.get("session_id"), epoch=run.get("epoch"),
                plan_version=state.get("plan_version"), abilities=state.get("abilities"),
                conflicts=state.get("conflicts", []), withheld=state.get("withheld"),
                quality=state.get("quality"), claims=state.get("claims", []),
                reviews=state.get("reviews", []), delivery_view=state.get("delivery_view"), run_id=run["id"], task_id=run.get("task_id", run["id"]),
                parent_run_id=run.get("parent"), status=run["status"], question=run["question"],
                transitions=state.get("path_transitions", []), nodes=nodes, events=[
                    dict(timestamp=stamp, message=message, node_id=owners.get(str(i)),
                         usage=run.get("trace_usage", {}).get(str(i), {}))
                    for i, (stamp, message) in enumerate(run["trace"])])
