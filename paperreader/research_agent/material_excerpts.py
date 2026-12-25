"""Extract bounded, verbatim PDF spans without changing the stored evidence."""
import re

from paperreader.services.retrieval import terms
from .local_tools import TABLE_CAPTION, TABLE_NOTE


GAP = "\n〔中间省略〕\n"
SECTION = re.compile(r"^\d+(?:\.\d+)*\.?(?:\s+[A-Z\u3400-\u9fff]|$)")
FIGURE = re.compile(r"^(?:fig(?:ure)?\.?|图)\s*\d", re.I)
UNIT = re.compile(r"^(?:units?|单位|[%％]|m?s|[kmg]?hz|[kmg]?b|[μµ]s|秒|毫秒)$", re.I)


CONFIG = re.compile(r"hyperparameter|configuration|runtime constant|default|参数设置|配置|默认", re.I)
_SETTING = re.compile(r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\s*(?:[(:=]\s*)?\d")


def configuration_spans(row):
    """Keep a named configuration with its values, flattened table headings and units."""
    text = row["text"]
    if not CONFIG.search(row.get("heading", "")) or not _SETTING.search(text):
        return []
    # A page can begin with the end of an unrelated section.
    for start, end in _blocks(row):
        block = text[start:end].strip()
        if (CONFIG.search(block) and (TABLE_CAPTION.match(block) or len(block) < 120)
                and _SETTING.search(text, start)):
            return [[start, len(text)]]
    return []


def excerpt_text(text, spans):
    return GAP.join(text[a:b] for a, b in spans)


def merged(spans):
    result = []
    for a, b in sorted(spans, key=lambda span: span[0]):
        if result and a <= result[-1][1] + 1:
            result[-1][1] = max(result[-1][1], b)
        else:
            result.append([a, b])
    return result


def _grid(item, tokens, fits, minimum):
    """Keep the caption, header, row labels, units and notes with intact matching rows."""
    text = item["text"]
    spans, offset = [], 0
    for size in item.get("grid_lengths", []):
        spans.append((offset, offset + size))
        offset += size + 1
    start, stop = item.get("grid_start", 0), item.get("grid_stop", len(spans))
    if not spans:
        # Older grids have no cell boundaries. Only unambiguous, uniform TSV is safe.
        for line in text.split("\n"):
            spans.append((offset, offset + len(line)))
            offset += len(line) + 1
        start = int(bool(TABLE_CAPTION.match(text)))
        stop = next((i for i, (a, b) in enumerate(spans) if TABLE_NOTE.match(text[a:b])), len(spans))
    cells = [text[a:b].split("\t") for a, b in spans[start:stop]]
    if len(cells) < 3 or len(cells[0]) < 2 or any(len(row) != len(cells[0]) for row in cells):
        return []
    required = spans[:start+1] + spans[stop:]
    choices = []
    numeric = next((i for i, row in enumerate(cells[1:], start+1)
                    if any(re.search(r"\d", cell) for cell in row[1:])), start+1)
    for i, row in enumerate(cells[1:], start+1):
        a, b = spans[i]
        # Empty cells can be merged headers, units or group boundaries. Do not
        # detach a data row from them or from multi-line cell contents.
        if (i < numeric or any(not cell.strip() for cell in row) or TABLE_NOTE.match(text[a:b])
                or any(UNIT.fullmatch(cell.strip(" ()[]")) for cell in row[1:])):
            required.append((a, b))
        else:
            choices.append((len(tokens.intersection(terms(text[a:b]))), a, b))
    selected = []
    for _, a, b in sorted(choices, key=lambda c: -c[0]):
        candidate = merged(required + selected + [(a, b)])
        if fits(candidate):
            if minimum:
                return candidate
            selected.append((a, b))
    return merged(required + selected) if selected else []


def _blocks(item):
    text = item["text"]
    ends = item.get("block_ends")
    if not ends:
        # Archived pages lack block metadata. Wrapped PDF lines are not paragraphs.
        ends = [m.start() for m in re.finditer(r"\n{2,}|(?<=[。！？.!?])\n(?=\S)", text)]
    start = 0
    for end in ends:
        if start < end:
            yield start, end
        start = end + 1
    if start < len(text):
        yield start, len(text)


def caption_spans(row, tokens):
    """Locate a numeric example or named configuration without detaching its caption."""
    text = row["text"]
    blocks = list(_blocks(row))
    for i, (a, b) in enumerate(blocks):
        caption = text[a:b].strip()
        if TABLE_CAPTION.match(caption) and CONFIG.search(caption[:160]):
            # Stop before the next independent section or chart, never select bare cells.
            for start, end in blocks[i+1:]:
                block = text[start:end].strip()
                if (TABLE_CAPTION.match(block) or FIGURE.match(block) or SECTION.match(block)
                        or re.match(r"^[A-Z]\s+[A-Z]", block)):
                    break
                b = end
            if not _SETTING.search(text, a, b):
                continue
            kind = "配置表"
        elif FIGURE.match(caption):
            title = re.split(r"[.。！？\n]", FIGURE.sub("", caption), maxsplit=1)[0]
            if len(tokens.intersection(terms(title))) < 2:
                continue
            # Some PDFs put the graph labels above the caption and its explanation below.
            for start, end in reversed(blocks[:i]):
                label = text[start:end]
                if len(label) > 140 or not re.search(r"\d", label) or FIGURE.match(label) or TABLE_CAPTION.match(label):
                    break
                a = start
            if i+1 < len(blocks):
                start, end = blocks[i+1]
                following = text[start:end]
                if (tokens.intersection(terms(following)) and not FIGURE.match(following)
                        and not TABLE_CAPTION.match(following) and not SECTION.match(following)):
                    b = end
            if len(re.findall(r"\d+(?:[.,]\d+)*", text[a:b])) < 3:
                continue
            kind = "图示与案例"
        else:
            continue
        overlap = len(tokens.intersection(terms(text[a:b])))
        if overlap >= 3 and b-a <= 3600:
            yield overlap, kind, caption.splitlines()[0][:100], [[a, b]]


def _paragraphs(item, tokens, fits, minimum):
    text = item["text"]
    headings = [t["heading"] for t in item.get("targets", [])] or [item.get("heading", "")]
    headings = [" ".join(h.casefold().split()) for h in headings if h]
    ranked = []
    pending = None
    inside = table = False
    for a, b in _blocks(item):
        block = text[a:b].strip()
        if not block:
            continue
        label = " ".join(block.casefold().split())
        direct = any(h in label[:len(h)+12] for h in headings)
        if TABLE_CAPTION.match(block):
            # Flattened PDF cells are ambiguous. Use the structured grid instead.
            table, pending, inside = True, None, False
            continue
        if direct or SECTION.match(block):
            table = False
            # A parent heading can immediately precede a numbered subsection.
            if pending is None or not inside:
                inside, pending = direct, None
        if table or "\t" in block:
            continue
        if FIGURE.match(block):
            pending = None
        # Keep section labels with the paragraph that follows, never on their own.
        if len(block) < 90 and not block.endswith((".", "。", "！", "？", "!", "?")):
            if pending is None:
                pending = a
            continue
        if pending is not None:
            a, pending = pending, None
        paragraph = text[a:b]
        if len(paragraph.strip()) < 24 and not inside and paragraph.isascii():
            continue
        words = set(terms(paragraph))
        overlap = len(tokens & words)
        if inside or overlap:
            # Give every requested section a first paragraph before its continuations.
            first = inside and any(h in " ".join(paragraph.casefold().split()) for h in headings)
            ranked.append(((first, inside, overlap), a, b))
    selected = []
    for (first, _, _), a, b in sorted(ranked, key=lambda p: p[0], reverse=True):
        if minimum and selected and not first:
            break
        candidate = merged(selected + [(a, b)])
        if fits(candidate):
            selected = candidate
    return selected


def select_spans(item, tokens, fits, *, minimum=False):
    """Abstain if the page cannot be split without losing structural context."""
    if item.get("kind") != "paper" or item.get("calculated"):
        return []
    if item.get("table"):
        return _grid(item, tokens, fits, minimum)
    if (item.get("reading") in ("table", "algorithm") or item.get("object_type") == "algorithm"
            or any(t["mode"] in ("table", "algorithm") for t in item.get("targets", []))):
        return []
    return _paragraphs(item, tokens, fits, minimum)
