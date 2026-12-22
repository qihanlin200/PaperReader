"""Build a lightweight preview from the approved text only."""
from ..operations import space_title
from ..skills import markdown_sections


def overview_map_node(graph_state, *, state, emit):
    branches = []
    for title, body in markdown_sections(graph_state["summary"]):
        if not title:
            continue
        first = next((line.strip() for line in body.splitlines() if line.strip()), "")
        points = [first[:60]] if first and not first.startswith(("|", "```", "~~~")) else []
        branches.append(dict(label=title[:20], points=points))
        if len(branches) == 4:
            break
    if branches:
        state["mindmap"] = dict(title=space_title(state["goal"])[:18], branches=branches)
    emit("trace", "报告提纲 · 完整脑图在打开时生成")
    return {"route": "full_map"}
