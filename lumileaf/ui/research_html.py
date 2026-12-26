"""Shared offline report for the desktop, browser and PDF. Only the published answer can supply report content."""
from html import escape
from html.parser import HTMLParser
from pathlib import Path
import re
import subprocess
from secrets import token_hex

from lumileaf.research_agent.evidence_context import quality_text
from lumileaf.research_agent.answer_layout import validate_layout
from lumileaf.research_agent.report_design import checked_plan, plain_plan, sections, plan_tools
from lumileaf.research_agent.storage import content_id
from lumileaf.research_agent.report_composition import native_sections, quarto_sections
from lumileaf.research_agent.citation_format import CITATION, pdf_page
from lumileaf.research_agent.outcome import outcome_sections
from lumileaf.research_agent.report_format import clean_heading, source_labels
from lumileaf.research_agent.report_tools import comparisons, executable, selected_chart, sources_chart
from lumileaf.research_agent.policy import report_tools, skill_enabled
from .theme import theme_color
from .report_charts import chart_html
from .report_figures import diagram_figure
from .math_render import MERMAID_BLOCK, MERMAID_NODE, markdown_html


class _Body(HTMLParser):
    """Keep text, presentation tags and numeric list starts, never supplied URLs or CSS."""
    tags = {"p", "ul", "ol", "li", "table", "tbody", "thead", "tr", "td", "th", "pre", "br",
            "strong", "em", "blockquote", "hr", "code", "sup", "sub", "s", "u", "b", "i"}

    def __init__(self, labels):
        super().__init__()
        self.labels = labels
        self.parts = []
        self.spans = []
        self.code = False

    def handle_starttag(self, tag, attrs):
        if tag == "span":
            style = dict(attrs).get("style") or ""
            tag = ("strong" if "font-weight:700" in style else "em" if "font-style:italic" in style
                   else "code" if "monospace" in style else "")
            self.spans.append(tag)
        if tag == "ol" and re.fullmatch(r"[0-9]{1,9}", start := dict(attrs).get("start") or ""):
            self.parts.append(f'<ol start="{start}">')
        elif tag in self.tags:
            self.parts.append(f"<{tag}>")
        if tag == "pre":
            self.code = True

    def handle_endtag(self, tag):
        if tag == "span" and self.spans:
            tag = self.spans.pop()
        if tag in self.tags and tag not in ("br", "hr"):
            self.parts.append(f"</{tag}>")
        if tag == "pre":
            self.code = False

    def handle_data(self, data):
        def cite(match):
            n = int(match[1])
            if n not in self.labels:
                return match[0]
            return f'<a class="cite" href="#e{n}" data-ref="e{n}">{escape(self.labels[n])}</a>'
        text = escape(data)
        self.parts.append(text if self.code or "code" in self.spans else CITATION.sub(cite, text))


_ASSETS = Path(__file__).resolve().parents[1] / "assets"


def _style(theme, size):
    colors = [theme_color(c, theme) for c in
              ("#0b1019", "#101824", "#e4ebf5", "#a6b8ce", "#66ddda", "#182333", "#334155")]
    variables = "".join(f"--{key}:{value};" for key, value in
                        zip(("bg", "panel", "ink", "muted", "accent", "tint", "line"), colors))
    css = (_ASSETS / "report-tools/report.css").read_text(encoding="utf-8")
    return f":root{{{variables}--size:{int(size)}px}}" + css


def _saved_plan(run, answer, parts, enabled, tools):
    if not skill_enabled(run.get("policy", {}), "answer_layout"):
        return plain_plan(), False
    payload = run.get("answer_layout")
    saved = payload.get("report_design") if isinstance(payload, dict) else None
    if saved is not None:
        try:
            if not isinstance(saved, dict) or saved.get("version") != 1 or saved.get("answer_id") != content_id(answer):
                raise ValueError("stale")
            return checked_plan(saved["plan"], parts, enabled, warn=tools.append), False
        except (KeyError, ValueError, TypeError):
            tools.append("排版方案与正文不符，已保留原文")
            return plain_plan(), False
    # Historical reports can replay their recorded choices. Never infer a
    # new tool request from section count, report length, or a numeric table.
    trace = next((msg for _, msg in reversed(run.get("trace", [])) if msg.startswith("排版选择 · ")), "")
    legacy = dict(engine="quarto" if "Quarto 目录" in trace else "native",
                  mermaid=True, toc="side", numbered=True,
                  sources="bars" if "Visual Explainer 论文引用分布" in trace else "none")
    return checked_plan(legacy, parts, enabled), "local.visual_explainer" in enabled and "Visual Explainer 指标对比" in trace


_FENCE = re.compile(r"^( {0,3})(`{3,}|~{3,})(.*)(?:\n|\Z)", re.M)


def _block(text, labels, draw):
    """Qt emits one pre per line. Render each Markdown fence as one literal block."""
    parser = _Body(labels)
    start = 0
    fences = _FENCE.finditer(text)
    for opening in fences:
        indent, marker, _ = opening.groups()
        closing = next((m for m in fences if m[2].startswith(marker) and not m[3].strip()), None)
        if opening.start() > start:
            parser.feed(markdown_html(text[start:opening.start()], {}, {}, renderer=None))
        end = closing.start() if closing else len(text)
        body = text[opening.end():end].removesuffix("\n")
        if indent:
            body = re.sub(r"^ {0,%d}" % len(indent), "", body, flags=re.M)
        start = closing.end() if closing else len(text)
        if (draw and closing and len(body) <= 16000 and body.strip()
                and MERMAID_BLOCK.fullmatch(text[opening.start():start].removesuffix("\n"))
                and "%%{" not in body and len(MERMAID_NODE.findall(body)) <= 50):
            parser.parts.append(f'<div class="figure">{escape(body.strip())}</div>')
        else:
            parser.parts.append(f"<pre><code>{escape(body)}</code></pre>")
    if start < len(text):
        parser.feed(markdown_html(text[start:], {}, {}, renderer=None))
    parser.close()
    return "".join(parser.parts).strip()


def visual_report(run, tools=None, *, theme=None, size=16):
    tools = [] if tools is None else tools
    answer = next((s["text"] for s in outcome_sections(run) if s["area"] == "answer"), "")
    if not answer:
        raise ValueError("本轮没有可导出的正式回答。")
    evidence = run.get("evidence", [])
    publication = (run.get("workflow") or {}).get("publication") or {}
    used = {int(n) for n in CITATION.findall(answer)}
    used.intersection_update(publication.get("cited", used))
    names = source_labels(evidence)
    labels, references = {}, []
    for n, row in enumerate(evidence, 1):
        if n not in used:
            continue
        labels[n] = names.get(n, f"【E{n}】")
        page = pdf_page(evidence, n)
        location = f" · PDF 第 {page} 页" if page else ""
        source = " · ".join(filter(None, (row.get("title"), row.get("heading"))))
        references.append(f'<details id="e{n}" data-ref="e{n}"><summary>E{n}　{escape(source)}{location}</summary>'
                          f'<p>{escape(row.get("text", ""))}</p></details>')
    enabled = report_tools(run.get("policy", {}))
    parts = sections(answer)
    plan, legacy_tables = _saved_plan(run, answer, parts, enabled, tools)
    mermaid_script = ""
    if plan["mermaid"] or plan["diagrams"]:
        try:
            bundle = (_ASSETS / "mermaid.bundle.js").read_text(encoding="utf-8")
            license_text = (_ASSETS / "mermaid-LICENSE.txt").read_text(encoding="utf-8")
            mermaid_script = f"/*{license_text}*/\n{bundle}"
        except (OSError, UnicodeError):
            tools.append("Mermaid 不可用，已保留原文")
            plan = dict(plan, mermaid=False, diagrams=[])
    payload = run.get("answer_layout")
    payload = payload if isinstance(payload, dict) else {}
    lead = ""
    if (payload.get("blocks") == [answer] and validate_layout(payload.get("layout"), 1, [answer])
            and payload["layout"]["groups"][0]["component"] == "Callout"):
        lead = escape(payload["layout"]["groups"][0]["items"][0]["title"])
    ve = "Visual Explainer" in plan_tools(plan) or legacy_tables
    kit = _ASSETS / "report-tools/visual-explainer"
    kit_css = kit_js = defs = ""
    if ve:
        try:
            kit_css, kit_js, defs = [(kit / name).read_text(encoding="utf-8")
                                     for name in ("kit.css", "kit.js", "defs.svg")]
        except OSError:
            ve = False
            tools.append("Visual Explainer 不可用，已保留原文")
    charts = {}
    failures = rendered = 0

    def render_chart(chart):
        nonlocal failures, rendered
        html = chart_html(chart) if chart and ve else ""
        if not html:
            failures += 1
        else:
            rendered += 1
        return html

    for fig in plan["figures"] if ve else ():
        charts.setdefault((fig["block"], fig["position"]), []).append(fig)
    targets = {item["block"] for fig in plan["figures"] for item in fig.get("items", [])}
    for diagram in plan["diagrams"]:
        charts.setdefault((diagram["block"], diagram["position"]), []).append(diagram)
        targets.update(edge["block"] for edge in diagram["edges"])

    def fragment(block, label=""):
        i, text = block["id"], block["text"]

        def illustrations(position):
            result = []
            for fig in charts.get((i, position), ()):
                if "edges" in fig:
                    result.append(diagram_figure(fig))
                    continue
                chart = selected_chart(text, fig)
                if chart and "basis" in fig:
                    chart = dict(chart, basis=fig["basis"])
                result.append(render_chart(chart))
            return "".join(result)
        before = illustrations("before")
        if legacy_tables and ve:
            before += "".join(render_chart(chart) for chart in comparisons(text))
        content = _block(text, labels, plan["mermaid"])
        if ve and i in targets:
            content = f'<div id="pr-b{i}" data-ref="pr-b{i}" class="pr-original">{content}</div>'
        left, right = illustrations("left"), illustrations("right")
        if left or right:
            cells = "".join(f"<div>{item}</div>" for item in (left, content, right) if item)
            content = f'<div class="pr-aside">{cells}</div>'
        after = illustrations("after")
        attr = f' data-label="{escape(label)}"' if label else ""
        return f'<div data-pr-block="{i}"{attr}>{before}{content}{after}</div>'

    chapters, opening = [], ""
    groups = {group["start"]: group for group in plan["groups"]}
    for part in parts:
        title, blocks = part["title"], part["blocks"]
        items = []
        offset = 0
        while offset < len(blocks):
            block = blocks[offset]
            group = groups.get(block["id"], {})
            count = group.get("end", block["id"]) - block["id"] + 1
            labels_for_tabs = group.get("labels", [""] * count)
            cells = [fragment(b, label) for b, label in zip(blocks[offset:offset+count], labels_for_tabs)]
            if not title and not offset and not group and not payload.get("report_design"):
                # Retain the historical opening paragraph and original callout.
                match = re.match(r'(<div data-pr-block="1">)<p>(.*?)</p>(.*)</div>$', cells[0], re.S)
                if match:
                    heading = f"<h2>{lead}</h2>" if lead else ""
                    opening = f'<section class="lead">{heading}<p>{match[2]}</p></section>'
                    cells = [match[1] + match[3] + "</div>"] if match[3].strip() else []
            if cells:
                items.append((group.get("style", "prose"), cells, group.get("ratio", 50)))
            offset += count
        if title or items:
            chapters.append((clean_heading(title) if plan["numbered"] else title, items))
    result = None
    if plan["engine"] == "quarto":
        cli = executable("quarto")
        if cli:
            try:
                result = quarto_sections(cli, chapters, plan)
                tools.append("Quarto")
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        if not result:
            tools.append("Quarto 不可用，已用内置目录")
    links, content = result or native_sections(chapters, plan)
    diagrams = 'class="figure"' in content
    if references:
        links += f'<a href="#sources">引用依据 · {len(references)} 段</a>'
        chart = sources_chart(answer, evidence, used, minimum=1) if ve and plan["sources"] != "none" else None
        figure = render_chart(dict(chart, kind=plan["sources"])) if chart else ""
        content += '<section id="sources"><h2>引用依据</h2>' + figure + "".join(references) + '</section>'
    if not rendered and plan["register"] == "none":
        ve = False
        kit_css = kit_js = defs = ""
    if ve:
        tools.append("Visual Explainer")
    if failures:
        tools.append(f"{failures} 幅图缺少可验证数据或组件不可用，已保留原文")
    question = escape(run["question"])
    nonce = token_hex(16)
    scripts = [kit_js] if kit_js else []
    if diagrams:
        tools.append("Mermaid")
        scripts.append(mermaid_script)
    scripts.append((_ASSETS / "report-tools/report.js").read_text(encoding="utf-8"))
    script = "".join(f'<script nonce="{nonce}">{source}</script>' for source in scripts)
    policy = f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'"
    state = run.get("workflow") or {}
    status = quality_text(state) if publication else ""
    status = status or run["status"]
    if not publication:
        status += " · 历史回答，未记录独立审查"
    nav = ""
    if links and plan["toc"] != "none":
        tracking = ' class="ve-toc"' if ve else ""
        nav = f'<nav{tracking}><details><summary>目录</summary>{links}</details></nav>'
    grid = ' class="grid"' if nav and plan["toc"] == "side" else ' class="pr-top"'
    register = plan["register"] if ve else "none"
    width = plan["width"]
    return (f'<!doctype html><html lang="zh-CN" data-register="{register}" data-width="{width}"><meta charset="utf-8"><title>{question}</title>'
            f'<meta http-equiv="Content-Security-Policy" content="{policy}">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<style>{kit_css}{_style(theme, size)}</style><body>{defs}<main><header><small><strong>研究报告</strong>{escape(status)}</small>'
            f'<h1>{question}</h1></header><article>{opening}<div{grid}>{nav}'
            f'<div class="body">{content}</div></div></article></main>{script}</body></html>')
