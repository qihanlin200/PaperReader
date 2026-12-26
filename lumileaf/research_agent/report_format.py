"""Read-only presentation of approved reports, including older Markdown answers."""
import re

from .citation_format import pdf_page

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_STEP = re.compile(r"[\w\s、，/（）()·-]{1,34}")
_SECTION = re.compile(r"^(?:第[一二三四五六七八九十百\d]+[章节]|[一二三四五六七八九十]+[、.]|"
                      r"[（(][一二三四五六七八九十\d]+[）)]|\d{1,2}[、.)](?!\d))\s*")


def section_title(number, title):
    return f"{number:02d}  {clean_heading(title)}"


def clean_heading(title):
    return _SECTION.sub("", title.strip())


def visual_markdown(text, *, mermaid=True):
    """Draw only explicit standalone chains. Never infer actors, branches or evidence."""
    if not mermaid:
        return re.sub(r"(?im)^([ \t]*```)mermaid(?=\s|$)", r"\1text", text)
    result, fence = [], ""
    for line in text.splitlines():
        marker = _FENCE.match(line)
        if marker:
            token, suffix = marker.groups()
            if not fence:
                fence = token
            elif token.startswith(fence) and not suffix.strip():
                fence = ""
        elif not fence and "→" in line and not line.startswith(("    ", "\t", "- ")):
            body = line.strip().removesuffix("。")
            if body.startswith("**") and body.endswith("**"):
                body = body[2:-2].removesuffix("。")
            steps = [part.strip() for part in body.split("→")]
            if (4 <= len(steps) <= 10 and all(_STEP.fullmatch(part) for part in steps)
                    and any(re.search(r"[\u4e00-\u9fff]{2}", part) for part in steps)):
                nodes = [f'S{i}["{part}"]' for i, part in enumerate(steps)]
                line = "```mermaid\nflowchart TD\n    " + " --> ".join(nodes) + "\n```"
        result.append(line)
    return "\n".join(result)


def source_labels(evidence):
    """Use verified PDF locators. Keep IDs for disambiguation and non-paper records."""
    labels = {}
    for n, item in enumerate(evidence, 1):
        if item.get("kind") not in ("paper", "academic"):
            continue
        title = " ".join((item.get("title") or "").split())
        # Printed inside either rich text or a Markdown link in a table cell.
        name = re.split(r"[:：]", title, maxsplit=1)[0]
        name = re.sub(r"[^\w .+^·–-]", " ", name).strip()
        if not name:
            continue
        if len(name) > 29:
            name = name[:26].rstrip() + "…"
        page = pdf_page(evidence, n)
        location = f" p.{page}" if page else ""
        labels[n] = f"〔{name}{location} · E{n}〕"
    return labels
