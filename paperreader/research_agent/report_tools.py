"""Choose report tools from the material, without executing report content."""
from collections import Counter
from functools import lru_cache
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from .citation_format import CITATION
from .policy import REPORT_TOOLS
from .report_format import visual_markdown
from .skills import markdown_sections

ASSETS = Path(__file__).resolve().parents[1] / "assets/report-tools"
_FENCES = re.compile(r"(?ms)^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[ \t]*$")
_DIVIDER = re.compile(r"^\s*\|?\s*:?-+:?\s*\|\s*:?-+:?\s*\|?\s*$")
_NUMBER = re.compile(r"(\d{1,8}(?:\.\d{1,5})?)\s*(%|％|ms|s|秒|毫秒|MB|GB|次|条|个|篇|分|tokens?)?", re.I)


def executable(name):
    override = os.environ.get("PAPERREADER_" + name.upper())
    if override:
        return shutil.which(override)
    command = name + (".exe" if os.name == "nt" else "")
    roots = [Path(sys.executable).parent, Path(sys.prefix) / "bin",
             Path("/opt/homebrew/bin"), Path("/usr/local/bin"), Path("/Applications/quarto/bin")]
    if name == "quarto":
        roots.extend([Path("/opt/quarto/bin"), Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Quarto/bin"])
        if not getattr(sys, "frozen", False):
            roots.append(Path(sys.prefix) / "opt/quarto/bin")
    return shutil.which(command) or next((str(root / command) for root in roots
                                         if (root / command).is_file() and os.access(root / command, os.X_OK)), None)


def _table_chart(lines):
    cells = [line.strip().strip("|").split("|") for line in lines]
    if not 4 <= len(cells) <= 12 or any(len(row) != 2 for row in cells) or not _DIVIDER.fullmatch(lines[1]):
        return None
    title = cells[0][1].strip()
    rows, units = [], set()
    for name, value in cells[2:]:
        name = CITATION.sub("", name).strip()
        match = _NUMBER.fullmatch(CITATION.sub("", value).strip())
        if not match or not name or len(name) > 22 or not title or len(title) > 44:
            return None
        unit = (match[2] or "").replace("％", "%")
        if unit == "%" and float(match[1]) > 100:
            return None
        units.add(unit)
        rows.append((name, match[1]))
    if len(units) != 1 or len({name for name, _ in rows}) != len(rows):
        return None
    if not any(float(value) for _, value in rows):
        return None
    unit = units.pop()
    if not unit and not re.search(r"耗时|时延|准确率|通过率|分数|得分|数量|次数|[（(].+[）)]|%|score|latency|count", title, re.I):
        return None
    return dict(title=title, rows=rows, unit=unit)


def comparisons(body):
    """Do not mix metrics, infer missing values, or parse code examples as data."""
    rows = []
    for line in _FENCES.sub("", body).splitlines() + [""]:
        if line.lstrip().startswith("|"):
            rows.append(line)
        elif rows:
            chart = _table_chart(rows)
            if chart:
                yield chart
            rows = []


def sources_chart(answer, evidence, allowed=None):
    """Counts are distinct cited passages, never paper-quality or confidence scores."""
    counts = Counter()
    cited = set(map(int, CITATION.findall(answer)))
    if allowed is not None:
        cited.intersection_update(allowed)
    for n in sorted(cited):
        if not 0 < n <= len(evidence):
            continue
        row = evidence[n-1]
        if row.get("kind") == "paper" and row.get("title"):
            counts[row["title"]] += 1
    if len(counts) < 3:
        return None
    rows = []
    for title, count in counts.most_common(8):
        name = re.split("[:：]", " ".join(title.split()))[0]
        name = name[:20].rstrip() + "…" if len(name) > 21 else name
        if not name or name in {r[0] for r in rows}:
            return None
        rows.append((name, str(count)))
    caption = "各论文引用片段数" + ("（前 8 篇）" if len(counts) > 8 else "")
    return dict(title=caption, rows=rows, unit="段")


def use_quarto(answer, count):
    return 3 <= count <= 100 and (bool(CITATION.search(answer)) or len(answer) >= 1200)


def report_plan(answer, evidence, enabled=REPORT_TOOLS):
    text = visual_markdown(answer, mermaid="local.mer" in enabled)
    count = sum(bool(title) for title, _ in markdown_sections(text))
    plan = []
    if "```mermaid" in text:
        plan.append("Mermaid 时序图" if "sequenceDiagram" in text else "Mermaid 图解")
    if "local.visual_explainer" in enabled and any(comparisons(text)):
        plan.append("Visual Explainer 指标对比")
    if "local.visual_explainer" in enabled and sources_chart(answer, evidence):
        plan.append("Visual Explainer 论文引用分布")
    if "local.quarto" in enabled and use_quarto(answer, count):
        plan.append("Quarto 目录与章节" if executable("quarto") else "内置目录（未安装 Quarto）")
    return plan


@lru_cache(maxsize=16)
def quarto_structure(cli, count):
    """Ask Quarto to typeset only a trusted outline. No user YAML, paths or executable cells."""
    head = """---
format:
  html:
    theme: none
    toc: true
    number-sections: true
    embed-resources: true
    anchor-sections: false
    smooth-scroll: false
execute: {enabled: false}
lang: zh
title: PRTITLE
---

"""
    with tempfile.TemporaryDirectory(prefix="paperreader-quarto-") as work:
        root = Path(work)
        outline = "".join(f"## PRHeading{i} {{#sec{i}}}\n\nPRBody{i}\n\n" for i in range(1, count+1))
        (root / "paper.qmd").write_text(head + outline, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("QUARTO_", "DENO_"))}
        env.update(HOME=work, XDG_CACHE_HOME=work, XDG_DATA_HOME=work, DENO_NO_UPDATE_CHECK="1")
        subprocess.run([cli, "render", "paper.qmd", "--no-execute"], cwd=work, env=env,
                       timeout=35, check=True, capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        html = (root / "paper.html").read_text(encoding="utf-8")
    toc = re.search(r'<nav id="TOC"[^>]*>(.*?)</nav>', html, re.S)
    headings = re.findall(r'<h2 [^>]*>.*?PRHeading\d+</h2>', html)
    if not toc or len(headings) != count or any(f'href="#sec{i}"' not in toc[1] for i in range(1, count+1)):
        raise ValueError("Quarto 目录与正文不一致")
    return toc[1], headings
