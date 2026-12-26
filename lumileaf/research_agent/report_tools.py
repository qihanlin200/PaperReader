"""Resolve selected charts and compile trusted report structures locally."""
from collections import Counter
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from .citation_format import CITATION

ASSETS = Path(__file__).resolve().parents[1] / "assets/report-tools"
EXCERPT_FIGURES = ("overview", "compare", "timeline", "decision")
METRIC_FIGURES = ("bars", "stack", "waffle", "trend", "dots")
_FENCES = re.compile(r"(?ms)^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[ \t]*$")
_NUMBER = re.compile(r"(\d{1,8}(?:\.\d{1,5})?)\s*(%|％|ms|s|秒|毫秒|MB|GB|次|条|个|篇|分|tokens?)?", re.I)


def executable(name):
    override = os.environ.get("LUMILEAF_" + name.upper()) or os.environ.get("PAPERREADER_" + name.upper())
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


def inline_text(text):
    """The rendered version of ordinary emphasis and inline code spans."""
    return re.sub(r"(`+|\*\*)([^\n]+?)\1", r"\2", text) if isinstance(text, str) else text


def figure_text(text):
    """Exclude fences and citation IDs, retaining real table/list row boundaries."""
    return inline_text(CITATION.sub("\uFFFC", _FENCES.sub("\n", text)))


def _table_chart(lines, *, column=2, selected=False):
    cells = [line.strip().strip("|").split("|") for line in lines]
    if not 3 <= len(cells) <= (102 if selected else 12) or column < 2 or column > len(cells[0]):
        return None
    if any(len(row) != len(cells[0]) for row in cells) or (not selected and len(cells[0]) != 2):
        return None
    if not all(re.fullmatch(r"\s*:?-+:?\s*", cell) for cell in cells[1]):
        return None
    title = CITATION.sub("", cells[0][column-1]).strip()
    rows, units = [], set()
    for row in cells[2:]:
        name, value = row[0], row[column-1]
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
    if not selected and (len(rows) < 2 or not any(float(value) for _, value in rows)):
        return None
    unit = units.pop()
    if "%" in title or "％" in title:
        if unit not in ("", "%") or any(float(value) > 100 for _, value in rows):
            return None
    if not selected and not unit and not re.search(r"耗时|时延|准确率|通过率|分数|得分|数量|次数|[（(].+[）)]|%|score|latency|count", title, re.I):
        return None
    return dict(title=title, rows=rows, unit=unit)


def _quoted_values(text, quotes):
    """Re-read contiguous label/value pairs, rejecting substrings of larger numbers."""
    source = figure_text(text)
    rows = ["|项目|原文数据|", "|---|---|"]
    for phrase in quotes:
        match = _NUMBER.search(phrase)
        if not match or re.search(r"[+\-−]\s*$", phrase[:match.start()]):
            return None
        # The model can select an excerpt, but cannot truncate a number or
        # omit a unit that directly follows it in the source.
        valid = False
        for hit in re.finditer(re.escape(phrase), source):
            start = hit.start() + match.start()
            original = _NUMBER.match(source, start)
            if (not original or original.groups() != match.groups()
                    or re.search(r"[\d.,+\-−–—]\s*$", source[:start])
                    or re.match(r"\d|[.,]\d|[%％]|[eE][+-]?\d", source[original.end():])):
                continue
            valid = True
            break
        if not valid:
            return None
        label = (phrase[:match.start()] + phrase[match.end():]).strip(" ，、:：为")
        if not re.fullmatch(r"[^\d|<>【】\n]{1,22}", label):
            return None
        rows.append(f"|{label}|{match[0]}|")
    return _table_chart(rows, selected=True)


def _table_lines(text):
    return [line for line in _FENCES.sub("", text).splitlines() if line.lstrip().startswith("|")]


def metric_options(parts):
    """Expose eligible columns to the designer. The model decides whether to plot them."""
    for part in parts:
        for block in part["blocks"]:
            lines = _table_lines(block["text"])
            if not lines or len(lines) > 102:
                continue
            width = len(lines[0].strip().strip("|").split("|"))
            for column in range(2, min(width, 100) + 1):
                chart = _table_chart(lines, column=column, selected=True)
                if chart:
                    yield dict(block=block["id"], column=column, metric=chart["title"],
                               unit=chart["unit"], rows=len(chart["rows"]))


def selected_chart(text, fig):
    """Resolve a requested figure against its approved block. No model-supplied values."""
    kind = fig["kind"]
    if kind in EXCERPT_FIGURES:
        return fig
    if kind in ("flow", "replay"):
        return dict(kind=kind, rows=[(name, "") for name in fig["nodes"]], unit="",
                    title=fig.get("caption", "流程" if kind == "flow" else "分步演示"))
    if "quotes" in fig and kind not in ("bars", "dots", "stack"):
        return None
    chart = (_quoted_values(text, fig["quotes"]) if "quotes" in fig else
             _table_chart(_table_lines(text), column=fig["column"], selected=True))
    if not chart:
        return None
    rows = chart["rows"]
    if kind == "waffle":
        index = fig["row"]-1
        if chart["unit"] != "%" or not 0 <= index < len(rows) or not rows[index][1].isdigit():
            return None
        chart["rows"] = [rows[index]]
    elif len(rows) < 2 or not any(float(v) for _, v in rows):
        return None
    elif kind == "stack" and (chart["unit"] == "%" or re.search("[%％]", chart["title"])):
        if abs(sum(float(v) for _, v in rows)-100) > 1e-6:
            return None
    elif kind == "trend" and not 3 <= len(rows) <= 24:
        return None
    elif kind == "dots" and len(rows) > 16:
        return None
    caption = fig.get("caption")
    if caption and chart["title"] != "原文数据" and chart["title"] not in caption:
        caption += " · " + chart["title"]
    return dict(chart, kind=kind, title=caption or chart["title"])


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


def sources_chart(answer, evidence, allowed=None, *, minimum=3):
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
    if len(counts) < minimum:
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


def render_qmd(cli, document):
    """Only accept QMD compiled by the local renderer, never a model-authored file."""
    with tempfile.TemporaryDirectory(prefix="lumileaf-quarto-") as work:
        root = Path(work)
        (root / "paper.qmd").write_text(document, encoding="utf-8")
        system = {"PATH", "LANG", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "COMSPEC", "PATHEXT",
                  "WINDIR", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA"}
        env = {k: v for k, v in os.environ.items() if k.upper() in system or k.startswith("LC_")}
        env.update(HOME=work, XDG_CACHE_HOME=work, XDG_DATA_HOME=work, DENO_NO_UPDATE_CHECK="1")
        subprocess.run([cli, "render", "paper.qmd", "--no-execute"], cwd=work, env=env,
                       timeout=35, check=True, capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return (root / "paper.html").read_text(encoding="utf-8")
