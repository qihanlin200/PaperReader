"""Run-local PDF navigation. No live PyMuPDF objects leave the PDF lock."""
from collections import OrderedDict, defaultdict
from dataclasses import dataclass
from pathlib import Path
import re
from threading import Lock

from lumileaf.services.lazy import fitz
from lumileaf.services.retrieval import PassageIndex, query_terms, terms
from .local_tools import TABLE_QUERY, table_number, table_passages


PDF_LOCK = Lock()
# Keep these expansions local to research. The reading workspace has its own search semantics.
VOCABULARY = {
    "上下文": "context", "记忆": "memory", "进化": "evolution evolving",
    "更新": "update", "增量": "incremental delta", "压缩": "compression compress",
    "实现": "implementation", "架构": "architecture framework", "机制": "mechanism",
    "反思": "reflection", "轮数": "iterations rounds", "迭代": "iteration",
    "参数": "hyperparameter sensitivity", "敏感性": "sensitivity", "算法": "algorithm",
    "提示词": "prompt", "伪代码": "pseudocode algorithm", "附录": "appendix",
    "检索": "retrieval", "对照": "ablation", "代价": "cost", "评估": "evaluation",
    "技能": "skill", "基准": "benchmark", "表格": "table", "失败": "failure",
    "复现": "reproducibility", "设置": "setup", "设计": "design",
}
OBJECTS = {
    "table": r"(?:table|表)\s*[\dA-Z]",
    "algorithm": r"\balgorithm\b|算法|伪代码",
    "appendix": r"\bappendix\b|附录",
}
PAGE_LIMIT = 8


def expanded(text):
    return " ".join([text] + [v for k, v in VOCABULARY.items() if k in text])


def topic_coverage(query, topics, text):
    """Count bilingual synonyms and inflections for a single concept only once."""
    matches = topics.intersection(terms(text))
    count = 0
    for topic, aliases in VOCABULARY.items():
        if topic in query:
            group = query_terms(topic + " " + aliases)
            if matches & group:
                matches -= group
                count += 1
    return count + len(matches)


def reading_requests(entry, sources):
    """Compile model-facing ordinals into authorized IDs. Never accept file paths."""
    reads = entry.get("reads", [])
    if not isinstance(reads, list) or len(reads) > 8:
        raise ValueError("无效的阅读列表")
    selected = {str(n) for n in entry.get("documents", [])}
    result = []
    for request in reads:
        if not isinstance(request, dict):
            raise ValueError("无效的阅读动作")
        n = request.get("document")
        if (type(n) is not int or not 1 <= n <= len(sources)
                or (selected and str(n) not in selected) or sources[n-1].get("kind") != "paper"):
            raise ValueError("阅读对象超出任务范围")
        mode = request.get("mode")
        item = dict(id=sources[n-1]["id"], mode=mode)
        if mode == "pages":
            start = request.get("start")
            end = request.get("end", start)
            if type(start) is not int or type(end) is not int or not 1 <= start <= end:
                raise ValueError("阅读页码无效")
            item.update(start=start, end=end)
        elif mode in ("section", "table", "algorithm", "appendix"):
            query = request.get("query")
            if not isinstance(query, str) or not query.strip():
                raise ValueError("缺少对象名称")
            item["query"] = query.strip()
        elif mode != "full":
            raise ValueError("未知阅读动作")
        if item not in result:
            result.append(item)
    return result


def outline(doc):
    try:
        return [(level, title, p) for level, title, p in doc.get_toc() if 1 <= p <= len(doc)]
    except (ValueError, RuntimeError, IndexError):
        return []


def design_object(title):
    words = set(terms(title))
    for category, cues in (
        ("comparison", {"ablation", "ablations"}),
        ("parameters", {"sensitivity", "hyperparameters", "hyperparameter"}),
        ("algorithm", {"algorithm", "pseudocode"}),
        ("mechanism", {"architecture", "framework", "implementation", "mechanism", "updates", "procedure"}),
    ):
        if words & cues:
            return category
    return ""


def heading_score(title, tokens, design=False):
    """Prefer concrete technical objects over a paper's generic section labels."""
    words = set(terms(title))
    overlap = len(tokens & words)
    if design and design_object(title):
        overlap += 1
    return overlap / max(1, len(words))**0.5


def navigation(window, check, question="", budget=None, *, cache=None):
    """The planning call gets navigation hints only, never citable evidence."""
    papers = [(i, s) for i, s in window if s.get("kind") == "paper" and s.get("path")]
    rows = []
    tokens = query_terms(expanded(question))
    papers.sort(key=lambda pair: -len(tokens.intersection(terms(pair[1]["title"]))))
    for number, source in papers[:32]:
        check()
        try:
            cached = cache.cached(source) if cache else None
            if cached:
                headings, count = cached.toc, cached.count
            else:
                with PDF_LOCK, fitz.open(source["path"]) as doc:
                    headings = outline(doc)
                    count = len(doc)
        except (OSError, ValueError, RuntimeError):
            continue
        allowance = budget // min(len(papers), 32) if budget is not None else float("inf")
        prefix = f"#{number} ({count}页) "
        # Select by relevance across the whole outline, then restore reading order.
        ranked = sorted(enumerate(headings), key=lambda h: -heading_score(h[1][1], tokens, True))
        kept = []
        room = allowance - len(prefix) - 3
        for i, (_, title, p) in ranked:
            label = f"{p} {' '.join(title.split())}"
            if len(label) <= room:
                kept.append((i, label))
                room -= len(label) + 3
        row = " / ".join(t for _, t in sorted(kept))
        if not headings:
            row = "无可靠目录，按正文定位"
        elif len(kept) < len(headings):
            row += " …"
        rows.append(prefix + row)
    return "\n".join(rows)


def page_material(parts):
    """Keep the original page and line geometry. Record real block boundaries, not search chunks."""
    ends, offset = [], 0
    for part in parts:
        offset += len(part.text)
        if not part.continues:
            ends.append(offset)
        offset += 1
    return dict(text="\n".join(p.text for p in parts), block_ends=ends,
                rects=tuple(r for p in parts for r in p.rects))


@dataclass
class Paper:
    index: PassageIndex
    toc: list
    pages: dict
    count: int

    @classmethod
    def build(cls, doc, check):
        index = PassageIndex(doc, check=check)
        pages = defaultdict(list)
        for part in index.passages:
            pages[part.page].append(part)
        return cls(index, outline(doc), dict(pages), len(doc))

    def locate(self, query, mode):
        """Find a section or caption. Titles and source-language terms outrank incidental mentions."""
        tokens = query_terms(expanded(query))
        exact = " ".join(query.casefold().split())
        number = re.search(r"(?:table|表|algorithm|算法|appendix|附录)\s*(\d+|[a-z]\b)", exact)
        caption = OBJECTS.get(mode)
        choices = []

        def consider(title, start, stop, heading=False):
            normalized = " ".join(title.casefold().split())
            matches = tokens.intersection(terms(title))
            direct = exact in normalized
            obj = bool(caption and re.match(caption, normalized, re.I))
            if number and caption:
                if not obj or not re.search(r"^(?:table|表|algorithm|算法|appendix|附录)\s*"
                                            + re.escape(number[1]) + r"(?![a-z0-9])", normalized):
                    return
            elif not (matches or direct):
                return
            elif mode == "table" and not obj:
                return
            elif not direct and not (matches - {"table", "tables", "appendix", "algorithm", "algorithms"}):
                return
            score = len(matches) * 3 + 6 * heading + 7 * obj + 12 * direct
            if normalized == exact:
                score += 20
            choices.append((score, -start, stop, title))

        for i, (level, title, page) in enumerate(self.toc):
            stop = next((p for l, _, p in self.toc[i+1:] if l <= level and p >= page), self.count)
            consider(title, page - 1, stop, True)
        for part in self.index.passages:
            for line in part.text.splitlines():
                if len(line) < 150 or caption and re.match(caption, line, re.I):
                    consider(line.strip(), part.page, part.page+1)
        if not choices:
            return None
        score, negative, stop, title = max(choices)
        return -negative, stop, title

    def read(self, actions, check):
        selected, notes = {}, []
        for order, action in enumerate(actions):
            check()
            mode = action["mode"]
            if mode == "full":
                start, stop, label = 0, self.count, "全文"
            elif mode == "pages":
                start, stop, label = action["start"]-1, action["end"], "指定页"
                if stop > self.count:
                    notes.append(f"第 {stop} 页超出范围，共 {self.count} 页")
            else:
                match = self.locate(action["query"], mode)
                if not match:
                    notes.append(f"未定位 {mode} · {action['query']}")
                    continue
                start, stop, label = match
                if mode in ("table", "algorithm"):
                    # A caption may precede a continued table/algorithm.
                    stop = min(self.count, start + 2)
            stop = min(stop, self.count)
            end = min(stop, start + PAGE_LIMIT)
            if end < stop:
                notes.append(f"{label} 尚未读取第 {end+1}–{stop} 页")
            anchor = start
            if mode == "section":
                # A PDF bookmark can land on the page before the printed heading.
                needle = " ".join(label.casefold().split())
                for p in range(start, end):
                    page_text = " ".join(part.text for part in self.pages.get(p, ()))
                    if needle in " ".join(page_text.casefold().split()):
                        anchor = p
                        break
            for page in range(start, end):
                priority = (abs(page-anchor), order)
                parts = self.pages.get(page)
                if not parts:
                    notes.append(f"第 {page+1} 页无可提取文字，可能需要视觉识别")
                    continue
                if page not in selected:
                    selected[page] = dict(page=page, **page_material(parts), targets=[])
                row = selected[page]
                if page == anchor and mode not in ("full", "pages"):
                    row["targets"].append(dict(mode=mode, heading=label))
                if "priority" not in row or priority < row["priority"]:
                    row.update(reading=mode, heading=label, priority=priority)
        return sorted(selected.values(), key=lambda x: x["priority"]), notes

    def search(self, query, document_title=""):
        """Fuse heading hits and body hits. Keep definitions from the existing retriever."""
        search = expanded(query)
        passages = self.index.research_passages(search, self.toc)
        result = [dict(text=p.text, page=p.page, rects=p.rects) for p in passages]
        tokens = query_terms(search)
        design = bool(tokens & {"implementation", "architecture", "mechanism", "update", "evolution"})
        topics = tokens - {"implementation", "architecture", "mechanism", "framework", "algorithm"}
        affinity = topic_coverage(query, topics, document_title)
        document = document_title + " " + " ".join(t for _, t, _ in self.toc)
        coverage = topic_coverage(query, topics, document)
        discover = design and coverage > 0
        scored = []
        for _, title, page in self.toc:
            score = heading_score(title, tokens, discover)
            if score:
                scored.append((score, page-1, title))
        seen, objects = set(), set()
        for score, page, title in sorted(scored, key=lambda t: -t[0]):
            category = design_object(title) if discover else ""
            if not category and ((not coverage and score < 0.7) or len(seen) >= 2):
                continue
            if page in seen or page not in self.pages or (category and category in objects):
                continue
            seen.add(page)
            objects.add(category)
            parts = self.pages[page]
            result.append(dict(page=page, heading=title, **page_material(parts),
                               object_type=category, affinity=affinity + coverage))
        return result


class PaperCache:
    """Share extracted passages, never live PDF handles or answers, within a project."""
    _shared = OrderedDict()
    _lock = Lock()

    def __init__(self):
        self.entries = OrderedDict()
        self.project = None
        self.versions = {}
        self._hits = self._lookups = 0

    def statistics(self):
        with self._lock:
            return dict(hits=self._hits, lookups=self._lookups)

    @classmethod
    def discard(cls, project, source_id=None):
        with cls._lock:
            for key in list(cls._shared):
                if key[0] == project and (source_id is None or key[1] == source_id):
                    del cls._shared[key]

    def bind(self, project, scope, sources):
        self.project = project
        allowed = {s["id"] for s in sources if s.get("kind") == "paper"}
        self.versions = {s["source_id"]: s["source_version_id"] for s in scope.get("sources", [])
                         if s["source_id"] in allowed and s.get("source_version_id")}
        self.entries.clear()
        with self._lock:
            for key in list(self._shared):
                if key[0] == project and self.versions.get(key[1]) != key[2]:
                    del self._shared[key]

    def key(self, source):
        path = Path(source["path"])
        stat = path.stat()
        sid = source.get("id")
        return (self.project, sid, self.versions.get(sid), path, stat.st_ino,
                stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)

    def cached(self, source):
        return self._get(self.key(source))

    def _get(self, key):
        with self._lock:
            if key in self.entries:
                self.entries.move_to_end(key)
                return self.entries[key]
            if key in self._shared:
                self._shared.move_to_end(key)
                return self._shared[key]
        return None

    def lookup(self, source, query, limit, actions=()):
        limit.check()
        key = self.key(source)
        paper = self._get(key)
        hit = paper is not None
        if not hit:
            # Only PyMuPDF needs serialization. Recheck after waiting for a sibling.
            with PDF_LOCK:
                limit.check()
                paper = self._get(key)
                hit = paper is not None
                if not hit:
                    with fitz.open(source["path"]) as doc:
                        paper = Paper.build(doc, limit.check)
                    if self.key(source) != key:
                        raise ValueError("索引期间文件已变化")
                    with self._lock:
                        cache = self._shared if key[0] and key[2] else self.entries
                        cache[key] = paper
                        if len(cache) > 32:
                            cache.popitem(last=False)
        if actions:
            matches, notes = paper.read(actions, limit.check)
        else:
            matches, notes = paper.search(query, source.get("title", "")), []
        table_pages = [row for row in matches if row.get("reading") == "table"
                       or any(t["mode"] == "table" for t in row.get("targets", []))]
        if ("local.table" in getattr(limit, "local_tools", ())
                and (table_pages or not actions and TABLE_QUERY.search(query))):
            with PDF_LOCK, fitz.open(source["path"]) as doc:
                if table_pages:
                    # Keep page text and footnotes. A grid is supplementary and never required.
                    for row in table_pages:
                        tables = table_passages(doc, f"第 {row['page']+1} 页表格", [row], limit)
                        numbers = {table_number(t["heading"]) for t in row["targets"]
                                   if t["mode"] == "table"} - {""}
                        for table in tables:
                            if numbers and table_number(table.get("heading", "")) not in numbers:
                                continue
                            table.update(reading="table", priority=row["priority"])
                            matches.append(table)
                else:
                    matches = table_passages(doc, query, matches, limit) + matches
        with self._lock:
            self._lookups += 1
            self._hits += int(hit)
        return matches, notes, hit
