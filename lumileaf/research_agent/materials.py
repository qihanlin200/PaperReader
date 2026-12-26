"""Select intact evidence for a question and expose exactly what fit the request."""
from collections import defaultdict
import re

from lumileaf.services.retrieval import query_terms, terms
from .citation_format import normalize_page_citations
from .local_tools import table_number
from .paper_reading import expanded, design_object
from .material_excerpts import excerpt_text, select_spans


REFERENCE = re.compile(r"^\s*(?:\[\d+\]\s*\w|references\s*$|参考文献\s*$)|"
                       r"^(?:[A-Z][\w'-]+, [A-Z]\..{0,300})\(\d{4}[a-z]?\)", re.M)
METHOD = set("method methods mechanism architecture architectures implementation algorithm "
             "framework design pipeline update updates module system procedure".split())
EXPERIMENT = set("experiment experiments experimental sensitivity hyperparameter benchmark "
                 "benchmarks evaluation ablation results baseline baselines performance accuracy".split())


def signature(item):
    line = item.get("line", 1 if item.get("kind") == "text" else None)
    return (item["id"], item.get("page"), line, item["text"], item.get("calculated"))


def ranked_candidates(evidence, query, role="", inherited=0, *, prefer_methods=False):
    """Score across sources, round-robin comparable hits and deprioritize bibliographies."""
    tokens = query_terms(expanded(query))
    experimental = role == "实验核查" or (not prefer_methods and len(tokens & EXPERIMENT) > len(tokens & METHOD))
    focus = EXPERIMENT if experimental else METHOD
    by_source = defaultdict(list)
    for n, item in enumerate(evidence, 1):
        text = item["text"]
        words = set(terms(text))
        title = set(terms(item.get("heading", "")))
        overlap = len(tokens & words)
        document = set(terms(item.get("title", "")))
        score = (overlap + 3 * len(tokens & title) + 2 * len(focus & words)
                 + 2 * len(title & focus))
        if experimental and re.match(r"^(?:table|表)\s*\d", text, re.I):
            score += 6
        if experimental and re.search(r"\d+(?:\.\d+)?\s*[%％]|\bTable \d", text):
            score += 3
        if title:
            score += 4 * len(document & tokens)
            if experimental and title & {"ablation", "sensitivity", "hyperparameter"}:
                score += 8
            if not experimental and title & {"updates", "algorithm", "implementation", "architecture"}:
                score += 8
        if len(text) < 80 and not item.get("table"):
            score -= 2
        if REFERENCE.match(text) and not re.search(r"引用|参考文献|bibliograph|references", query, re.I):
            score -= 25
        if item.get("calculated") or item.get("table"):
            score += 5
        if n <= inherited:
            score -= 3
        by_source[item["id"]].append((score, n))
    order = []
    # For an implementation question without explicit page requests, surface complementary
    # technical objects from the most relevant papers before repeating the same result.
    explore = (prefer_methods or "implementation" in tokens) and not experimental
    best = {}
    for source, group in by_source.items():
        requested = []
        for rank, (score, n) in enumerate(sorted(group, key=lambda p: -p[0])):
            item = evidence[n-1]
            if item.get("reading") and n > inherited:
                depth, action = item["priority"]
                heading = item.get("heading", "")
                matched = len(tokens.intersection(terms(heading))) >= 2 and design_object(heading)
                direct = 2 if item.get("table") else int(bool(matched) or item["reading"] in ("table", "algorithm"))
                # First pages of named objects precede continuations. Within a paper,
                # a specific method can outrank a generic chapter requested earlier.
                requested.append((depth, -direct, action, -score, n))
                continue
            else:
                key = (2, -(score - rank * 5), rank, n)
                category = item.get("object_type")
                # An ablation can still match the query, but never reserve a slot for it
                # ahead of a method requested for a design task.
                if explore and category and n > inherited and not (prefer_methods and category == "comparison"):
                    heading = set(terms(item["heading"]))
                    relevance = item["affinity"] * 5 + len(tokens & heading)
                    candidate = (-relevance, -score, n)
                    if category not in best or candidate < best[category]:
                        best[category] = candidate
            order.append((key, n))
        for slot, (depth, direct, action, score, n) in enumerate(sorted(requested)):
            order.append(((0, depth, slot, direct, score, str(source), action, n), n))
    promoted = {candidate[2]: candidate for candidate in best.values()}
    return [n for _, n in sorted(((1, *promoted[n]) if n in promoted else key, n)
                                for key, n in order)]


def segment(number, item, origin=None):
    origin = origin or item.get("level") or ("学术题录" if item.get("kind") == "academic" else "本地资料")
    page = item.get("page")
    location = f" p.{page+1}" if type(page) is int else ""
    text = f"【E{number}】{item.get('title', '')}{location}（{origin}）\n{item['text']}\n\n"
    if item.get("calculated"):
        text += "本地工具结果（非原文）：" + item["calculated"] + "\n"
    return text


def render_passage(n, row, origin, spans=None):
    if spans:
        row = dict(row, text=excerpt_text(row["text"], spans))
        origin = (origin or "本地资料") + "节选"
    return segment(n, row, origin)


def selectable(item):
    return item.get("kind") == "paper" and any(item.get(key) for key in
                                                ("reading", "object_type", "table", "block_ends"))


def pack(evidence, order, budget, query, *, focus=(), byte_limit=True, saved=None, pinned=()):
    """Reserve space across priority papers, then retry deferred entries in ranked order."""
    def size(text):
        return len(text.encode()) if byte_limit else len(text)

    def render(n, spans=None):
        row = evidence[n-1]
        origin = row.get("level")
        if not byte_limit:
            origin = origin or {"academic": "题录", "web": "搜索摘要"}.get(row.get("kind"), "原文")
        return render_passage(n, row, origin, spans)

    if budget is None:
        return "".join(render(n) for n in order), dict(visible=list(order), skipped=[])
    saved = saved or {}
    tokens = query_terms(expanded(query)) if focus else set()
    representatives = {}
    for n in order:
        if n in focus:
            representatives.setdefault(evidence[n-1].get("id", n), n)
    primary = list(representatives.values())
    chosen, excerpts = {}, {}

    def select(n, room, *, minimum=False):
        row = evidence[n-1]
        if room <= 0 or not row["text"].strip():
            return None
        whole = render(n)
        if not minimum and size(whole) <= room:
            return whole, None

        def fits(spans):
            return size(render(n, spans)) <= room

        spans = saved.get(n)
        if spans and not all(0 <= a < b <= len(row["text"]) for a, b in spans):
            spans = None
        if not spans and n in focus and n not in pinned:
            spans = select_spans(row, tokens, fits, minimum=minimum)
        if spans and fits(spans):
            return render(n, spans), spans
        if size(whole) <= room:
            return whole, None
        return None

    def take(n, result):
        nonlocal budget
        if result:
            chosen[n], spans = result
            if spans:
                excerpts[n] = spans
            budget -= size(chosen[n])

    # Leave at least half the writing window for other sources and counterexamples.
    reserve = budget // 2
    if pinned and sum(size(render(n)) for n in order) <= budget:
        pinned = ()
    for n in order:
        if n in pinned:
            take(n, select(n, max(0, budget-reserve), minimum=True))
    primary = [n for n in primary if n not in pinned]
    if primary:
        # Higher-priority citations and counterexamples keep their places.
        for n in order:
            if n == primary[0]:
                break
            if n not in pinned:
                take(n, select(n, budget))
        # Reserve one usable passage per paper, then the other requested section starts.
        # A single indivisible paragraph can require more than an equal share.
        anchors = primary + [n for n in order if n in focus and n not in primary and n not in pinned
                             and evidence[n-1].get("targets")]
        compact = sum(size(render(n)) for n in anchors) > budget
        reserved = {}
        free = budget
        for n in anchors:
            result = select(n, free, minimum=compact)
            if result:
                reserved[n] = result
                free -= size(result[0])
        for i, (n, result) in enumerate(reserved.items()):
            # Spend the surplus on the strongest match from each paper first.
            room = size(result[0]) + free // max(1, len(primary)-i)
            choice = select(n, room) if compact else result
            take(n, choice or result)
            free += size(result[0]) - size(chosen[n])
    for n in order:
        if n not in chosen:
            take(n, select(n, budget))
    visible = [n for n in order if n in chosen]
    view = dict(visible=visible, skipped=[n for n in order if n not in chosen])
    if excerpts:
        view["excerpts"] = [dict(ref=n, spans=excerpts[n]) for n in visible if n in excerpts]
    return "".join(chosen[n] for n in visible), view


def assemble(evidence, budget, query, *, role="", inherited=0, research=True, prefer_methods=False):
    if research or prefer_methods:
        order = ranked_candidates(evidence, query, role, inherited, prefer_methods=prefer_methods)
    else:
        # Ordinary lookups retain definition order and one hit per source first.
        seen = set()
        first, rest = [], []
        for n, item in enumerate(evidence, 1):
            (rest if item["id"] in seen else first).append(n)
            seen.add(item["id"])
        order = first + rest
    unique, duplicates = [], []
    # Preserve the citation numbers already used in upstream findings, even if a
    # repeated hit received a higher score during this pass.
    canonical = {}
    for n, item in enumerate(evidence, 1):
        canonical.setdefault(signature(item), n)
    included, focus = set(), set()
    candidates = list(evidence)
    for n in order:
        item = evidence[n-1]
        key = signature(item)
        ref = canonical[key]
        if ref != n:
            duplicates.append(n)
        if research and n > inherited and selectable(item) and ref not in focus:
            # Reuse the first citation with the new read's heading and block boundaries.
            candidates[ref-1] = item
            focus.add(ref)
        if key in included:
            continue
        included.add(key)
        unique.append(ref)
    body, view = pack(candidates, unique, budget, query, focus=focus)
    return body, dict(view, duplicates=duplicates)


def missed_pages(evidence, skipped, inherited, excerpts=(), visible=()):
    """Keep the planner aware of requested pages excluded by the evidence budget."""
    missing = defaultdict(list)
    sections = []
    spans = {entry["ref"]: entry["spans"] for entry in excerpts}
    grids = {(row["id"], row["page"], table_number(row.get("heading", "")))
             for row in (evidence[n-1] for n in visible) if row.get("table")}
    for n in [*spans, *skipped]:
        if n <= inherited:
            continue
        item = evidence[n-1]
        shown = " ".join(excerpt_text(item["text"], spans.get(n, ())).casefold().split())
        for target in item.get("targets", []):
            if target["mode"] == "table" and (item["id"], item["page"], table_number(target["heading"])) in grids:
                continue
            if " ".join(target["heading"].casefold().split()) not in shown:
                sections.append(f"{item['title'][:22]} p.{item['page']+1} {target['heading'][:54]}")
    for n in skipped:
        item = evidence[n-1]
        if n > inherited and item.get("reading") and not item.get("targets") and not item.get("table"):
            missing[item["title"][:40]].append(str(item["page"]+1))
    sections.extend(f"{title} p.{','.join(pages)}" for title, pages in missing.items())
    return " / ".join(dict.fromkeys(sections))


def supplement_refs(evidence, candidates, query, role, *, reopen=(), maximum=6, prefer_methods=False):
    """Keep stable citation IDs when a directed read revisits a skipped candidate."""
    known = {signature(item): n for n, item in enumerate(evidence, 1)}
    refs, reused = [], []
    for n in ranked_candidates(candidates, query, role, prefer_methods=prefer_methods):
        item = candidates[n-1]
        key = signature(item)
        if key in known:
            ref = known[key]
            if ref not in reopen or ref in refs:
                continue
            reused.append(ref)
        else:
            evidence.append(item)
            ref = known[key] = len(evidence)
        refs.append(ref)
        if len(refs) >= maximum:
            break
    return refs, reused
