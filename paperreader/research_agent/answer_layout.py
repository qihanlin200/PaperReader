"""Semantic layout skill for completed direct answers."""
import json
import re

from .skills import POSTPROCESS_SKILLS, answer_cards


def answer_blocks(answer):
    # Keep Markdown structures intact by using the existing section splitter.
    sections = answer_cards(answer)
    if not sections:
        return []
    blocks = []
    for offset in range(1, len(sections), 4):
        title, body = (node["text"] for node in sections[offset + 2:offset + 4])
        if title:
            blocks.append(f"### {title}" + (f"\n\n{body}" if body else ""))
        else:
            blocks.extend(re.split(r"\n\n(?=[^\s#|`~>*+-])", body) if not re.search(
                r"(?m)^\s*(?:[`~]{3}|[|>*+-]|\d+[.)] )", body) else [body])
    return blocks


def split_closing_summary(markdown):
    """Recognize an unindented closing paragraph after a blank line."""
    body, separator, closing = markdown.strip().rpartition("\n\n")
    if separator and re.match(
        r"^(?:嗯[.…。，、！!\s]+)?(?:说到底|总的来说|总而言之|综上所述|综上|归根结底|一句话总结)[，、：:。\s]",
        closing,
    ) and not re.search(r"(?m)^ {0,3}(?:`{3,}|~{3,})", closing):
        return body, closing
    return markdown, ""


LAYOUT_COMPONENTS = frozenset({
    "Text", "Card", "Row", "List", "Tabs", "Evidence", "Table",
    "Timeline", "Callout", "Divider", "Diagram",
})


def validate_layout(layout, count, blocks=None):
    if not isinstance(layout, dict):
        return False
    groups = layout.get("groups")
    if not isinstance(groups, list) or not 1 <= len(groups) <= 12:
        return False
    seen = []
    for position, group in enumerate(groups):
        if not isinstance(group, dict) or group.get("component") not in LAYOUT_COMPONENTS:
            return False
        component = group["component"]
        items = group.get("items")
        if not isinstance(items, list):
            return False
        if component == "Divider":
            previous = groups[position - 1] if position else None
            if items or position in (0, len(groups) - 1) or (
                isinstance(previous, dict) and previous.get("component") == "Divider"
            ):
                return False
            continue
        if not 1 <= len(items) <= 8:
            return False
        if component == "Row" and len(items) > 2:
            return False
        if component == "Timeline" and len(items) < 2:
            return False
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("title"), str) or len(item["title"]) > 40:
                return False
            ids = item.get("blocks")
            if not isinstance(ids, list) or not ids or any(type(index) is not int for index in ids):
                return False
            if any(index < 0 or index >= count for index in ids):
                return False
            if blocks is not None:
                source = "\n".join(blocks[index] for index in ids)
                if component == "Row" and re.search(
                    r"(?m)^\s*```mermaid\b|^\s*\|?.+\|.+\n\s*\|?\s*:?-{3,}:?", source):
                    return False
                if component == "Diagram" and not re.search(r"(?m)^\s*```mermaid\b", source):
                    return False
                if component == "Evidence" and not re.search(r"【E\d+】", source):
                    return False
                if component == "Table" and not re.search(r"(?m)^\s*\|?.+\|.+\n\s*\|?\s*:?-{3,}:?", source):
                    return False
            seen.extend(ids)
    return sorted(seen) == list(range(count))


def layout_blocks(answer, *, force=False):
    """Reproduce the exact source blocks used by a saved presentation."""
    blocks = answer_blocks(answer)
    if not blocks and force and answer.strip():
        blocks = [answer]
    # These ranges let the model divide a single plain paragraph by sentence.
    if len(blocks) == 1 and not re.search(r"(?m)^\s*[#|`~>*+-]", blocks[0]):
        blocks = re.split(r"(?<=[。！？])(?=\S)|(?<=[.!?]) +", blocks[0])
    if len(blocks) > 48:
        batch_size = (len(blocks) + 47) // 48
        blocks = ["\n\n".join(blocks[start:start + batch_size])
                  for start in range(0, len(blocks), batch_size)]
    return blocks


def generate_answer_layout(answer, call, trace=lambda message: None, *, force=False):
    blocks = layout_blocks(answer, force=force)
    if not blocks:
        trace("跳过排版 · 短回答")
        return None
    try:
        trace(f"模型生成排版 · {len(blocks)} 个原文块")
        raw = call(POSTPROCESS_SKILLS["answer_layout"].prompt,
                   json.dumps(dict(enumerate(blocks)), ensure_ascii=False)).strip()
        raw = re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$", "", raw, flags=re.I)
        layout = json.loads(raw)
        if validate_layout(layout, len(blocks), blocks):
            trace("排版完成 · 组件与原文覆盖校验通过")
            return {"layout": layout, "blocks": blocks}
        trace("排版回退 · 组件或原文覆盖校验失败")
    except Exception as exc:
        trace(f"排版回退 · {type(exc).__name__}")
    return local_layout(blocks)


def local_layout(blocks):
    """Use the original Markdown block order, with no model round trip."""
    groups = []
    for index, block in enumerate(blocks):
        component = ("Diagram" if re.search(r"(?m)^\s*```mermaid\b", block) else
                     "Table" if re.search(r"(?m)^\s*\|?.+\|.+\n\s*\|?\s*:?-{3,}:?", block) else "Text")
        if component == "Text" and block.startswith("### "):
            component = "Card"
        groups.append({"component": component, "items": [{"title": "", "blocks": [index]}]})
    layout = {"groups": groups}
    if validate_layout(layout, len(blocks), blocks):
        return {"layout": layout, "blocks": blocks}
    return None
