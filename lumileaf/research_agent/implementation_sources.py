"""Locate decisive passages in already indexed, in-scope papers."""
from collections import defaultdict
import re

from lumileaf.services.retrieval import query_terms, terms
from .delivery import purpose
from .evidence_context import level
from .local_tools import TABLE_CAPTION
from .material_excerpts import CONFIG, caption_spans, configuration_spans, excerpt_text, merged, select_spans
from .materials import signature
from .paper_reading import design_object, expanded, page_material


FIGURE = re.compile(r"^(?:fig(?:ure)?\.?|图)\s*\d+", re.I | re.M)
ASSIGNMENT = re.compile(r"\b([A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+)\s*[:=]\s*\d")
TRIAL = re.compile(r"ablation|effect of|impact of|sensitivity|消融|敏感性|影响", re.I)
PARAMETER = re.compile(r"参数|轮数|阈值|默认|消融|配置|parameter|iteration|threshold|ablation", re.I)
FAILURE = re.compile(r"(?:failure|失败).{0,160}(?:flawed|错误).{0,200}(?:should|应当|正确)"
                     r".{0,200}(?:principle|原则)", re.I | re.S)
COUNTER = re.compile(r"反例|例外|反证|除外|并非所有|\b(?:exceptions?|counterexamples?|contrary to)\b", re.I)
RESTRICTED = re.compile(r"(?:仅|只|限于|限定|不得超出|不看其他).{0,20}(?:页|章节|段落|附录|[图表]\s*\d|第\s*\d+|发布|回滚)|"
                        r"第\s*[\d一二三四五六七八九十百]+(?:\s*[-–至到]\s*\d+)?\s*[页章节]|"
                        r"(?:only|limited to|just).{0,24}(?:pages?|sections?|appendix|rollback|table|figure)|"
                        r"\b(?:pp?\.|pages?|sections?|chapters?)\s*\d|(?:只|仅|限定|限于).{0,16}(?:章|节|表格|图示)|"
                        r"(?:only|just|limited to).{0,20}(?:chapter|excerpt|paragraph)", re.I)


# Find concrete procedures even when the planner selected only the overview.
PROCEDURE = re.compile(r"^(?:algorithm\s+\d+|算法\s*\d+|伪代码|pseudocode|操作步骤|实验步骤|"
                       r"(?:\d+(?:\.\d+)*\s+)?(?:implementation details|experimental procedure|protocol)\b)", re.I)
EXAMPLE = re.compile(r"^(?:(?:fig(?:ure)?\.?|图)\s*\d+.*(?:prompt|template|example|示例|模板|实例)|"
                     r"(?:worked example|case study|example\s+\d+|样例|示例|案例分析))", re.I)


def solution_pages(paper, query, matches, check):
    """Search the same index for procedures, examples and evidence for design choices."""
    selected = {row["page"] for row in matches if "page" in row and "block_ends" in row}
    topics = query_terms(expanded(query))
    if not matches or not topics:
        return []
    # Distinctive terms shared with the selected method can connect an example
    # to the query even when the caption and the query use different languages.
    anchors = query_terms(" ".join(row["text"] for row in matches))
    best = {}
    for page, parts in paper.pages.items():
        check()
        if page in selected:
            continue
        text = "\n".join(p.text for p in parts)
        for line in map(str.strip, text.splitlines()):
            if re.search(r"^(?:algorithm\s+\d+\s+(?:expands|shows|is|describes|gives|presents)\b|protocol\s+\[)", line, re.I):
                continue
            if PROCEDURE.match(line):
                role = "操作步骤"
            elif EXAMPLE.match(line):
                role = "实例"
            elif TABLE_CAPTION.match(line) and TRIAL.search(line):
                role = "方案对照"
            else:
                continue
            caption = re.sub(r"^(?:fig(?:ure)?\.?|图)\s*\d+[.:：]?\s*", "", line, flags=re.I)
            if role == "实例":
                caption = re.split(r"\s+(?:on|for|in)\s+", caption, maxsplit=1, flags=re.I)[0]
            heading = set(terms(caption))
            hits = topics.intersection(terms(text))
            shared = (heading & anchors) - {"table", "figure", "fig", "example", "algorithm", "prompt"}
            if not hits and not any(t.isalpha() and len(t) > 2 for t in shared):
                continue
            # Keep separate components of a worked example, but avoid repeated
            # templates for the same component across benchmark environments.
            key = (role, frozenset(shared)) if role == "实例" else (role,)
            score = (len(heading & topics), len(shared), len(hits), -page)
            if key not in best or score > best[key][0]:
                best[key] = score, page, line, role
    result = []
    for _, page, line, role in sorted(best.values(), reverse=True):
        if page not in selected:
            result.append(dict(page=page, heading=line, source_role=role,
                               **page_material(paper.pages[page])))
            selected.add(page)
    return result


def matching_pages(paper, names, topics, check):
    """Keep configuration prose and tables distinct. Never infer a default from a number."""
    hits = {}
    named_terms = set(terms(" ".join(names)))
    for page, parts in paper.pages.items():
        check()
        text = "\n".join(part.text for part in parts)
        captions = [(i, line) for i, part in enumerate(parts) for line in part.text.splitlines()
                    if TABLE_CAPTION.match(line)]
        matched = [name for name in names if name.casefold() in text.casefold()]
        if matched and CONFIG.search(text) and not FIGURE.search(text):
            # A reference to a table in prose isn't the table itself.
            header = next((i for i, line in captions if CONFIG.search(line)
                           and re.search(r"\bvalue\b|取值|数值", text, re.I)), None)
            kind = "配置表" if header is not None else "参数说明"
            score = (len(matched), int(header is not None), -page)
            indices = [i for i, part in enumerate(parts)
                       if any(name.casefold() in part.text.casefold() for name in matched)]
            start = min(indices + ([header] if header is not None else []))
            end = max(indices)+1
            while start and parts[start-1].continues:
                start -= 1
            while end < len(parts) and parts[end-1].continues:
                end += 1
            if kind not in hits or score > hits[kind][0]:
                hits[kind] = (score, page, kind, ", ".join(sorted(matched)), parts[start:end])
        if not topics and not names:
            continue
        for i, line in captions:
            if not TRIAL.search(line):
                continue
            title = re.split(r"[.(（。]", TABLE_CAPTION.sub("", line), maxsplit=1)[0]
            words = set(terms(title)) - {"effect", "impact", "ablation", "table", "analysis", "studies", "study"}
            if names and not words.intersection(named_terms):
                continue
            matches = (topics | named_terms).intersection(words)
            if len(matches) < 2 or not re.search(r"\d+(?:\.\d+|%)", text):
                continue
            # A caption below the rows follows the numerical block. Keep its column
            # headings and conditions, stopping before the next separate experiment.
            block = parts[i-1].text if i else ""
            start, end = 0, len(parts)
            if len(re.findall(r"\d+(?:\.\d+|%)", block)) >= 2:
                start = max([j+1 for j, _ in captions if j < i] or [0])
                end = i+1
            key = ("实验表", TABLE_CAPTION.match(line)[1])
            hits[key] = ((len(matches)/len(words), len(matches), -page), page, "实验表", line, parts[start:end])
    return sorted(hits.values(), key=lambda row: row[0], reverse=True)[:2]


def matching_spans(row, pattern):
    """Keep the full PDF blocks containing the matched steps or example."""
    text = row["text"]
    ends = row.get("block_ends") or [m.start() for m in re.finditer(r"(?<=[.。])\n", text)]
    spans = []
    for match in pattern.finditer(text):
        start = max((pos+1 for pos in ends if pos < match.start()), default=0)
        end = next((pos for pos in ends if pos >= match.end()), len(text))
        spans.append((start, end))
    return merged(spans)


def review_sources(state, run, sources, evidence, limit, emit):
    """Check exceptions and recover relevant captions or counterexamples from cache."""
    if state.get("closing") or not hasattr(limit, "papers") or limit.finish.is_set():
        return
    question = run.get("question", "") + " " + (state.get("focus") or "")
    if RESTRICTED.search(question):
        state.pop("source_checks", None)
        return
    cap = min(run.get("policy", {}).get("max_supplements", 2),
              run.get("workflow_profile", {}).get("max_supplements", 1))
    retained = state.get("source_checks", [])
    # This is a bounded selection from the existing index, not a fresh search or reading
    # action. Respect a disabled/exhausted supplement policy and leave the next pass
    # available to the coordinator for a question the cached pages cannot settle.
    recover = purpose(state) == "paper_review" and state.get("supplement_count", 0) < cap
    counter = bool(COUNTER.search(question))
    if not (recover or counter):
        return
    papers = {s["id"]: s for s in sources if s.get("kind") == "paper"}
    targets, requests = defaultdict(set), defaultdict(set)
    candidates = {}
    for task in state.get("tasks", []):
        if task.get("status") not in ("已完成", "部分完成"):
            continue
        tokens = query_terms(expanded(task.get("query", "")))
        for n in task.get("refs", []):
            row = evidence[n-1]
            sid = row.get("id")
            if (sid not in papers or level(row) != "原文" or type(row.get("page")) is not int
                    or (task.get("documents") and sid not in task["documents"])):
                continue
            targets[sid].update(task.get("goals", []))
            requests[sid].update(tokens)
            if counter and COUNTER.search(row["text"]) and not row.get("table"):
                spans = matching_spans(row, COUNTER)
                text = excerpt_text(row["text"], spans)
                score = len(tokens.intersection(terms(text)))
                if score >= 3 and score > candidates.get(sid, (0,))[0]:
                    candidates[sid] = (score, dict(ref=n, goals=task.get("goals", []), page=row["page"]+1,
                                                   kind="待核对的例外", label="", spans=spans))
    checks = list(retained)
    seen = {r["ref"] for r in checks}
    counter_slots = 2 - sum(r["kind"] == "待核对的例外" for r in checks)
    checks.extend([v for _, v in sorted(candidates.values(), key=lambda x: -x[0])
                   if v["ref"] not in seen][:counter_slots])
    exception = "待核对的例外"
    seek_exception = (counter and state.get("supplement_count", 0) < cap
                      and not any(c["kind"] == exception for c in checks))
    if recover or seek_exception:
        known = {signature(row): n for n, row in enumerate(evidence, 1) if row.get("id") in papers}
        keep = {r["kind"] for r in retained}
        scanned = state.setdefault("caption_scan", {})
        best = {}
        for sid, tokens in requests.items():
            if not tokens or tokens.issubset(scanned.get(sid, [])):
                continue
            try:
                paper = limit.papers.cached(papers[sid])
            except (KeyError, OSError):
                continue
            if not paper:
                continue
            for page, parts in paper.pages.items():
                limit.check()
                has_caption = recover and any(FIGURE.match(p.text) or TABLE_CAPTION.match(p.text) for p in parts)
                matched = seek_exception and any(COUNTER.search(p.text) for p in parts)
                if not has_caption and not matched:
                    continue
                row = dict(id=sid, title=papers[sid]["title"], page=page, level="原文", kind="paper",
                           **page_material(parts))
                if matched:
                    spans = matching_spans(row, COUNTER)
                    # Keep neighboring blocks for the rule and its qualification.
                    # A claim of an exception alone cannot establish what was tested.
                    ends = list(row.get("block_ends") or [])
                    context = merged([(max([v+1 for v in ends if v+1 < a] or [0]),
                                       next((v for v in ends if v > b), len(row["text"]))) for a, b in spans])
                    spans = context
                    text = excerpt_text(row["text"], spans)
                    score = len(tokens.intersection(terms(text)))
                    if score >= 3 and score > best.get(exception, (0,))[0]:
                        best[exception] = (score, row, dict(goals=sorted(targets[sid]), page=page+1,
                                                            kind=exception, label="", spans=spans))
                if not has_caption:
                    continue
                for score, kind, label, spans in caption_spans(row, tokens):
                    if kind not in keep and score > best.get(kind, (0,))[0]:
                        best[kind] = (score, row, dict(goals=sorted(targets[sid]), page=page+1,
                                                      kind=kind, label=label, spans=spans))
            scanned[sid] = sorted(tokens)
        for _, row, entry in best.values():
            key = signature(row)
            if key not in known:
                evidence.append(row)
                known[key] = len(evidence)
            checks.append(dict(entry, ref=known[key]))
    if checks and checks != state.get("source_checks"):
        state["source_checks"] = checks
        emit("trace", f"原文定位 · 保留 {len(checks)} 处图表或例外供决策与写作核对")


def implementation_sources(state, run, sources, evidence, limit, emit):
    """Reuse the PDF cache only. No new model, external search or document access."""
    if state.get("implementation_sources"):
        return
    if purpose(state) != "apply" or state.get("closing") or not hasattr(limit, "papers"):
        return
    question = state.get("focus") or run.get("question", "")
    if RESTRICTED.search(question + " " + run.get("question", "")):
        return
    papers = {s["id"]: s for s in sources if s.get("kind") == "paper"}
    goals = {g["id"]: g["text"] for g in state.get("requirements", [])}
    owners, queries = defaultdict(set), defaultdict(set)
    for task in state["tasks"]:
        if task.get("status") != "已完成":
            continue
        tokens = query_terms(expanded(task.get("query", "")))
        for ref in task.get("refs", []):
            row = evidence[ref-1]
            if (row.get("id") in papers and level(row) == "原文"
                    and (not task.get("documents") or row["id"] in task["documents"])):
                owners[row["id"]].update(task.get("goals", []))
                queries[ref].update(tokens)
    known = {signature(row): n for n, row in enumerate(evidence, 1) if row.get("id") in papers}
    original_count = len(evidence)
    cap = min(run.get("policy", {}).get("max_supplements", 2),
              run.get("workflow_profile", {}).get("max_supplements", 1))
    locations, candidates = [], []
    for sid, ids in owners.items():
        source = papers[sid]
        rows = [(i, evidence[i-1]) for i in queries if evidence[i-1].get("id") == sid
                and type(evidence[i-1].get("page")) is int]
        names = set()
        parameter_goals = sorted(g for g in ids if PARAMETER.search(goals.get(g, "")))
        targets = parameter_goals or sorted(ids)
        for ref, row in rows:
            text = row["text"]
            heading = row.get("heading", "")
            spans = configuration_spans(row)
            if spans:
                locations.append(dict(goals=targets, ref=ref, page=row["page"]+1, spans=spans,
                                      kind="参数配置", label=heading))
            if (row.get("priority", [1])[0] == 0 and design_object(heading) == "mechanism"
                    and len(queries[ref].intersection(terms(heading))) >= 2):
                spans = select_spans(row, queries[ref], lambda s: True)
                if spans and heading.casefold() in excerpt_text(text, spans).casefold():
                    locations.append(dict(goals=sorted(ids), ref=ref, page=row["page"]+1, spans=spans,
                                          kind="实现机制", label=heading))
            assigned = ASSIGNMENT.findall(text)
            if assigned and FIGURE.search(text):
                names.update(assigned)
                locations.append(dict(goals=targets, ref=ref, page=row["page"]+1, spans=matching_spans(row, ASSIGNMENT),
                                      kind="图示，不能据此认定默认值", label=", ".join(assigned)))
            if FAILURE.search(text):
                locations.append(dict(goals=sorted(ids), ref=ref, page=row["page"]+1, spans=matching_spans(row, FAILURE),
                                      kind="失败经验", label="失败位置、错误动作、正确动作、可迁移原则"))
        params = [m["parameter"] for q in state.get("questions", []) for m in q.get("mechanisms", [])
                  if m.get("parameter") and evidence[m["ref"]-1].get("id") == sid]
        for param in params:
            names.update(re.findall(r"\b[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+\b", param))
        if not (names or parameter_goals or params or PARAMETER.search(question)):
            continue
        if state.get("supplement_count", 0) >= cap:
            continue
        try:
            paper = limit.papers.cached(source)
        except (KeyError, OSError):
            continue
        if not paper:
            continue
        # Only look for experimental variables present in both the request and the method.
        request = " ".join([question, *params, *(goals.get(g, "") for g in ids),
                            *(t.get("query", "") for t in state["tasks"] if sid in (t.get("documents") or []))])
        paper_terms = query_terms(" ".join(r["text"] for _, r in rows))
        if "reflector" in paper_terms:
            paper_terms.add("reflection")
        topics = query_terms(expanded(request))
        if parameter_goals:
            topics.update(query_terms(expanded("轮数 阈值 threshold")))
        for score, page, kind, label, parts in matching_pages(paper, names, topics & paper_terms, limit.check):
            if kind != "实验表" and any(loc["kind"] == "参数配置" and loc["page"] == page+1
                                     and evidence[loc["ref"]-1]["id"] == sid for loc in locations):
                continue
            rank = (kind != "实验表", score, str(sid))
            candidates.append((rank, source, targets, page, kind, label, parts))
    # Rank before applying the cross-paper cap. Named configuration beats incidental ablations.
    for _, source, targets, page, kind, label, parts in sorted(candidates, key=lambda c: c[0], reverse=True)[:4]:
        item = dict(id=source["id"], title=source["title"], page=page, level="原文", kind="paper",
                    **page_material(parts))
        key = signature(item)
        if key not in known:
            evidence.append(item)
            known[key] = len(evidence)
        locations.append(dict(goals=targets, ref=known[key], page=page+1, kind=kind, label=label))
    if locations:
        if len(evidence) > original_count:
            state["supplement_count"] = state.get("supplement_count", 0) + 1
        state["implementation_sources"] = locations
        emit("trace", f"写作回读 · 定位到 {len(locations)} 处实现步骤、图示或参数依据")
