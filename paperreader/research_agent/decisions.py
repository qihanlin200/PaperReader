"""Validated planning, ownership and bounded follow-up for the research coordinator."""
import re

from .dependencies import dependencies, affected_tasks, task_layers
from .delivery import citation_only, design_only, example_only, paper_only, purpose, source_constraint
from .inquiry import clean, open_questions
from .catalog import catalog_window, document_ids
from .paper_reading import reading_requests
from .storage import content_id


def record(state, action, reason, **fields):
    decisions = state.setdefault("decisions", [])
    decisions.append(dict(step=len(decisions) + 1, plan=state.get("plan_version", 1),
                          action=action, reason=reason[:350], **fields))


def valid_plan(plan, sources, maximum, *, question=""):
    visible = {str(i) for i, _ in catalog_window(sources, question)}
    entries = plan.get("tasks")
    if not isinstance(entries, list) or not 1 <= len(entries) <= maximum:
        return False
    for i, item in enumerate(entries):
        if not isinstance(item, dict) or not all(
                isinstance(item.get(k), str) and item[k].strip() for k in ("title", "question")):
            return False
        parents = item.get("depends_on", list(range(1, i + 1)))
        docs = item.get("documents", [])
        if (not isinstance(parents, list) or any(type(p) is not int or not 1 <= p <= i for p in parents)
                or not isinstance(docs, list) or any(str(d) not in visible for d in docs)):
            return False
        try:
            reading_requests(item, sources)
        except ValueError:
            return False
        if any(str(a["document"]) not in visible for a in item.get("reads", [])):
            return False
    goals = plan.get("goals")
    if goals is None:
        return True  # A single goal is also valid for small tasks and restored plans.
    if not isinstance(goals, list) or not 1 <= len(goals) <= 8 or not all(
            isinstance(g, dict) and all(isinstance(g.get(k), str) and g[k].strip()
                                        for k in ("text", "verify")) for g in goals):
        return False
    required = set(range(1, len(goals) + 1))
    assigned = set()
    for entry in entries:
        ids = entry.get("goals", sorted(required) if len(entries) == 1 else [])
        if not isinstance(ids, list) or not ids or any(type(i) is not int or i not in required for i in ids):
            return False
        assigned.update(ids)
    return assigned == required


def contract(run, state, plan):
    if not state.get("requirements"):
        goals = plan.get("goals") or [dict(text=run["question"], verify="覆盖原始请求并标明依据与局限")]
        state["requirements"] = [
            dict(id=i, text=g["text"][:500], verify=g["verify"][:400],
                 kind=g.get("kind") if g.get("kind") in ("mechanism", "implementation", "experiment", "execution") else "analysis",
                 status="待核对", refs=[]) for i, g in enumerate(goals, 1)]
    state["request"] = run["question"]
    state.setdefault("plan_version", 1)
    # Resuming skips the planner, so apply the same scope check to saved goals.
    for goal in state["requirements"]:
        if citation_only(run, state, goal):
            kind, label = "analysis", "原文出处标注"
        elif source_constraint(run, state, goal):
            kind, label = "implementation", "本地只读范围约束"
        elif design_only(run, state, goal) or example_only(run, state, goal):
            kind, label = "implementation", "方案设计或示例"
        else:
            continue
        goal["kind"] = kind
        state.pop("goal_version", None)
        record(state, "scope", f"目标 {goal['id']} 为{label}，用户未要求实测。")
    state.setdefault("goal_version", content_id([run["question"], state["requirements"]]))
    state.setdefault("conflicts", [])
    policy = run.get("policy", {})
    state["contract"] = dict(
        request=run["question"], purpose=purpose(state),
        goals=[{k: g[k] for k in ("id", "text", "kind", "verify")} for g in state["requirements"]],
        constraints=["仅用可回读原文支持论文结论", "区分原文、推断和未验证建议", "未实际执行不得声明实测"],
        sources=state.get("source", "mixed"), paper_search=bool(run.get("paper_search")),
        web_search=bool(run.get("web_search")),
        limits={k: v for k, v in policy.items() if k.startswith("max_")})
    if state.get("delivery"):
        state["contract"]["delivery"] = state["delivery"]
    tasks = state["tasks"]
    graph = dependencies(tasks)
    for i, task in enumerate(tasks):
        task.setdefault("node_id", f"task-{i+1}")
        task.setdefault("attempt", 0)
        task.setdefault("owner", "主 Agent" if len(tasks) == 1 else f"{task.get('role', '研究')} {chr(65+i)}")
        task["inputs"] = [f"task-{j+1}" for j in graph[i]]
    record(state, "resume" if run.get("parent") else "plan",
           "按明确的前置输入分配调查" if len(tasks)>1 else "单个问题由主 Agent 自行处理",
           nodes=[t["node_id"] for t in tasks])


def update_findings(state):
    """Evidence evaluation is provisional. Only publication changes a goal to satisfied."""
    state["conflicts"] = [dict(task=c["task"], claim=c["claim"], refs=c["refs"])
                          for c in state.get("claims", []) if c["support"] == "冲突"]
    for g in state.get("requirements", []):
        claims = [c for c in state.get("claims", []) if g["id"] in state["tasks"][c["task"]-1].get("goals", [g["id"]])]
        g["refs"] = sorted({r for c in claims for r in c["refs"]})
        g["status"] = ("冲突" if any(c["support"] == "冲突" for c in claims)
                       else "待审查" if claims and all(c["support"] == "直接支持" for c in claims)
                       else "缺证")


def remaining_calls(limit):
    if not hasattr(limit, "allowance"):
        return float("inf")
    return limit.allowance.policy["max_model_calls"] - limit.allowance.snapshot()["model_calls"]


def decision_inputs(state, run, evidence, view):
    """Fingerprint what can change a decision, excluding call balance and trace metadata."""
    spans = {entry["ref"]: entry["spans"] for entry in view.get("excerpts", [])}
    materials = {str(n): content_id([evidence[n-1].get("id"), evidence[n-1].get("page"),
                                     evidence[n-1].get("level"), evidence[n-1]["text"],
                                     evidence[n-1].get("calculated"), spans.get(n)])
                 for n in view["visible"]}
    tasks, pending = {}, {}
    for i, t in enumerate(state["tasks"], 1):
        fields = ["status", "question", "query", "goals", "documents", "reads", "answer", "cited",
                  "refs", "reading_notes", "error", "depends_on"]
        values = [t.get(k) for k in fields]
        values.append(t.get("material_view", {}).get("omitted_pages"))
        group = pending if t.get("status") == "待执行" else tasks
        group[str(i)] = content_id(values)
    return dict(materials=materials, tasks=tasks, pending=pending,
                request=content_id([run.get("question"), state.get("goal"), state.get("focus"),
                                    state.get("goal_version"), purpose(state), state.get("delivery"),
                                    state.get("subject"), state.get("frame"), state.get("synthesis_steps"),
                                    [s for s in state.get("source_checks", []) if str(s["ref"]) in materials]]),
                conflicts=content_id(state.get("conflicts", [])),
                questions=content_id([state.get("requirements"), state.get("questions")]),
                missed=state.get("missed_query", ""))


def decision_delta(previous, current):
    def changed(key):
        old = previous.get(key, {})
        return [int(i) for i, digest in current[key].items() if digest != old.get(i)]

    return dict(materials=changed("materials"), tasks=changed("tasks"),
                pending=list(map(int, current["pending"])),
                changes=[key for key in ("request", "pending", "conflicts", "questions", "missed")
                         if previous.get(key) != current[key]])


def fits(limit, calls):
    return remaining_calls(limit) >= calls and (not hasattr(limit, "time_for") or limit.time_for(calls))


def supplement_budget(state, run):
    cap = min(run.get("workflow_profile", {}).get("max_supplements", 1),
              run.get("policy", {}).get("max_supplements", 2))
    return max(0, cap - state.get("supplement_count", 0))


def can_branch(tasks, run):
    return (len(tasks) < run.get("workflow_profile", {}).get("max_tasks", 5)
            and all("depends_on" in t for t in tasks))


def pending_batch(state):
    if not state.get("batch_decisions"):
        return []
    tasks = state["tasks"]
    graph = dependencies(tasks)
    for layer in task_layers(tasks, batches=False):
        pending = []
        for i in layer:
            if tasks[i]["status"] != "待执行":
                continue
            if any(tasks[j]["status"] != "已完成" for j in graph[i]):
                tasks[i]["status"] = "受阻"
                record(state, "blocked", "上游未完成，不派发依赖任务", target=i+1)
            else:
                pending.append(i)
        if pending:
            return pending
    return []


def advance(state, result, emit, limit):
    """Only adapt local work that has not been dispatched. Dependencies and scope stay fixed."""
    batch = pending_batch(state)
    if not batch or state.get("closing"):
        return False
    defer = result.get("defer")
    if state.get("focus") and isinstance(defer, list) and not state.get("frame", {}).get("inventory"):
        tasks = state["tasks"]
        for n in defer:
            if type(n) is int and 1 <= n <= len(tasks) and tasks[n-1]["status"] == "待执行":
                paused = [i for i in affected_tasks(tasks, n-1) if tasks[i]["status"] == "待执行"]
                for i in paused:
                    tasks[i]["status"] = "已跳过"
                state["plan_version"] += 1
                record(state, "defer", state["focus"], tasks=[i+1 for i in paused])
                emit("trace", "按用户最新重点暂停 · " + tasks[n-1]["title"])
        batch = pending_batch(state)
        if not batch:
            return False
    if not fits(limit, sum(not state["tasks"][i].get("collect_only") for i in batch) + 3):
        state["stop_reason"] = "余量不足以执行下一批并完成决策、成文与终审"
        return False
    change = result.get("redirect")
    if isinstance(change, dict) and type(change.get("task")) is int:
        i = change["task"] - 1
        if i in batch:
            task = state["tasks"][i]
            question, query = clean(change.get("question"), 600), clean(change.get("query"), 350)
            if (question and query and not task.get("web") and not task.get("checkpoint")
                    and not paper_only(state, change, "question")):
                state["plan_version"] += 1
                record(state, "redirect", clean(result.get("reason")) or question,
                       target=i+1, previous=task["question"], question=question)
                task.update(question=question, query=query, reads=[])
                emit("trace", f"调整待查问题 · {task['title']} · {question}")
    review = state["reviews"][-1]
    review["next_tasks"] = [i+1 for i in batch]
    record(state, "continue", clean(result.get("reason")) or "继续必要调查", tasks=review["next_tasks"])
    return True


def followup(state, run, result, target, gap, query, emit, *, sources=(), limit=None, request=None):
    """Choose one bounded action. A claim audit alone cannot close a question."""
    tasks = state["tasks"]
    reviews = state.get("reviews") or [{}]
    review = reviews[-1]
    action = result.get("action", "search")
    reason = clean(result.get("reason")) or gap
    impact, gain = clean(result.get("impact")), clean(result.get("gain"))
    review.update(proposal=clean(action), reason=reason, impact=impact, gain=gain)
    missing = open_questions(state) if state.get("tracking_questions") else []
    pending = pending_batch(state)

    def end(why, *, allow_pending=False):
        if allow_pending and advance(state, result, emit, limit):
            return "continue"
        why = state.get("stop_reason") or why
        state["stop_reason"] = review["stop_reason"] = why
        record(state, "draft", why, unanswered=[q["id"] for q in missing])
        emit("trace", "结束调查 · " + why)
        return "summarize"

    if state.get("closing"):
        return end("用户要求按现有依据收尾")
    audit = purpose(state) == "paper_review"
    complete = state.get("tracking_questions") and not missing and not state.get("conflicts")
    must_continue = not complete or state.get("frame", {}).get("inventory")
    if not audit and result.get("gap_kind") == "paper_review":
        return end("评审参考论文不会改变本轮答案", allow_pending=must_continue)
    if action == "finish":
        if not reason:
            reason = "已能回答用户的问题" if complete else "已无影响答案的可行调查"
            review["reason"] = reason
        return end(reason, allow_pending=must_continue)
    if not audit and complete and not gap and not pending:
        return end("已能回答用户的问题")
    if state["quality"] == "主张已核实" and not missing:
        return end("必要判断已有直接依据，停止扩展" if audit else "已收集回答所需材料", allow_pending=bool(pending))
    if action == "continue" or not query:
        return end(reason or "没有可行的新调查路径", allow_pending=True)
    if action not in ("search", "deepen", "broaden", "counterexample"):
        return end("未识别调查动作", allow_pending=True)
    if impact == "低" or (gain == "低" and not (action == "counterexample" and impact == "高")):
        return end("继续调查预计不会改变答案", allow_pending=True)
    if target is not None and tasks[target-1].get("status") == "待执行":
        return end("优先完成原定调查", allow_pending=True)
    if action in ("deepen", "broaden", "counterexample") and not target:
        return end("缺少可定位的责任任务", allow_pending=True)

    ids = []
    if action == "broaden":
        docs = result.get("documents")
        if isinstance(docs, list) and docs:
            ids = document_ids(docs, sources, question=run["question"])
        if not ids or len(ids) != len(docs) or request:
            return end("横向调查未指定有效的授权资料", allow_pending=True)
    branch = (action in ("broaden", "counterexample") and not request and target
              and tasks[target-1].get("status") == "已完成"
              and can_branch(tasks, run))
    if action == "broaden" and not branch:
        return end("没有可用的横向调查名额", allow_pending=True)
    normalized = re.sub(r"\W+", "", query.casefold())
    key = content_id([target, request or normalized, sorted(ids)])
    attempts = state.setdefault("investigations", [])
    # Reserve a fresh decision, synthesis and independent review before extending.
    collect_only = bool(branch and action == "broaden" and tasks[target-1].get("collect_only"))
    costs = 0
    if branch:
        costs = 0 if collect_only else 1
    elif target:
        costs = sum(tasks[i].get("status") == "已完成" and not tasks[i].get("collect_only")
                    for i in affected_tasks(tasks, target-1))
    if not supplement_budget(state, run):
        return end("已达补查上限", allow_pending=True)
    if not normalized or key in attempts or content_id([target, normalized]) in attempts:
        return end("阻止重复调查", allow_pending=True)
    if state.get("no_gain", 0) >= 2:
        return end("连续调查无新增", allow_pending=True)
    if not fits(limit, costs + 3):
        return end("保留成文与终审额度，停止补查", allow_pending=True)
    attempts.append(key)
    emit("trace", "下一步 · " + (reason or query))
    if branch:
        n = len(tasks)+1
        task = tasks[target-1]
        horizontal = action == "broaden"
        label = "横向对照" if horizontal else "核对反例"
        tasks.append(dict(title=label + " · " + task["title"][:48],
                          role="资料研究" if horizontal else "反例检索", question=gap or query,
                          query=query, depends_on=[] if horizontal else [target],
                          web=False, collect_only=collect_only, documents=ids or task.get("documents", []),
                          goals=list(task["goals"]), node_id=f"task-{n}", owner=f"{label} {chr(64+n)}",
                          inputs=[] if horizontal else [task["node_id"]], attempt=0,
                          status="待执行", refs=[], answer=""))
        state["plan_version"] += 1
        state["supplement_count"] = state.get("supplement_count", 0)+1
        if collect_only:
            tasks[-1]["compare_with"] = target
        review["spawned"] = n
        state["path_step"] = "tasks"
        record(state, "delegate", reason, target=target, node=n, direction=action, documents=ids)
        emit("trace", f"调整计划 · 新增{label} {chr(64+n)}")
        return "subtask"
    state.update(followup_query=query, followup_target=target,
                 followup_local=action in ("deepen", "counterexample"))
    if request:
        state["followup_read"] = request
    record(state, "search", reason, target=target, direction=action, query=query)
    return "supplement"
