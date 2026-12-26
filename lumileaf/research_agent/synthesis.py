"""Group relevant passages by user decision, retaining the original evidence numbers."""
from .delivery import purpose
from .storage import content_id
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
    return {key: value.strip() for key in fields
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


def solution_outline(record, visible, evidence):
    """A proposed synthesis is a writing aid, never an additional source."""
    item = record.get("solution", record)
    if not isinstance(item, dict) or not isinstance(item.get("refs"), list):
        return None
    if item is not record and any(k in record and record[k] != item.get(k)
                                  for k in ("answer", "route", "example", "contrast", "test")):
        return None
    refs = [evidence_number(n) for n in item["refs"]]
    if not refs or any(type(n) is not int or n not in visible or not 1 <= n <= len(evidence)
                       or level(evidence[n-1]) != "原文"
                       or not evidence[n-1].get("text", "").strip() for n in refs):
        return None
    route = item.get("route")
    if isinstance(route, list) and all(isinstance(step, str) and step.strip() for step in route):
        item = dict(item, route="\n".join(route))
    text = _details(item, ("answer", "route", "example", "contrast", "test"), set(refs))
    if "answer" in text and "route" in text:
        return dict(text, refs=list(dict.fromkeys(refs)))


def article_task(state):
    mode = purpose(state)
    return mode == "apply" or (mode == "general" and state.get("delivery", {}).get("kind") == "explanation")


def collect_solutions(state, batches, evidence, review, emit):
    state.pop("solutions", None)
    if not article_task(state):
        return
    receipts = review["synthesis"] = []
    for row, batch in batches:
        source = "solution" if "solution" in row else "flat" if "answer" in row else "missing"
        outline = solution_outline(row, set(batch["visible"]), evidence)
        if outline:
            receipts.append(dict(source=source, id=content_id(outline), refs=outline["refs"]))
            if outline not in state.setdefault("solutions", []):
                state["solutions"].append(outline)
        else:
            receipts.append(dict(source=source, error="未返回方案" if source == "missing"
                                 else "方案格式或本批原文引用无效"))
    if not state.get("solutions") and any(r.get("action") == "finish" for r, _ in batches):
        emit("trace", "未取得可核对的完整思路，写作时从可见发现和原文重新推演。")


def article_brief(state, visible):
    """Never keep part of a plan when the writer cannot see its supporting sources."""
    plans, deferred = [], []
    for proposal in state.get("solutions", []):
        missing = sorted(set(proposal["refs"]) - visible)
        if missing:
            deferred.append(dict(id=content_id(proposal), missing=missing))
        else:
            plans.append(proposal)
    return plans, dict(included=[content_id(p) for p in plans], deferred=deferred,
                       fallback="" if plans else "重新综合可见发现和原文")


def article_guide(state):
    focus = {
        "decision": "让同一选择在一个条件改变前后各做一次，读者能看到取舍依据。",
        "diagnosis": "从具体现象出发，演示检查的不同结果如何区分原因并改变下一步。",
        "explanation": "从能观察到的现象解释中间原因和后果，说明换一个条件会怎样。",
    }.get(state.get("delivery", {}).get("kind"),
          "问如何实现时，首句说明通过什么核心机制实现所问目标。先走通最小实现，再按需要解释扩展。")
    return (focus + "遵守用户指定的范围和格式。开头用日常语言解释最困难的判断，再引入术语。"
            "需要演示时，开篇引入一个具体情境，用同一实例贯穿关键步骤。"
            "给出原始输入，展示如何从中推导关键判断、排除一个看似合理的替代方案、"
            "得到具体中间结果并交给下一步，最后用可观察的结果说明如何检验。不要只在结尾举例。"
            "同一条件只给一种行动，若有例外写明优先顺序和分界。示例数据清楚标注为假设。"
            "删去不影响主线的设施清单和术语。不要假定用户具备未声明的条件。")


def narrative_task(state):
    """A multi-step design or explanation that calls for a worked derivation."""
    if not article_task(state) or state.get("delivery", {}).get("format_constraint"):
        return False
    kind = state.get("delivery", {}).get("kind")
    return (kind in ("implementation", "diagnosis", "decision", "explanation")
            and (any(p.get("example") for p in state.get("solutions", []))
                 or len(state.get("requirements", [])) > 1))


NARRATIVE_END = (
    "\n原文区结束。以下是成文要求。\n"
    "请把解决问题的那次具体推演直接写成文章主干。除非用户另有格式或范围要求，"
    "第一段先用日常语言讲清遇到了什么困难、准备怎样解决，不用模块名串联概括。"
    "请实际展开同一件事，不能用一个段落介绍完例子后另写一套通用流程。"
    "正文在前后不同段落中持续使用同一个具体对象，让人能逐步跟着做。"
    "先给出一份能看懂的原始输入和观察，再展示两个合理的处理办法。"
    "哪一条观察让你排除了其中一个？改变哪个条件就要改选另一个？"
    "写出实际产生的中间结果，再让它在后文的新输入上发挥作用，逐步演算前后差别。"
    "缺少实际数据时可以明确自拟一组教学数据，不能暗示已实测。"
    "复杂做法只在这个例子遇到相应困难时引入。用论文解释为什么采取这一步。"
    "其他必要扩展放在主线之后，避免展开成另一篇综述。终稿只写文章。")


def writing_guide(state):
    if purpose(state) != "apply":
        return ""
    guide = (
        "围绕用户要做的决定综合资料。对能复用的机制说明做法和原设计理由，再交代迁移到本题要改什么。"
        "mechanisms 按 ref 回到原文，links 是迁移建议。verify 只给待验证方案，按 missing 指明待确认的条件，adapt 说明接口改造。"
        "互补机制给出交接时机、输入输出和冲突处理。前提不兼容时列为备选并说明选择条件。"
        "只有任务、基线和资源口径可比时才比较数值。不同出处不等于独立验证。"
        "组合方案可以是新设计，说明选择理由、尚未验证的假设和最小验证办法。"
        "涉及迭代时保留下一轮如何使用反馈。涉及失败经验时写清失败位置、错误动作、正确动作及可迁移原则。"
        "locators 仅作原文导航。按 ref 和 basis_ref 分别引用参数值与选择依据，图示数字不能当作默认值。"
        "引用消融结果时分别注明表号、变量、环境和指标，不能把不同实验的数值拼成一组。"
        "确需选择参数而原文没有依据时，给出建议的试验和调整方法，不声称默认值最优。")
    if state.get("delivery", {}).get("kind") == "implementation":
        guide += ("可用同一具体例子讲解最小实现。写清谁在何时处理什么数据、输出如何使用、"
                  "怎样观察成败以及必要时如何处理失败。若用户只要局部实现，限于所问步骤。")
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
