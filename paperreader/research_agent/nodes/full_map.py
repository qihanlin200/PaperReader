"""Prepare local report layout. Full mind maps are requested by the reader."""
from ..answer_layout import layout_blocks, local_layout
from ..policy import skill_enabled


def full_map_node(graph_state, *, state, emit, limit):
    summary = graph_state["summary"]
    if skill_enabled(limit.allowance.policy, "answer_layout"):
        emit("trace", "本地排版 · 按报告原文生成组件")
        emit("answer_layout", local_layout(layout_blocks(summary, force=True)))
    status = "已完成" if state["approval"]["verdict"] == "PASS" else "部分完成"
    return {"result": (status, summary)}
