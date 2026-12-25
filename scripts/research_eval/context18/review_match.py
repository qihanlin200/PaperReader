"""Deterministic evidence and annotation matching. No model access."""
import re
import unicodedata
from decimal import Decimal
from pathlib import Path
from urllib.parse import unquote

DIMS = {"task": "任务回应", "mechanism": "实现或论证机制", "facts": "事实与数值", "conditions": "适用条件与边界"}
CITE = re.compile(r"(?:【|\[)\s*E\d{1,6}(?:\s*[,、;；]\s*E\d{1,6})*\s*(?:】|\])|(?<![a-z0-9.])E\d{1,6}(?!\d)", re.I)
RANGE = r"\d{1,4}(?:\s*[-‐‑–—~至到]\s*\d{1,4})?"
PAGE = re.compile(
    r"(?:pdf\s*(?:页码?|第)?\s*[:：]?\s*|(?<![a-z])(?:pp?|pages?)\s*\.?\s*|#page=|页码?\s*[:：]\s*)"
    r"(" + RANGE + r"(?:\s*[,、]\s*" + RANGE + r")*)(?!\d|\.\d)|"
    r"第?\s*(" + RANGE + r"(?:\s*[,、]\s*" + RANGE + r")*)\s*页", re.I)
DOCKEY = re.compile(r"(?<!\d)\d{4}\.\d{4,5}(?:v\d+)?(?:\.pdf)?", re.I)
MARKS = re.compile(r"[\x60*]|__")
NUM_COMMA = re.compile(r"(?<=\d),(?=\d{3}(?:\D|$))")
KNUMBER = re.compile(r"(?<![\d.])(\d{1,8}(?:\.\d{1,6})?)\s*k(?=tokens?|[^a-z\d]|$)", re.I)
BULLET = re.compile(r"^\s*(?:#{1,6}\s|[-+*]\s|\d+[.)、]\s|\||\x60{3}|~~~|>\s)")
BIBLIO = re.compile(r"^#{1,6}\s*(?:参考文献|references|引用索引|参考资料|证据索引|来源索引)\s*$", re.I)
LOC_RADIUS = 260


def normalize(s):
    s = MARKS.sub("", unicodedata.normalize("NFKC", s))
    s = NUM_COMMA.sub("", s)
    s = KNUMBER.sub(lambda m: format((Decimal(m[1]) * 1000).normalize(), 'f'), s)
    return re.sub(r"\s+", "", s)


def prose(s):
    s = CITE.sub(" ", s)
    s = DOCKEY.sub(" ", s)
    s = PAGE.sub(" ", s)
    s = re.sub(r"\]\([^)]+\)", "]", s)
    return normalize(s)


def sections(text):
    """1-based line numbers, paragraph boundaries and separate table rows."""
    current, first, heading = [], 1, ""
    bibliography = False
    for line_no, line in enumerate(text.splitlines() + [""], 1):
        line = unquote(unicodedata.normalize("NFKC", line.strip()))
        if not line or BULLET.match(line) or (current and BULLET.match(current[-1])):
            if current and not bibliography:
                yield first, "\n".join(current), heading
            current = []
        if not line:
            continue
        if line.startswith("#"):
            bibliography = bool(BIBLIO.fullmatch(line))
            heading = line
        if not current:
            first = line_no
        current.append(line)


def page_numbers(marker):
    for item in re.split(r"[,、]", marker):
        numbers = [int(n) for n in re.findall(r"\d+", item)]
        if len(numbers) == 1:
            yield numbers[0]
        elif len(numbers) == 2 and 0 <= numbers[1] - numbers[0] <= 8:
            yield from range(numbers[0], numbers[1] + 1)


def paper_names(rules):
    aliases = {}
    for rule in rules:
        for source in rule.get("sources", []):
            name = source["file"]
            aliases.setdefault(name, set()).update([name, Path(name).stem, *source.get("aliases", [])])
    return {name: re.compile(r"(?<![a-z0-9])(?:" + "|".join(
            re.escape(a) for a in sorted(words, key=lambda a: (-len(a), a))) + r")(?![a-z0-9])", re.I)
            for name, words in aliases.items()}


def resolve_refs(raw, heading, aliases, citations):
    """Match reference IDs, PDF links, names beside pages and single-paper headings."""
    results = set()
    for marker in CITE.finditer(raw):
        for key in re.findall(r"E\d+", marker.group().upper()):
            entry = citations.get(key, {})
            if isinstance(entry, dict) and entry.get("file") and type(entry.get("page")) is int:
                results.add((entry["file"], entry["page"], key))
    def names(s):
        hits = {(m.start(), name) for name, pattern in aliases.items() for m in pattern.finditer(s)}
        for m in DOCKEY.finditer(s):
            if not any(pos == m.start() for pos, _ in hits):
                hits.add((m.start(), m[0].lower()))
        return sorted(hits)
    clean = MARKS.sub("", raw)
    papers = names(clean)
    header = {name for _, name in names(heading)}
    for m in PAGE.finditer(clean):
        before = [(pos, name) for pos, name in papers if pos < m.start() and
                  m.start() - pos <= 110 and not re.search(r"[。！？\n；;]", clean[pos:m.start()])]
        after = [(pos, name) for pos, name in papers if m.end() <= pos <= m.end() + 12 and
                 not re.search(r"[。！？\n；;]", clean[m.end():pos])]
        paper = before[-1][1] if before else after[0][1] if after else None
        if not paper and len({n for _, n in papers}) == 1 and len(clean) <= LOC_RADIUS:
            paper = papers[0][1]
        if not paper and len(header) == 1 and not papers:
            paper = next(iter(header))
        if paper:
            for n in page_numbers(m[1] or m[2]):
                results.add((paper, n, m[0].strip()))
    return sorted(results)


def segment(text, rules, citations):
    aliases = paper_names(rules)
    result = []
    for line, raw, heading in sections(text):
        body = prose(raw)
        if body:
            result.append(dict(line=line, text=body,
                               refs=resolve_refs(raw, heading, aliases, citations)))
    return result


def local_match(text, patterns):
    """Find every expression within one 260-character window."""
    if len(text) <= LOC_RADIUS:
        hits = [p.search(text) for p in patterns]
        return hits if all(hits) else None
    # The leftmost hit may come from any one of the expressions.
    for start in sorted({m.start() for p in patterns for m in p.finditer(text)}):
        hits = [p.search(text, start) for p in patterns]
        if all(hits) and max(h.end() for h in hits) <= start + LOC_RADIUS:
            return hits
    return None


def matched(rule, blocks):
    expected = {(source["file"], n) for source in rule.get("sources", []) for n in source["pages"]}
    patterns = [re.compile(p, re.I) for p in rule["all"]]
    local = rule.get("scope", "local") == "local"
    result = dict(id=rule["id"], label=rule["label"], dimension=rule.get("dimension", "error"),
                  scope="local" if local else "document", hit=False, source_hit=False if expected else None,
                  expected=[dict(file=f, page=n) for f, n in sorted(expected)], evidence=[])
    exclusions = [re.compile(p, re.I) for p in rule.get("exclude", [])]
    if exclusions:
        blocks = [b for b in blocks if not any(p.search(b["text"]) for p in exclusions)]
    candidates = []
    if local:
        for block in blocks:
            hits = local_match(block["text"], patterns)
            if hits:
                candidates.append((block, hits))
    else:
        for p in patterns:
            hits = [(b, [p.search(b["text"])]) for b in blocks if p.search(b["text"])]
            if not hits:
                return result
            candidates.extend(hits)
    if not candidates:
        return result
    result["hit"] = True

    def relevant(item):
        return any((f, page) in expected for f, page, _ in item[0]["refs"])

    if expected:
        result["source_hit"] = any(map(relevant, candidates))
    if local:
        candidates = sorted(candidates, key=lambda p: not relevant(p))[:1]
    else:
        chosen = {}
        for b, hits in sorted(candidates, key=lambda p: not relevant(p)):
            chosen.setdefault(hits[0].re.pattern, (b, hits))
        candidates = list(chosen.values())
    for b, hits in candidates:
        start, end = min(h.start() for h in hits), max(h.end() for h in hits)
        quote = b["text"][max(0, start-22):end+22]
        result["evidence"].append(dict(line=b["line"], normalized=quote,
            refs=[dict(file=f, page=page, marker=k) for f, page, k in b["refs"]]))
    return result
