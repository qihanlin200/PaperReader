"""Post-review page composition. A plan references immutable text, never arbitrary markup."""
import json
import re

from lumileaf.services.analysis import AnalysisStopped
from .agent_skills import BUNDLED
from .context_capacity import byte_size, input_capacity
from .decisions import remaining_calls
from .policy import report_tools
from .report_diagrams import checked_diagram
from .report_tools import (EXCERPT_FIGURES, METRIC_FIGURES, executable, figure_text, inline_text,
                           metric_options, sources_chart, selected_chart)
from .revisions import split_blocks
from .skills import markdown_sections
from .storage import content_id


REGISTERS = ("none", "paper", "instrument", "editorial", "blueprint")
STYLES = ("prose", "lead", "note", "tip", "warning", "columns", "cards", "steps", "tabs", "matrix")
TOOLS = {"local.quarto": "Quarto", "local.visual_explainer": "Visual Explainer", "local.mer": "Mermaid"}
FIGURE_NAMES = {"flowchart": "流程图", "sequence": "时序图", "overview": "导览图", "compare": "对比图",
                "timeline": "时间线", "decision": "条件对照", "flow": "线性流程", "replay": "分步演示",
                "bars": "条形图", "dots": "点图", "trend": "趋势图", "stack": "组成图", "waffle": "百格图"}


def design_prompt():
    return (BUNDLED / "answer-layout/references/report.md").read_text(encoding="utf-8").strip()


def sections(answer):
    """Use identical, fence-aware source boundaries during planning and display."""
    result, index = [], 1
    for title, body in markdown_sections(answer):
        blocks = []
        for text in split_blocks(body):
            blocks.append(dict(id=index, text=text))
            index += 1
        result.append(dict(title=title, blocks=blocks))
    return result


def _choice(data, key, options, default):
    value = data.get(key, default)
    if not isinstance(value, str) or value not in options:
        raise ValueError(key)
    return value


def checked_plan(plan, parts, enabled, warn=None):
    """Apply the same validation on receipt and on reopen under current permissions."""
    if not isinstance(plan, dict) or not ({"engine", "register", "groups", "figures", "diagrams"} & plan.keys()):
        raise ValueError("design")
    ve = "local.visual_explainer" in enabled
    engine = _choice(plan, "engine", ("quarto", "native"), "native")
    register = _choice(plan, "register", REGISTERS, "none")
    result = dict(engine=engine if "local.quarto" in enabled else "native",
                  register=register if ve else "none",
                  width=_choice(plan, "width", ("reading", "compact", "wide"), "reading"),
                  toc=_choice(plan, "toc", ("side", "top", "none"), "none"),
                  numbered=plan.get("numbered") is True,
                  mermaid="local.mer" in enabled and plan.get("mermaid") is True,
                  sources=_choice(plan, "sources", ("none", "bars", "stack"), "none") if ve else "none",
                  groups=[], figures=[], diagrams=[])
    owners = {b["id"]: i for i, part in enumerate(parts) for b in part["blocks"]}
    blocks = {b["id"]: b["text"] for part in parts for b in part["blocks"]}
    if result["mermaid"]:
        result["mermaid"] = any(re.search(r"(?m)^```mermaid[ \t]*$", text) for text in blocks.values())
    groups, figures = plan.get("groups", []), plan.get("figures", [])
    if not isinstance(groups, list) or not isinstance(figures, list) or len(groups) > len(blocks) or len(figures) > 48:
        raise ValueError("groups")
    seen = set()
    for group in groups:
        if not isinstance(group, dict):
            raise ValueError("group")
        a, b = group.get("start"), group.get("end", group.get("start"))
        if (type(a) is not int or type(b) is not int or a not in owners or b not in owners or
                b < a or owners[a] != owners[b] or seen.intersection(range(a, b+1))):
            raise ValueError("blocks")
        seen.update(range(a, b+1))
        style = _choice(group, "style", STYLES, "prose")
        ratio = group.get("ratio", 50)
        entry = dict(start=a, end=b, style=style, ratio=ratio if type(ratio) is int and 25 <= ratio <= 75 else 50)
        labels = group.get("labels")
        if (style == "tabs" and isinstance(labels, list) and len(labels) == b-a+1 and
                all(_excerpt(label, blocks[i], 16) for i, label in enumerate(labels, a))):
            entry["labels"] = labels
        result["groups"].append(entry)
    diagrams = plan.get("diagrams", []) if "local.mer" in enabled else []
    if not isinstance(diagrams, list) or len(diagrams) > 12:
        if warn:
            warn("忽略无效的 Mermaid 图列表，保留正文")
        diagrams = []
    sources = {i: figure_text(text) for i, text in blocks.items()} if (ve and figures) or diagrams else {}
    for spec in diagrams:
        try:
            diagram = checked_diagram(spec, sources)
            if not any(d["kind"] == diagram["kind"] and d["edges"] == diagram["edges"]
                       for d in result["diagrams"]):
                result["diagrams"].append(diagram)
        except ValueError as exc:
            if warn:
                warn(f"跳过一幅 Mermaid 图（{exc}），保留原文")
    for spec in figures if ve else ():
        try:
            fig = _checked_figure(spec, blocks, sources)
            if fig not in result["figures"]:
                result["figures"].append(fig)
        except ValueError as exc:
            if warn:
                warn(f"跳过一幅无法核对的图（{exc}），保留原文")
    return result


def _excerpt(value, text, length):
    return (isinstance(value, str) and 0 < len(value) <= length and value.isprintable()
            and value.strip() and "\uFFFC" not in value and value in text)


def _checked_items(spec, sources):
    """Bind each label and its supporting detail to the same reviewed paragraph."""
    entries = spec.get("items")
    if not isinstance(entries, list) or not 2 <= len(entries) <= 8:
        raise ValueError("items")
    items = []
    last = (0, 0)
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("item")
        block = entry.get("block", spec["block"])
        if type(block) is not int or block not in sources:
            raise ValueError("item.block")
        source = sources[block]
        label, detail = inline_text(entry.get("label")), inline_text(entry.get("detail"))
        if not _excerpt(label, source, 40) or not _excerpt(detail, source, 96):
            raise ValueError("item.excerpt")
        # A Markdown table or list may put several entities in one block.
        # Don't allow a label to be paired with another row's finding.
        start = last[1] if block == last[0] else 0
        for row in re.finditer(r"[^\r\n]+", source):
            line = row[0]
            pos = source.find(label, max(start, row.start()), row.end())
            if pos >= 0 and detail in line:
                break
        else:
            raise ValueError("item.row")
        item = dict(block=block, label=label, detail=detail)
        if spec["kind"] == "timeline":
            if block < last[0]:
                raise ValueError("item.order")
            last = (block, pos + len(label))
            # Keep an explicit leading date even if the model only quoted the event.
            date = re.match(r"^\s*(\d{4}(?:\s*年(?:\s*\d{1,2}\s*月(?:\s*\d{1,2}\s*日)?)?"
                            r"|-\d{2}(?:-\d{2})?))(?=[，,：:\s])", line)
            if date and date[1] not in label + detail and len(re.findall(r"\d{4}", line)) == 1:
                item["date"] = date[1]
        if item in items:
            raise ValueError("item.duplicate")
        items.append(item)
    return items


def _checked_figure(spec, blocks, sources):
    if not isinstance(spec, dict) or type(spec.get("block")) is not int or spec["block"] not in blocks:
        raise ValueError("figure")
    kind = _choice(spec, "kind", METRIC_FIGURES + EXCERPT_FIGURES + ("flow", "replay"), "")
    fig = dict(kind=kind, block=spec["block"], position=_choice(spec, "position", ("before", "after", "left", "right"), "before"))
    caption = inline_text(spec.get("caption"))
    if _excerpt(caption, sources[spec["block"]], 40):
        fig["caption"] = caption
    if spec.get("basis") in ("example", "proposal", "reported"):
        fig["basis"] = spec["basis"]
    if kind in EXCERPT_FIGURES:
        fig["items"] = _checked_items(spec, sources)
    elif kind in ("flow", "replay"):
        nodes = spec.get("nodes")
        if not isinstance(nodes, list) or not 2 <= len(nodes) <= 8:
            raise ValueError("nodes")
        nodes = [inline_text(node) for node in nodes]
        text = sources[spec["block"]]
        for term in nodes:
            if (not isinstance(term, str) or not re.fullmatch(r"[\w +./-]{1,28}", term) or
                    not term.strip() or term not in text or sum(1 + (ord(c) > 255) for c in term) > 28):
                raise ValueError("node")
            text = text.partition(term)[2]
        fig["nodes"] = nodes
    else:
        if "quotes" in spec:
            quotes = spec["quotes"]
            if not isinstance(quotes, list) or not 1 <= len(quotes) <= 16 or not all(
                    isinstance(q, str) and 1 <= len(q) <= 44 for q in quotes):
                raise ValueError("quotes")
            fig["quotes"] = quotes
        for field, default in (("column", 2), ("row", 1)):
            value = spec.get(field, default)
            if type(value) is not int or not 1 <= value <= 100:
                raise ValueError(field)
            fig[field] = value
    if not selected_chart(blocks[fig["block"]], fig):
        raise ValueError("data")
    return fig


def plain_plan():
    return checked_plan({"engine": "native", "toc": "side", "numbered": True}, [], ())


def plan_tools(plan):
    names = []
    if plan["engine"] == "quarto":
        names.append("Quarto")
    if plan["register"] != "none" or plan["figures"] or plan["sources"] != "none":
        names.append("Visual Explainer")
    if plan["mermaid"] or plan.get("diagrams"):
        names.append("Mermaid")
    return names


def _trace_choices(request, design, enabled, available, emit):
    """Describe the accepted plan separately from the model's short design rationale."""
    reasons = request.get("reasons")
    tools = plan_tools(design)
    choices = {}
    for key, field in (("local.quarto", "engine"), ("local.mer", "mermaid"),
                       ("local.visual_explainer", "visual_explainer")):
        name = TOOLS[key]
        selected = name in tools
        status = "选用" if selected else "未选用"
        if key == "local.quarto" and not selected:
            status = "采用内置排版"
        reason = reasons.get(field) if isinstance(reasons, dict) else None
        if key not in enabled:
            reason = "本次未授权"
        elif name not in available:
            reason = "本机未找到可执行程序"
        elif ((field == "mermaid" and request.get("diagrams") and not design["diagrams"])
              or (field == "visual_explainer" and request.get("figures") and not design["figures"])):
            reason = "新增插图未通过原文核对"
        elif (not isinstance(reason, str) or not reason.strip() or not reason.isprintable()
              or any(c in reason for c in "<>{}")):
            reason = "模型未提供选择说明"
        choices[field] = reason.strip()[:120]
        placements = []
        if key != "local.quarto":
            for item in design["diagrams" if field == "mermaid" else "figures"]:
                placements.append(f"第 {item['block']} 段 {FIGURE_NAMES.get(item['kind'], item['kind'])}")
        suffix = " · " + "、".join(placements) if placements else ""
        emit("trace", f"排版选择依据 · {name} · {status} · {choices[field]}{suffix}")
    return choices


def design_report(answer, run, evidence, limit, emit, call, config, *, cited=None):
    enabled = report_tools(run["policy"])
    parts = sections(answer)
    payload = dict(version=1, answer_id=content_id(answer), plan=plain_plan())
    if not call or limit.finish.is_set() or remaining_calls(limit) < 1 or not limit.time_for(1):
        emit("trace", "排版回退 · 未调度设计请求，保留原文")
        return payload
    available = sorted(TOOLS[k] for k in enabled if k != "local.quarto" or executable("quarto"))
    data = dict(question=run["question"], tools=available, sections=parts)
    if "local.visual_explainer" in enabled:
        data["sources"] = sources_chart(answer, evidence, cited, minimum=1)
        data["metrics"] = list(metric_options(parts))
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    try:
        prompt = design_prompt()
    except OSError:
        emit("trace", "排版回退 · 无法读取报告设计技能，保留原文")
        return payload
    capacity = input_capacity(config)
    if capacity is not None and byte_size(prompt) + byte_size(text) > capacity:
        emit("trace", "排版回退 · 全文超过模型输入容量，保留原文")
        return payload
    emit("trace", "生成回答 · Answer Layout 整篇设计")
    try:
        raw = call(prompt, text).strip()
        raw = re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$", "", raw, flags=re.I)
        request = json.loads(raw)
        design = checked_plan(request, parts, [k for k in enabled if TOOLS[k] in available],
                              warn=lambda message: emit("trace", message))
    except AnalysisStopped:
        raise
    except Exception as exc:
        emit("trace", f"排版回退 · {type(exc).__name__}，保留终审原文")
        return payload
    payload["plan"] = design
    payload["reasons"] = _trace_choices(request, design, enabled, available, emit)
    tools = "、".join(plan_tools(design)) or "原文排版"
    illustrations = design["figures"] + design["diagrams"]
    kinds = "、".join(dict.fromkeys(fig["kind"] for fig in illustrations))
    emit("trace", f"Agent 排版方案 · {tools} · {len(design['groups'])} 组 · {len(illustrations)} 幅插图"
         + (f"（{kinds}）" if kinds else ""))
    return payload
