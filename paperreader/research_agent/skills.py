"""Built-in research skills and answer-card eligibility."""

import re
from . import agent_skills
from dataclasses import dataclass


@dataclass(frozen=True)
class SkillSpec:
    description: str
    when: str
    source: str
    output: str
    prompt: str


def _system_skill(identifier):
    doc = agent_skills.read(agent_skills.BUNDLED / agent_skills.slug(identifier))
    return SkillSpec(doc.description, doc.metadata["paperreader-when"],
                     doc.metadata["paperreader-source"], doc.metadata["paperreader-output"], doc.body)


SKILLS = {key: _system_skill(key) for key in ("literature_compare", "library_qa")}
WORKFLOW_SKILLS = {"research_card": _system_skill("research_card")}
POSTPROCESS_SKILLS = {key: _system_skill(key) for key in ("answer_layout", "mindmap")}


def skill_catalog():
    return "；".join(f"{key}：{skill.description}。适用：{skill.when}"
                    for key, skill in SKILLS.items())


def should_layout(markdown):
    """Use cards for long answers or clearly sectioned, comparative answers."""
    text = markdown.strip()
    if not text:
        return False
    headings = len(re.findall(r"(?m)^ {0,3}#{1,6} +\S", text))
    list_items = len(re.findall(r"(?m)^ {0,3}(?:[-+*] |\d+[.)] )", text))
    table = bool(re.search(r"(?m)^\s*\|?\s*:?-{3,}:?\s*\|", text))
    paragraphs = len(re.split(r"\n\s*\n", text))
    return (len(text) >= 650 or table or
            (len(text) >= 300 and headings >= 2) or
            (len(text) >= 400 and list_items >= 3 and paragraphs >= 2))


def answer_cards(markdown):
    """Turn Markdown sections into a declarative column of cards."""
    comparison = bool(re.search(r"(?m)^ *\|?[ :|-]*---[ :|-]*\|[ :|-]*---[ :|-]*$", markdown))
    if not should_layout(markdown):
        return []

    sections = markdown_sections(markdown)
    if len(sections) == 1 and not comparison and not re.search(r"(?m)^ {0,3}(`{3,}|~{3,})", markdown):
        title, body = sections[0]
        if not re.search(r"(?m)^ *(?:[-+*] |\d+[.)] |>|\|)", body):
            sections = [(title if index == 0 else "", part)
                        for index, part in enumerate(re.split(r"\n[ \t]*\n+", body))]

    return _cards(sections)


def markdown_sections(markdown):
    sections = []
    title, lines, fence = "", [], ""
    for line in markdown.splitlines():
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if marker:
            token, suffix = marker.groups()
            if not fence:
                fence = token
            elif token.startswith(fence) and not suffix.strip():
                fence = ""
            lines.append(line)
            continue
        heading = re.match(r"^ {0,3}#{1,6} +(.+?) *#* *$", line) if not fence else None
        if heading:
            if title or any(part.strip() for part in lines):
                sections.append((title, "\n".join(lines).strip()))
            title, lines = heading[1], []
        else:
            lines.append(line)
    if title or any(part.strip() for part in lines):
        sections.append((title, "\n".join(lines).strip()))

    return sections


def _cards(sections):
    children = []
    components = [{"id": "root", "component": "Column", "children": children}]
    for index, (title, body) in enumerate(sections):
        key = f"section-{index}"
        children.append(key)
        components.extend([
            {"id": key, "component": "Card", "child": key + "-body"},
            {"id": key + "-body", "component": "Column",
             "children": [key + "-title", key + "-text"]},
            {"id": key + "-title", "component": "Text", "text": title},
            {"id": key + "-text", "component": "Text", "text": body},
        ])
    return components if children else []
