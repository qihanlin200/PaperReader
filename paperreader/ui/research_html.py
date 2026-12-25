"""Offline visual report export. Only the published answer can supply report content."""
from html import escape
from html.parser import HTMLParser
from pathlib import Path
import re
import subprocess
from secrets import token_hex

from paperreader.research_agent.citation_format import CITATION, pdf_page
from paperreader.research_agent.outcome import outcome_sections
from paperreader.research_agent.report_format import clean_heading, section_title, source_labels, visual_markdown
from paperreader.research_agent.report_tools import comparisons, executable, quarto_structure, sources_chart, use_quarto
from paperreader.research_agent.policy import report_tools
from paperreader.research_agent.skills import markdown_sections
from .report_charts import chart_html
from .math_render import MERMAID_BLOCK, MERMAID_NODE, markdown_html


class _Body(HTMLParser):
    """Keep text and presentation tags from Qt, never supplied URLs, CSS or attributes."""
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
        if tag in self.tags:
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
            return f'<a class="cite" href="#e{n}">{escape(self.labels[n])}</a>'
        text = escape(data)
        self.parts.append(text if self.code or "code" in self.spans else CITATION.sub(cite, text))


_STYLE = """
*{box-sizing:border-box}html{scroll-padding-top:24px}body{margin:0;background:#f6f5f1;color:#172e32;
font:16px/1.85 system-ui,"PingFang SC",sans-serif}main{max-width:1140px;margin:auto;padding:52px 5vw 80px}
header{border-top:4px solid #176963;padding:24px 0 12px}small,nav b{color:#126860;font-weight:650;letter-spacing:.06em}
h1{font-size:clamp(28px,4vw,44px);line-height:1.3;margin:12px 0 24px}h2{font-size:22px;line-height:1.5;
margin:0 0 18px;color:#125c58}p{margin:.7em 0}a{color:#086b68;text-decoration:none}a:hover{text-decoration:underline}
.grid{display:grid;grid-template-columns:210px minmax(0,1fr);gap:34px}nav{align-self:start;position:sticky;top:24px;
font-size:14px}nav a{display:block;border-bottom:1px solid #d5dfdb;padding:11px 0;color:#375357;line-height:1.6}
article{min-width:0;overflow-wrap:anywhere}section{padding:26px 30px;background:white;border:1px solid #dce4df;
border-radius:14px;margin-bottom:18px;overflow-x:auto}section.lead{background:#e4f2ee;border:0}
.lead p:first-child{font-size:19px;font-weight:600;line-height:1.75;margin-top:0}.lead p:last-child{margin-bottom:0}
.bars{margin:1.4em 0;padding:16px;background:#f3f8f6;border-radius:10px}
.bars svg{display:block;width:100%;max-width:440px;margin:12px auto 0;height:auto}
.bars figcaption{text-align:center;font-weight:600;color:#185b58}
nav ul{padding:0;list-style:none;margin:0}nav h2{font-size:15px;margin-bottom:0}
.header-section-number{font-variant-numeric:tabular-nums;margin-right:.35em}
.figure{white-space:pre-wrap;overflow:auto;text-align:center;background:#fafbf9;padding:14px 0;border-radius:10px}
.figure svg{width:100%;height:auto;display:block;margin:auto}p:empty{display:none}table{border-collapse:collapse;width:100%;font-size:15px}
td,th{padding:11px 14px;text-align:left;vertical-align:top;border-bottom:1px solid #dce4df}
td p,th p{margin:0}tr:nth-child(odd){background:#f5f8f6}tr:first-child{background:#185b58;color:#fff}
.cite{font-size:.84em;line-height:1.6;background:#e5f3ef;border-radius:5px;padding:2px 3px;box-decoration-break:clone}
pre{margin:0;white-space:pre-wrap}code{font-size:.9em;background:#eef2f1}details{padding:13px 0;border-top:1px solid #ddd}
summary{font-weight:550;cursor:pointer}details:target{background:#fff3d9}details p{white-space:pre-wrap;font-size:14px}
@media(max-width:800px){main{padding:20px 4vw}.grid{display:block}nav{position:static;margin-bottom:22px}
nav a{padding:6px 0}section{padding:18px}td,th{padding:8px}}@media print{nav{display:none}.grid{display:block}
main{padding:0}h2,summary{break-after:avoid}tr,.figure{break-inside:avoid}body{font-size:12pt}}
"""
_DRAW = """
paperreaderMermaid.initialize({startOnLoad:false, securityLevel:'strict', theme:'base', htmlLabels:false,
  maxTextSize:16000, maxEdges:150, flowchart:{htmlLabels:false,rankSpacing:28},
  sequence:{mirrorActors:false,actorMargin:40,width:125},
  themeVariables:{primaryColor:'#e1f1ed',primaryBorderColor:'#367c74',primaryTextColor:'#123436',
    actorBkg:'#d9eee8',actorBorder:'#388179',actorTextColor:'#143f3a',signalColor:'#285b59',
    signalTextColor:'#183f3f',lineColor:'#39786c',labelBoxBkgColor:'#ffe1b0',labelTextColor:'#253d38'}});
(async()=>{let i=0;for(const el of document.querySelectorAll('.figure')){
  try{const out=await paperreaderMermaid.render('chart'+(++i),el.textContent);
      el.innerHTML=out.svg;}catch{el.setAttribute('aria-label','图形源文');}
}})();
"""

_LOCATE = """
function revealSource(){
  const source = document.getElementById(location.hash.slice(1));
  if (source instanceof HTMLDetailsElement) {
    source.open = true;
    source.scrollIntoView({block:'start'});
  }
}
window.addEventListener('hashchange', revealSource);
revealSource();
"""


def _outline(answer, parts, tools):
    titles = [escape(clean_heading(t)) for t, _ in parts if t]
    if not use_quarto(answer, len(titles)):
        return None
    cli = executable("quarto")
    if cli:
        try:
            toc, headers = quarto_structure(cli, len(titles))
            def fill(html):
                return re.sub(r"PRHeading(\d+)", lambda m: titles[int(m[1])-1], html)
            result = fill(toc), [fill(h) for h in headers]
            tools.append("Quarto")
            return result
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            pass
    tools.append("Quarto 不可用，已用内置目录")
    return None


def visual_report(run, tools=None):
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
        references.append(f'<details id="e{n}"><summary>E{n}　{escape(source)}{location}</summary>'
                          f'<p>{escape(row.get("text", ""))}</p></details>')
    sections, links = [], []
    diagrams = False
    enabled = report_tools(run.get("policy", {}))
    parts = markdown_sections(visual_markdown(answer, mermaid="local.mer" in enabled))
    outline = _outline(answer, parts, tools) if "local.quarto" in enabled else None
    for title, body in parts:
        heading = ""
        if title:
            num = len(links) + 1
            name = escape(section_title(num, title))
            links.append(f'<a href="#sec{num}">{name}</a>')
            heading = outline[1][num-1] if outline else f'<h2 id="sec{num}">{name}</h2>'
        parser = _Body(labels)
        start = 0
        for match in MERMAID_BLOCK.finditer(body):
            code = match[1].strip()
            if not code or len(code) > 16000 or "%%{" in code or len(MERMAID_NODE.findall(code)) > 50:
                continue
            parser.feed(markdown_html(body[start:match.start()], {}, {}, renderer=None))
            parser.parts.append(f'<div class="figure">{escape(code)}</div>')
            diagrams = True
            start = match.end()
        parser.feed(markdown_html(body[start:], {}, {}, renderer=None))
        parser.close()
        kind = "chapter" if title else "lead"
        charts = ("".join(chart_html(chart) for chart in comparisons(body))
                  if "local.visual_explainer" in enabled else "")
        sections.append(f'<section class="{kind}">{heading}{charts}{"".join(parser.parts)}</section>')
    links = [outline[0]] if outline else ["<b>目录</b>", *links]
    if references:
        links.append(f'<a href="#sources">引用依据 · {len(references)} 段</a>')
        source_chart = sources_chart(answer, evidence, used) if "local.visual_explainer" in enabled else None
        figure = chart_html(source_chart) if source_chart else ""
        sections.append('<section id="sources"><h2>引用依据</h2>' + figure + "".join(references) + '</section>')
    if any('class="ve-bars"' in section for section in sections):
        tools.append("Visual Explainer")
    question = escape(run["question"])
    nonce = token_hex(16)
    script = f'<script nonce="{nonce}">{_LOCATE}</script>'
    if diagrams:
        tools.append("Mermaid")
        assets = Path(__file__).resolve().parents[1] / "assets"
        bundle = (assets / "mermaid.bundle.js").read_text(encoding="utf-8")
        license_text = (assets / "mermaid-LICENSE.txt").read_text(encoding="utf-8")
        script += f'<script nonce="{nonce}">/*{license_text}*/\n{bundle}\n{_DRAW}</script>'
    policy = f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'"
    return (f'<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>{question}</title>'
            f'<meta http-equiv="Content-Security-Policy" content="{policy}">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<style>{_STYLE}</style><main><header><small>PaperReader　/　研究报告　·　{escape(run["status"])}</small>'
            f'<h1>{question}</h1></header><div class="grid"><nav>{"".join(links)}</nav>'
            f'<article>{"".join(sections)}</article></div></main>{script}</html>')
