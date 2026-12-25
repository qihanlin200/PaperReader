"""Bounded deterministic helpers over already-authorized local sources."""
import csv
from collections import Counter
from io import StringIO
from math import isfinite
import re
from statistics import fmean


TABLE_QUERY = re.compile(r"表格|表\s*\d|数据表|实验表|\btable\b", re.I)
TABLE_CAPTION = re.compile(r"^(?:table|表)\s*([A-Z]?\d+(?:\.\d+)*)(?![a-z0-9])", re.I)
TABLE_NOTE = re.compile(r"^(?:notes?\s*[:.]|注[：:]|[*†‡]|units?\s*:|单位[：:])", re.I)


_INTEGER = r"[0-9]{1,15}"
_SUM = re.compile(rf"(?<![0-9.,+*/−-])({_INTEGER}(?:[+-]{_INTEGER}){{1,12}})[=|]({_INTEGER})(?![0-9.,+*/%-])")


def request_calculation(request, goal, paragraphs):
    """Identify explicit integer sums/differences grounded solely in the user's inputs."""
    description = goal.get("text", "") + " " + goal.get("verify", "")
    if (goal.get("kind") != "analysis"
            or not re.search(r"算清|计算|算出|推算|核算|预算|calculate|budget", description, re.I)
            or re.search(r"论文|文献|原文|作者|实验|实测|基准|数据集|paper|study|benchmark", description, re.I)):
        return None

    def clean(text):
        return re.sub(r"(?<=[0-9]),(?=[0-9]{3}(?![0-9]))", "", text.replace("−", "-"))

    inputs = Counter(re.findall(rf"(?<![0-9.,-]){_INTEGER}(?![0-9.]|,[0-9])", clean(request)))
    verified = []
    for paragraph in paragraphs:
        # Permit a Markdown table boundary between the expression and its result.
        line = re.sub(r"[ \t]|\*\*|\x60", "", clean(paragraph))
        for expr, result in _SUM.findall(line):
            terms = re.findall(rf"[+-]?{_INTEGER}", expr)
            operands = Counter(t.lstrip("+-") for t in terms)
            if operands - inputs or sum(map(int, terms)) != int(result):
                return None
            verified.append(f"{expr}={result}")
    return list(dict.fromkeys(verified)) or None


def table_number(label):
    match = TABLE_CAPTION.match(label)
    return match[1].casefold() if match else ""


def table_context(blocks, bbox):
    """Only bind an adjacent caption or note, never all captions from the page."""
    x0, y0, x1, y1 = bbox
    neighbors = []
    for block in blocks:
        left, top, right, bottom, text = block[:5]
        if right <= x0 or left >= x1:
            continue
        gap = max(y0-bottom, top-y1)
        if -2 <= gap <= 48 and (TABLE_CAPTION.match(text.strip()) or TABLE_NOTE.match(text.strip())):
            neighbors.append((gap, text.strip(), tuple(block[:4])))
    captions = [b for b in neighbors if TABLE_CAPTION.match(b[1])]
    notes = [b for b in neighbors if TABLE_NOTE.match(b[1])]
    return ([min(captions)] if captions else []) + notes


def table_passages(document, question, matches, limit):
    if not TABLE_QUERY.search(question):
        return []
    page = re.search(r"第\s*(\d{1,5})\s*页", question)
    pages = [int(page[1]) - 1] if page else list(dict.fromkeys(p["page"] for p in matches))[:2]
    results = []
    for number in pages:
        if not 0 <= number < len(document):
            continue
        limit.check()
        sheet = document[number]
        try:
            tables = sheet.find_tables().tables
            blocks = sheet.get_text("blocks", sort=True) if tables else []
            for table in tables[:2]:
                rows = table.extract()
                header = getattr(table, "header", None)
                if header and header.external and header.names:
                    rows = [header.names, *rows]
                grid = ["\t".join(cell or "" for cell in row) for row in rows]
                context = table_context(blocks, table.bbox)
                captions = [s for _, s, _ in context if TABLE_CAPTION.match(s)]
                notes = [s for _, s, _ in context if TABLE_NOTE.match(s)]
                lines = captions + grid + notes
                text = "\n".join(lines)
                if grid and text.strip() and len(text.encode()) <= 12000:
                    boxes = [tuple(table.bbox)]
                    if header and header.external:
                        boxes.append(tuple(header.bbox))
                    results.append(dict(page=number, text=text, table=True,
                                        heading=captions[0][:90] if captions else "",
                                        grid_lengths=list(map(len, lines)), grid_start=len(captions),
                                        grid_stop=len(captions)+len(grid),
                                        rects=(*boxes, *(box for _, _, box in context))))
        except (RuntimeError, ValueError, IndexError, TypeError):
            # Optional table parsing must never discard the ordinary passages.
            continue
    return results


def column_summary(source, question):
    name = source["title"].lower()
    if not name.endswith((".csv", ".tsv")) or not re.search(
            r"统计|均值|平均|最[大小]值|\b(mean|average|minimum|maximum)\b", question, re.I):
        return None
    text = source["text"]
    if len(text) > 500_000:
        return None
    try:
        reader = csv.reader(StringIO(text), delimiter="\t" if name.endswith(".tsv") else ",", strict=True)
        headers = next(reader)
        if not 0 < len(headers) <= 64 or len(headers) != len(set(headers)):
            return None
        rows = [row for row in reader if row]
        if not rows or any(len(row) != len(headers) for row in rows):
            return None
        summaries = []
        for name, values in zip(headers, zip(*rows)):
            try:
                values = [float(x) for x in values]
                if not name.strip() or not all(map(isfinite, values)):
                    continue
                average = fmean(values)
            except (ValueError, OverflowError):
                continue
            summaries.append(f"{name[:60]} 均值 {average:.8g}，最小 {min(values):.8g}，最大 {max(values):.8g}")
        if summaries:
            return f"共 {len(rows)} 行。" + "。".join(summaries[:8])
    except (StopIteration, csv.Error):
        return None
