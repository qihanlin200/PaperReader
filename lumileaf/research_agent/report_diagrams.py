"""Compile bounded, source-linked relations into Mermaid without accepting diagram code."""
import re

from .report_tools import inline_text


def _label(value):
    text = inline_text(value)
    if not isinstance(text, str) or not re.fullmatch(r"[\w +./-]{1,28}", text) or not text.strip():
        raise ValueError("label")
    return text.strip()


def _locate(source, edge, offset):
    """Both endpoints and any message must occur together, in the cited sentence."""
    for line in re.finditer(r"[^\r\n。！？；;]+", source):
        if line.end() <= offset:
            continue
        start = source.find(edge["from"], max(offset, line.start()), line.end())
        if start < 0 or edge["label"] not in line[0]:
            continue
        end = source.find(edge["to"], start + len(edge["from"]), line.end())
        if end >= 0:
            return start
    raise ValueError("未找到同句、同方向的原文摘录")


def checked_diagram(spec, sources):
    if not isinstance(spec, dict) or spec.get("kind") not in ("flowchart", "sequence"):
        raise ValueError("图形类型")
    kind, block = spec["kind"], spec.get("block")
    position = spec.get("position", "after")
    if type(block) is not int or block not in sources or position not in ("before", "after"):
        raise ValueError("插图位置")
    entries = spec.get("edges")
    if not isinstance(entries, list) or not 2 <= len(entries) <= 10:
        raise ValueError("连线数量")
    edges, names = [], set()
    last, offset = 0, 0
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("连线")
        ref = entry.get("block", block)
        if type(ref) is not int or ref not in sources:
            raise ValueError("连线来源")
        edge = {key: _label(entry.get(key)) for key in ("from", "to")}
        edge["block"] = ref
        edge["label"] = _label(entry.get("label")) if entry.get("label") or kind == "sequence" else ""
        if edge["from"] == edge["to"] or (kind == "flowchart" and edge in edges):
            raise ValueError("重复连线")
        if kind == "sequence" and ref < last:
            raise ValueError("消息与正文顺序不符")
        pos = _locate(sources[ref], edge, offset if kind == "sequence" and ref == last else 0)
        last, offset = ref, pos + 1
        names.update((edge["from"], edge["to"]))
        edges.append(edge)
    if len(names) > (4 if kind == "sequence" else 8):
        raise ValueError("节点数量")
    result = dict(kind=kind, block=block, position=position, edges=edges)
    if spec.get("basis") in ("example", "proposal", "reported"):
        result["basis"] = spec["basis"]
    return result


def mermaid_source(diagram):
    """Identifiers and syntax are local. Only previously checked labels enter the output."""
    ids = {}
    for edge in diagram["edges"]:
        for key in ("from", "to"):
            ids.setdefault(edge[key], f"N{len(ids)}")
    sequence = diagram["kind"] == "sequence"
    lines = ["sequenceDiagram" if sequence else "flowchart TD"]
    for name, key in ids.items():
        lines.append(f"participant {key} as {name}" if sequence else f'{key}["{name}"]')
    for edge in diagram["edges"]:
        a, b, label = ids[edge["from"]], ids[edge["to"]], edge["label"]
        if sequence:
            lines.append(f"{a}->>{b}: {label}")
        else:
            arrow = f'-->|"{label}"|' if label else "-->"
            lines.append(f"{a} {arrow} {b}")
    return "\n".join(lines)
