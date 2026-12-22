"""Bounded deterministic helpers over already-authorized local sources."""
import csv
from io import StringIO
from math import isfinite
import re
from statistics import fmean


def table_passages(document, question, matches, limit):
    if not re.search(r"表格|表\s*\d|数据表|实验表|\btable\b", question, re.I):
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
            for table in sheet.find_tables().tables[:2]:
                rows = table.extract()
                text = "\n".join("\t".join(cell or "" for cell in row) for row in rows)[:1600]
                if text.strip():
                    results.append(dict(page=number, text=text, rects=(tuple(table.bbox),), table=True))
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
