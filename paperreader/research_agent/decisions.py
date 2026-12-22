"""Validated planning, ownership and bounded follow-up for the research coordinator."""
import re

from .dependencies import dependencies
from .storage import content_id


def record(state, action, reason, **fields):
    decisions = state.setdefault("decisions", [])
    decisions.append(dict(step=len(decisions) + 1, plan=state.get("plan_version", 1),
                          action=action, reason=reason[:350], **fields))


def valid_plan(plan, sources, maximum):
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
                or not isinstance(docs, list) or any(str(d) not in {str(n+1) for n in range(min(len(sources), 24))}
                                                     for d in docs)):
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
    state.setdefault("goal_version", content_id([run["question"], state["requirements"]]))
    state.setdefault("conflicts", [])
    policy = run.get("policy", {})
    state["contract"] = dict(
        request=run["question"],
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


def followup(state, run, result, target, gap, query, emit):
    """Never extend a solved goal merely because another channel is available."""
    profile = run.get("workflow_profile", {})
    if state.get("closing"):
        state["stop_reason"] = "用户要求按现有依据收尾"
        record(state, "draft", state["stop_reason"])
        return "summarize"
    if state["quality"] == "主张已核实":
        record(state, "draft", "必要判断已有直接依据，停止扩展")
        return "summarize"
    if not query:
        record(state, "draft", gap or "没有可行的新调查路径")
        return "summarize"
    normalized = re.sub(r"\W+", "", query.casefold())
    key = content_id([target, normalized])
    attempts = state.setdefault("investigations", [])
    if state.get("supplement_count", 0) >= profile.get("max_supplements", 1):
        state["stop_reason"] = "已达补查上限"
    elif not normalized or key in attempts:
        state["stop_reason"] = "阻止重复调查"
    elif state.get("no_gain", 0) >= 2:
        state["stop_reason"] = "连续调查无新增"
    else:
        tasks = state["tasks"]
        attempts.append(key)
        # Only append a bounded leaf to an already validated graph. Never accept
        # a replacement graph or an arbitrary wait edge from a specialist.
        if (result.get("action") == "counterexample" and target
                and tasks[target-1].get("status") == "已完成"
                and len(tasks) < profile.get("max_tasks", 5)
                and all("depends_on" in t for t in tasks)):
            n = len(tasks)+1
            task = tasks[target-1]
            tasks.append(dict(title="核对反例 · " + task["title"][:48], role="反例检索",
                              question=gap or query, query=query, depends_on=[target],
                              web=bool(run.get("academic")), documents=task.get("documents", []),
                              goals=list(task["goals"]), node_id=f"task-{n}", owner=f"反例检索 {chr(64+n)}",
                              inputs=[task["node_id"]], attempt=0, status="待执行", refs=[], answer=""))
            state["plan_version"] += 1
            state["supplement_count"] = state.get("supplement_count", 0)+1
            state["reviews"][-1]["spawned"] = n
            state["path_step"] = "tasks"
            record(state, "delegate", gap, target=target, node=n)
            emit("trace", f"调整计划 · 新增反例检索 {chr(64+n)}")
            return "subtask"
        state.update(followup_query=query, followup_target=target)
        record(state, "search", gap, target=target)
        return "supplement"
    record(state, "draft", state["stop_reason"])
    emit("trace", f"保留缺口 · {state['stop_reason']}")
    return "summarize"
