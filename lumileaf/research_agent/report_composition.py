"""Compile the same trusted page structure for Quarto and the offline fallback."""
from html import escape
import re

from lumileaf.research_agent.report_tools import render_qmd
from lumileaf.research_agent.report_format import section_title


def _raw(html):
    # Keep the sanitized fragment on one line, outside Markdown, directives,
    # raw-fence terminators, shortcodes, inline code and executable cells.
    literal = html.translate(str.maketrans({c: f"&#{ord(c)};" for c in "\r\n\x60{}"}))
    return "\x60\x60\x60{=html}\n" + literal + "\n\x60\x60\x60\n\n"


def _div(classes, body, depth=3):
    fence = ":" * depth
    return f"{fence} {{{classes}}}\n\n{body}{fence}\n\n"


def group_content(style, items, ratio, quarto):
    """Each item is a trusted HTML fragment that contains one unmodified source block."""
    # Number actual list items, not their introduction and containing blocks.
    # Illustration lists have their own classes and are not part of the prose.
    if style == "steps" and any(re.search(r'<ol(?: start="[0-9]+")?>', item) for item in items):
        style = "list-steps"
    cells = [_raw(item) for item in items] if quarto else items
    body = "".join(cells)
    if style == "prose":
        return body
    if style == "columns":
        if len(cells) == 2:
            widths = [ratio, 100 - ratio]
        else:
            widths = [50] * len(cells)
        if quarto:
            return _div(".columns", "".join(_div(f'.column width="{w}%"', item)
                                            for w, item in zip(widths, cells)), 4)
        return '<div class="columns">' + "".join(
            f'<div class="column" style="width:{w}%">{item}</div>' for w, item in zip(widths, cells)) + '</div>'
    if style in ("note", "warning", "tip") and quarto:
        title = {"note": "说明", "warning": "注意", "tip": "建议"}[style]
        return _div(f".pr-{style}", _div(f'.callout-{style} title="{title}" icon="false"', body), 4)
    if style in ("cards", "steps", "tabs"):
        if quarto:
            body = "".join(_div(".pr-item", item) for item in cells)
        else:
            body = "".join(f'<div class="pr-item">{item}</div>' for item in cells)
    if quarto:
        return _div(f".pr-{style}", body, 4)
    return f'<div class="pr-{style}">{body}</div>'


def native_sections(chapters, plan):
    links, output = [], []
    for title, groups in chapters:
        prefix = ""
        css = "intro"
        if title:
            n = len(links) + 1
            label = escape(section_title(n, title) if plan["numbered"] else title)
            prefix = f'<h2 id="sec{n}">{label}</h2>'
            links.append(f'<a href="#sec{n}">{label}</a>')
            css = "chapter"
        body = "".join(group_content(*g, quarto=False) for g in groups)
        output.append(f'<section class="{css}">{prefix}{body}</section>')
    return "".join(links), "".join(output)


def quarto_sections(cli, chapters, plan):
    """Quarto typesets the approved body, not a synthetic outline or user-supplied QMD."""
    toc = plan["toc"] != "none" and any(title for title, _ in chapters)
    source = [f"""---
format:
  html:
    theme: none
    toc: {str(toc).lower()}
    number-sections: {str(plan['numbered']).lower()}
    section-divs: true
    anchor-sections: false
    smooth-scroll: false
    embed-resources: false
    html-math-method: plain
execute:
  enabled: false
lang: zh
title: LumiLeaf
---

<!--LUMILEAF-BEGIN-->

"""]
    n = 0
    ids = []
    for title, groups in chapters:
        if title:
            n += 1
            literal = "".join(f"&#{ord(c)};" for c in title)
            source.append(f"## {literal} {{#sec{n} .chapter}}\n\n")
        for g in groups:
            ids.extend(re.findall(r'data-pr-block="(\d+)"', "".join(g[1])))
            source.append(group_content(*g, quarto=True))
    source.append("<!--LUMILEAF-END-->\n")
    html = render_qmd(cli, "".join(source))
    nav = re.search(r'<nav id="TOC"[^>]*>(.*?)</nav>', html, re.S)
    page = re.search(r"<!--LUMILEAF-BEGIN-->(.*?)<!--LUMILEAF-END-->((?:\s*</section>)*)", html, re.S)
    if not page or (toc and not nav):
        raise ValueError("Quarto 文档不完整")
    body = page[1] + page[2]
    if (re.findall(r'data-pr-block="(\d+)"', body) != ids or
            any(f'id="sec{i}"' not in body or (toc and f'href="#sec{i}"' not in nav[1]) for i in range(1, n+1))):
        raise ValueError("Quarto 未保留全部正文和章节")
    return (nav[1] if toc else ""), body
