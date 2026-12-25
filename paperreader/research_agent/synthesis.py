"""Group relevant passages by user decision, retaining the original evidence numbers."""
from .delivery import purpose
from .evidence_context import citations, evidence_number, level


MECHANISM_GUIDE = (
    '涉及实现的 updates 可附 mechanisms，按来源只提取影响决策的做法。'
    '每项用 ref 指向本项 refs 中一段可见原文，step 写操作，按需写 input、output、stage、'
    'reason 原设计理由、parameter 参数值、basis 选择依据、requires 权限或训练条件、failure 失效条件。'
    '同页的不同步骤可以分别记录。按需用 trigger、next_use 表示触发与下一次使用。'
    '失败经验可保留 failure_point 失败位置、wrong_action 错误动作、correction 正确动作、principle 可迁移原则。'
    '参数可附 source_kind（示意、配置、消融）、experiment 实验名称。另页依据用同一论文的 basis_ref，'
    '同时列入 refs。未给出的字段省略，默认值不代表选择依据。多来源可附 links 表达你的迁移建议，'
    '如 {"from":1,"to":2,"kind":"adapt","handoff":"如何交接","condition":"适用前提",'
    '"fallback":"失败退路","test":"最小验证"}。from/to 是机制的 ref。'
    'kind 用 compose 直接组合、adapt 需改造、alternative 互斥备选或 verify 待验证。'
    '每题至多四项，只写新增或变化的机制。refs 保留仍采用的编号，links 给出当前组合，勿为填表追加调查。'
)


def _details(item, fields, refs):
    return {key: value.strip()[:160] for key in fields
            if isinstance((value := item.get(key)), str) and value.strip()
            and set(citations(value)) <= refs}


def update_mechanisms(question, row, evidence, originals):
    """Accept a bounded snapshot. Facts have one source. Links are engineering proposals."""
    if not any(k in row for k in ("mechanisms", "links", "finding", "refs", "proposal")):
        return
    previous_links = question.pop("links", None)
    previous = question.pop("mechanisms", [])
    items = row.get("mechanisms", [])
    if not isinstance(items, list):
        return
    allowed = originals.intersection(question["refs"])
    steps = {}
    selected = []
    # The coordinator only needs to describe the new side of a comparison.
    # Withdrawals already removed the prior snapshot before applying this update.
    for item in items[:8] + previous:
        if not isinstance(item, dict):
            continue
        ref = evidence_number(item.get("ref"))
        if type(ref) is not int or ref not in allowed:
            continue
        detail = _details(item, ("step", "input", "output", "stage", "reason", "parameter",
                                 "requires", "failure", "trigger", "next_use", "failure_point",
                                 "wrong_action", "correction", "principle", "experiment", "source_kind"), {ref})
        if "step" in detail:
            if any(m["ref"] == ref and m["step"] == detail["step"] for m in selected):
                continue
            if "parameter" in detail:
                basis = evidence_number(item.get("basis_ref", ref))
                source = evidence[ref-1].get("id")
                if type(basis) is int and basis in allowed and (
                        basis == ref or source and source == evidence[basis-1].get("id")):
                    detail.update(_details(item, ("basis",), {basis}))
                    if basis != ref:
                        detail["basis_ref"] = basis
            selected.append(dict(ref=ref, **detail))
            steps.setdefault(ref, []).append(detail)
        if len(selected) == 4:
            break
    if steps:
        question["mechanisms"] = selected

    links = row.get("links", previous_links if "mechanisms" not in row else None)
    if not isinstance(links, list) or question["status"] == "冲突":
        return
    seen = set()
    for edge in links[:6]:
        if not isinstance(edge, dict):
            continue
        a, b = (evidence_number(edge.get(key)) for key in ("from", "to"))
        if any(type(n) is not int or n not in steps for n in (a, b)) or (a, b) in seen:
            continue
        source = evidence[a-1].get("id")
        if not source or not evidence[b-1].get("id") or source == evidence[b-1]["id"]:
            continue
        kind = edge.get("kind")
        if kind not in ("compose", "adapt", "alternative", "verify"):
            continue
        detail = _details(edge, ("handoff", "condition", "fallback", "test"), {a, b})
        required = {"condition": detail.get("condition")}
        if kind in ("compose", "adapt"):
            required.update(output=any(s.get("output") for s in steps[a]), input=any(s.get("input") for s in steps[b]),
                            handoff=detail.get("handoff"))
        missing = [key for key, value in required.items() if not value]
        if missing:
            detail["missing"] = missing
            kind = "verify"
        seen.add((a, b))
        question.setdefault("links", []).append({"from": a, "to": b, "kind": kind, **detail})


def visible_mechanisms(question, visible):
    steps = []
    for m in question.get("mechanisms", []):
        if m["ref"] not in visible:
            continue
        if m.get("basis_ref", m["ref"]) not in visible:
            m = {k: v for k, v in m.items() if k not in ("basis", "basis_ref")}
        steps.append(m)
    refs = {m["ref"] for m in steps}
    links = [edge for edge in question.get("links", []) if {edge["from"], edge["to"]} <= refs]
    return {key: rows for key, rows in (("mechanisms", steps), ("links", links)) if rows}


def writing_guide(state):
    if purpose(state) != "apply":
        return ""
    guide = (
        "围绕用户要做的决定综合资料。对能复用的机制说明做法和原设计理由，再交代迁移到本题要改什么。"
        "mechanisms 按 ref 回到原文，links 是迁移建议。verify 只给待验证方案，按 missing 指明待确认的条件，adapt 说明接口改造。"
        "互补机制给出交接时机、输入输出和冲突处理。前提不兼容时列为备选并说明选择条件。"
        "只有任务、基线和资源口径可比时才比较数值。不同出处不等于独立验证。"
        "组合方案可以是新设计，说明选择理由、尚未验证的假设和最小验证办法。"
        "保留关键步骤及下一轮如何使用反馈。涉及失败经验时写清失败位置、错误动作、正确动作及可迁移原则。"
        "locators 仅作原文导航。按 ref 和 basis_ref 分别引用参数值与选择依据，图示数字不能当作默认值。"
        "每组消融分别注明表号、变量、环境和指标，不能把不同实验的数值拼成一组。"
        "没有参数选择依据时给试验范围和调整规则，不声称默认值最优。")
    if state.get("delivery", {}).get("kind") == "implementation":
        guide += ("可用同一具体例子讲解最小实现。写清谁在何时处理什么数据、输出如何使用、"
                  "怎样观察成败、失败时拒绝还是回滚。若用户只要局部实现，限于所问步骤。")
    return guide


def decision_materials(state, evidence):
    """Keep one source from each goal in play before spending space on repeated passages."""
    groups = {}
    for goal in state.get("requirements", []):
        number = goal["id"]
        sources = {}
        questions = [q for q in state.get("questions", []) if q["goal"] == number]
        locators = [row for key in ("source_checks", "implementation_sources")
                    for row in state.get(key, []) if number in row["goals"]]
        refs = [n for q in questions for n in q.get("against", [])]
        refs.extend(m["ref"] for q in questions for m in q.get("mechanisms", []))
        refs.extend(m["basis_ref"] for q in questions for m in q.get("mechanisms", []) if "basis_ref" in m)
        refs.extend(row["ref"] for row in locators)
        refs.extend(n for q in questions for n in q.get("refs", []))
        read = state.get("review_read", {})
        if read.get("goal") == number:
            refs.extend(read["refs"])
        refs.extend(goal.get("refs", []))
        tasks = []
        for i, task in enumerate(state["tasks"], 1):
            if number in task.get("goals", []) and (task.get("answer") or task.get("collect_only")):
                tasks.append(i)
                refs.extend(citations(task["answer"]))
                refs.extend(task.get("material_view", {}).get("visible", []))
        for n in dict.fromkeys(refs):
            if 1 <= n <= len(evidence) and level(evidence[n-1]) == "原文":
                sources.setdefault(evidence[n-1].get("id", n), []).append(n)
        groups[number] = dict(tasks=tasks, questions=[q["id"] for q in questions],
                              sources=list(sources.values()), mechanisms_for=[q for q in questions if q.get("mechanisms")],
                              locators=locators)
    return groups


def first_passages(groups):
    sources = [item["sources"] for item in groups.values()]
    first = [group[i][0] for i in range(max(map(len, sources), default=0)) for group in sources if i < len(group)]
    for item in groups.values():
        first.extend(m[key] for q in item.get("mechanisms_for", []) for m in q["mechanisms"]
                     for key in ("ref", "basis_ref") if key in m)
        first.extend(row["ref"] for row in item.get("locators", []))
    return list(dict.fromkeys(first))


def visible_materials(groups, visible):
    """Expose only references available for this draft. Each inner list is one source."""
    result = []
    for goal, item in groups.items():
        sources = [[n for n in refs if n in visible] for refs in item["sources"]]
        group = dict(goal=goal, tasks=item["tasks"], questions=item["questions"],
                     sources=[refs for refs in sources if refs])
        for row in item.get("locators", []):
            if row["ref"] in visible:
                group.setdefault("locators", []).append({k: v for k, v in row.items() if k not in ("goals", "spans")})
        for question in item.get("mechanisms_for", []):
            for key, rows in visible_mechanisms(question, visible).items():
                group.setdefault(key, []).extend(dict(row, question=question["id"]) for row in rows)
        result.append(group)
    return result


def paragraph_sources(blocks, checked, approved, evidence):
    """Only the reviewer can map a goal to a paragraph. Preserve uncited design steps."""
    links = {}
    for i in approved:
        name = f"B{i}"
        refs = citations(blocks[i-1])
        goals = [g for g, item in checked.items() if name in item.get("blocks", [])]
        links[name] = dict(goals=goals, refs=refs,
                           sources=list(dict.fromkeys(evidence[n-1]["id"] for n in refs
                                                      if evidence[n-1].get("id"))))
    return links
