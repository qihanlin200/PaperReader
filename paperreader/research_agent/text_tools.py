"""Offline transformations of authorized text. No file access or external requests."""
import base64
import csv
from io import BytesIO, StringIO
import json
import math
import re
from threading import Lock
import unicodedata


_plot_lock = Lock()


def chart(text, delimiter=",", question=""):
    if len(text) > 500_000:
        raise ValueError("数据文件超过 50 万字符")
    reader = csv.reader(StringIO(text), delimiter=delimiter, strict=True)
    header = next(reader, [])
    rows = [row for row in reader if row]
    if (not 2 <= len(header) <= 64 or len(set(header)) != len(header)
            or not 1 <= len(rows) <= 200 or any(len(row) != len(header) for row in rows)):
        raise ValueError("需要表头、标签列和 1 至 200 行等宽数据")
    columns = {}
    for name, values in zip(header[1:], list(zip(*rows))[1:]):
        try:
            numbers = list(map(float, values))
        except ValueError:
            continue
        if name.strip() and all(map(math.isfinite, numbers)):
            columns[name] = numbers
    if not columns:
        raise ValueError("没有完整的数值列")
    axis = next((n for n in columns if n.casefold() in question.casefold()), next(iter(columns)))
    values = columns[axis]
    labels = [row[0][:20] for row in rows]
    with _plot_lock:
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.font_manager import fontManager
        fonts = {font.name for font in fontManager.ttflist}
        family = next((f for f in ("PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC",
                                   "Arial Unicode MS", "SimHei") if f in fonts), "DejaVu Sans")
        fig = Figure(figsize=(7, 3.4), dpi=120, layout="constrained")
        canvas = FigureCanvasAgg(fig)
        ax = fig.subplots()
        ax.bar(range(len(rows)), values, color="#147d92")
        ticks = range(0, len(rows), math.ceil(len(rows) / 10))
        ax.set_xticks(list(ticks), [labels[i] for i in ticks], rotation=25, ha="right",
                      fontfamily=family, parse_math=False)
        ax.set_ylabel(axis[:50], fontfamily=family, parse_math=False)
        ax.set_xlabel(header[0][:50], fontfamily=family, parse_math=False)
        output = BytesIO()
        canvas.print_png(output)
        fig.clear()
    return dict(chart_png=base64.b64encode(output.getvalue()).decode("ascii"),
                calculated=f"{header[0][:50]} / {axis[:50]}，{len(rows)} 个数据点，范围 {min(values):g} 至 {max(values):g}")


def check_design(text):
    fields = {"假设": "假设|hypothesis", "实验组": "实验组|处理组|treatment",
              "对照组": "对照组?|基线|control|baseline", "评价指标": "评价指标|指标|metric",
              "预测": "预测|预期结果|prediction"}
    found = {}
    for field, aliases in fields.items():
        match = re.search(r"^[ \t#*-]*(?:" + aliases + r")[ \t]*[:：][ \t]*([^\n]+)", text, re.I | re.M)
        if match and match[1].strip().casefold() not in ("", "无", "待定", "未设置", "n/a", "none"):
            found[field] = match[1].strip()
    missing = [name for name in fields if name not in found]
    result = "已识别 " + ("、".join(found) or "无") + "。未识别 " + ("、".join(missing) or "无")
    if "实验组" in found and found["实验组"].casefold() == found.get("对照组", "").casefold():
        result += "。实验组与对照组相同，请核对"
    return result + "。仅检查带标签的字段，不验证假设。"


def article_text(html):
    from trafilatura import extract
    if not html.strip() or len(html) > 6_000_000:
        raise ValueError("网页为空或过大")
    body = extract(html, include_comments=False, include_links=False, deduplicate=False,
                   favor_precision=True, url=None)
    if not body or not body.strip():
        raise ValueError("未提取到正文")
    lines = []
    for line in body.strip().splitlines():
        if not lines or line != lines[-1]:
            lines.append(line)
    return "\n".join(lines)


def similar_titles(titles):
    from rapidfuzz import fuzz
    if not 2 <= len(titles) <= 300 or any(len(t) > 512 for t in titles):
        raise ValueError("需要 2 至 300 个题名，每个不超过 512 字符")
    keys = [re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", t).casefold()) for t in titles]
    pairs = []
    for i, key in enumerate(keys):
        if not key:
            continue
        for j in range(i):
            score = fuzz.ratio(keys[j], key, score_cutoff=90)
            if score:
                pairs.append((score, j, i))
    pairs.sort(key=lambda pair: -pair[0])
    return [dict(first=titles[j], second=titles[i], similarity=round(score, 1))
            for score, j, i in pairs[:20]]


def bibliography(text):
    import bibtexparser
    if len(text) > 200_000 or text.count("@") > 500:
        raise ValueError("题录过大，请分批解析")
    parser = bibtexparser.bparser.BibTexParser(ignore_nonstandard_types=False)
    records = parser.parse(text).entries
    if not records:
        raise ValueError("未找到有效的 BibTeX 条目")
    return [{k: " ".join(str(row[k]).split()) for k in
             ("ID", "ENTRYTYPE", "title", "author", "year", "journal", "booktitle", "doi", "url") if k in row}
            for row in records]


def flow_source(text):
    block = re.search(r"~~~mermaid\s*\n(.*?)~~~|\x60{3}mermaid\s*\n(.*?)\x60{3}", text, re.I | re.S)
    code = ((block[1] or block[2] or "") if block else text).strip()
    if (len(code) > 12_000 or not re.match(r"^(?:flowchart|graph)\s+(?:LR|RL|TD|TB|BT)\b", code)
            or re.search(r"%%\s*\{|<\w|://|\b(?:click|href|callback|javascript|image)\b", code, re.I)):
        raise ValueError("仅支持不含外链、脚本或配置指令的 Mermaid 流程图")
    return code


def transform(key, source, question):
    text = source["text"]
    if key == "local.chart":
        return chart(text, "\t" if source["title"].lower().endswith(".tsv") else ",", question)
    if key == "local.check":
        return dict(calculated=check_design(text))
    if key == "local.html":
        return dict(body=article_text(text))
    if key == "local.match":
        titles = [line.strip() for line in text.splitlines() if line.strip()]
        pairs = similar_titles(titles)
        return dict(calculated=f"题名相似度 ≥ 90%，展示 {len(pairs)} 对候选（最多 20 对）\n"
                    + json.dumps(pairs, ensure_ascii=False)[:1500])
    if key == "local.bib":
        rows = bibliography(text)
        return dict(calculated=f"解析出 {len(rows)} 条题录\n" + json.dumps(rows, ensure_ascii=False)[:1500])
    if key == "local.mer":
        return dict(diagram=flow_source(text), calculated="已提取 Mermaid 流程定义，图像由客户端渲染。")
    raise ValueError("未知工具")


def wants_titles(question):
    return re.search(r"(?:题名|标题).{0,8}(?:匹配|相似|重复)|匹配.{0,5}(?:题名|标题)|去重|查重|重复题名|重复文献|相似题名|duplicate|match titles", question, re.I)


def applicable(source, question):
    name = source["title"].lower()
    text = source["text"].lstrip()
    if name.endswith((".html", ".htm")) or re.match(r"(?i)<(?:!doctype html|html|article)\b", text):
        yield "local.html"
        return
    if name.endswith(".bib") or re.match(r"@\w+\s*[{(]", text):
        yield "local.bib"
        return
    if name.endswith((".mmd", ".mermaid")) or (re.search("流程图|mermaid|flowchart", question, re.I)
            and re.search(r"(?i)(?:\x60{3}|~~~)mermaid|^(?:flowchart|graph)\s", text)):
        yield "local.mer"
    if name.endswith((".csv", ".tsv")) and re.search(r"绘图|图表|画图|画出|绘制|柱状图|可视化|chart|plot", question, re.I):
        yield "local.chart"
    if (re.search(r"实验设计|实验方案|实验检查|检查实验|核对实验|experiment(?:al)? design", question, re.I)
            and not name.endswith((".csv", ".tsv", ".mmd", ".mermaid"))):
        yield "local.check"
    if wants_titles(question) and not name.endswith((".csv", ".tsv")):
        yield "local.match"
