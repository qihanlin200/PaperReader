"""Offline Visual Explainer figures for checked excerpts and ordered table series."""
from html import escape

from lumileaf.research_agent.report_diagrams import mermaid_source


_NAMES = {"overview": "图文导览", "compare": "对照阅读", "timeline": "阶段演变",
          "decision": "条件与应对", "dots": "数值对比", "trend": "趋势"}
_BASIS = {"example": "教学示例", "proposal": "方案建议", "reported": "报告数据"}


def figure_note(spec):
    if spec.get("basis") == "reported" and "rows" not in spec:
        return ""
    label = _BASIS.get(spec.get("basis"))
    return f'<span class="pr-basis">{label}</span>' if label else ""


def diagram_figure(spec):
    kind = spec["kind"]
    title = "交互时序" if kind == "sequence" else "流程与分支"
    blocks = dict.fromkeys(edge["block"] for edge in spec["edges"])
    links = "".join(f'<a href="#pr-b{i}" data-ref="pr-b{i}">第 {i} 段 ↗</a>' for i in blocks)
    return (f'<figure class="pr-visual pr-diagram" data-kind="{kind}">'
            f'<figcaption>{figure_note(spec)}{title}<small>点击图示放大</small></figcaption>'
            f'<div class="figure">{escape(mermaid_source(spec))}</div>'
            f'<div class="pr-origins">原文依据{links}</div></figure>')


def _excerpts(chart):
    kind = chart["kind"]
    items = []
    for index, item in enumerate(chart["items"], 1):
        target = item["block"]
        label, detail = item["label"], item["detail"]
        # Do not repeat an entire sentence as both the condition and the result.
        if label.rstrip("。.!！") == detail.rstrip("。.!！"):
            detail = ""
        elif detail.startswith(label) and detail[len(label):].startswith(("：", ":", "，", ",")):
            detail = detail[len(label)+1:].strip()
        mark = f'<span class="pr-stop">{index:02}</span>' if kind in ("overview", "timeline") else ""
        arrow = '<span class="pr-arrow" aria-hidden="true">→</span>' if kind == "decision" and detail else ""
        date = f'<span class="pr-date">{escape(item["date"])}</span>' if "date" in item else ""
        description = f'<span class="pr-detail">{escape(detail)}</span>' if detail else ""
        items.append(
            f'<li><a href="#pr-b{target}" data-ref="pr-b{target}">{mark}<b>{date}{escape(label)}</b>{arrow}'
            f'{description}'
            f'<span class="pr-jump" aria-label="定位原文第 {target} 段">↗</span></a></li>')
    return f'<ol class="pr-{kind}">{"".join(items)}</ol>'


def _dots(chart):
    rows, unit = chart["rows"], escape(chart["unit"])
    values = [value for _, value in rows]
    start, end = min(values, key=float), max(values, key=float)
    # A dot encodes position, not length. Include both endpoints in the key.
    if float(start) == float(end):
        start = "0"
    low, high = float(start), float(end)
    axis = f'<div class="pr-scale"><span>{escape(start)}{unit}</span><span>{escape(end)}{unit}</span></div>'
    marks = []
    for name, value in rows:
        percent = (float(value) - low) * 100 / (high - low)
        marks.append(f'<span>{escape(name)}</span><span class="pr-track">'
                     f'<i style="left:{percent:.5f}%"></i></span><b>{escape(value)}{unit}</b>')
    return f'<div class="pr-dots">{axis}{"".join(marks)}</div>'


def _trend(chart):
    rows, unit = chart["rows"], escape(chart["unit"])
    peak = max(float(v) for _, v in rows)
    step = max(90, 10 * (len(unit) + max(len(value) for _, value in rows)) + 14)
    width = max(560, len(rows) * step)
    compact = (len(rows) <= 6 and all(len(name) <= 3 and len(value + unit) <= 5 for name, value in rows))
    minimum = 310 if compact else width
    points, labels = [], []
    for i, (name, value) in enumerate(rows):
        x = step / 2 + i * (width - step) / (len(rows) - 1)
        y = 176 - float(value) / peak * 134
        points.append(f"{x:.2f},{y:.2f}")
        # The original table remains directly accessible, including long labels.
        label = name if len(name) <= 6 else name[:5] + "…"
        labels.append(f'<g><title>{escape(name)} · {escape(value)}{unit}</title>'
                      f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4"/>'
                      f'<text x="{x:.2f}" y="{y-12:.2f}">{escape(value)}{unit}</text>'
                      f'<text x="{x:.2f}" y="202">{escape(label)}</text></g>')
    return (f'<div class="pr-plot"><svg class="pr-trend" viewBox="0 0 {width} 218" role="img" '
            f'aria-label="{escape(chart["title"])}" style="min-width:{minimum}px" data-compact="{int(compact)}">'
            f'<path d="M24 176H{width-24}"/><text x="12" y="180">0</text>'
            f'<polyline points="{" ".join(points)}"/>{"".join(labels)}</svg></div>')


def report_figure(chart):
    kind = chart["kind"]
    title = chart.get("caption") or _NAMES[kind]
    if any(title == item["label"] for item in chart.get("items", ())):
        title = _NAMES[kind]
    hint = ""
    if kind in ("trend", "dots"):
        body = _trend(chart) if kind == "trend" else _dots(chart)
        title = chart["title"]
    else:
        body = _excerpts(chart)
        hint = '<small>选择条目定位原文</small>'
    return (f'<figure class="ve-chart pr-visual" data-kind="{kind}">'
            f'<figcaption>{figure_note(chart)}{escape(title)}{hint}</figcaption>{body}</figure>')
