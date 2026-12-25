"""Explicit, one-turn mind map requests. Never infer commands from prior messages."""
import re

from .operations import expand_mindmap
from .policy import skill_enabled


_MAP = r"(?:思维脑图|思维导图|脑图|mind\s*map)"
_PREVIOUS = (r"(?:刚才|刚刚|刚生成|上面|上述|之前|前面|最近|最新|这次|本次|当前|上次|上一轮|上一份|上一条|这份|这篇|上文|上一个)"
             r"(?:的)?(?:研究报告|报告|回答|内容|结论|对话|研究结果)?|研究报告|报告")
_COMMAND = re.compile(
    rf"(?:请\s*)?(?:帮我|给我|为我)?\s*"
    rf"(?:(?:根据|基于|针对|为|将|把|用|给)\s*(?:{_PREVIOUS})[，,\s]*)?"
    rf"(?:生成|绘制|画|做|制作|输出|整理成|整理为|转换成|转成|转为|绘制成|画成|做成)\s*"
    rf"(?:一下|一份|一个|一张|一幅|个|张|份)?\s*(?P<topic>[^，。！？?\n]{{1,100}}?的)?"
    rf"{_MAP}(?:[：:]\s*(?P<text>.+))?[。！!]*", re.I | re.S)


def mindmap_request(question):
    """None for ordinary queries, empty string for history, otherwise explicit material."""
    question = question.strip()
    slash = re.fullmatch(r"/mindmap(?:[\s:：]+(.*))?", question, re.I | re.S)
    if slash:
        text = (slash[1] or "").strip()
        return "" if re.fullmatch(_PREVIOUS, text) else text
    match = _COMMAND.fullmatch(question)
    if not match:
        return None
    if match["text"]:
        return match["text"].strip()
    topic = (match["topic"] or "")[:-1].strip()
    if re.search(r"不要|不需要|不生成|取消|禁止|无需", topic):
        return None
    return "" if re.fullmatch(_PREVIOUS, topic) else topic


def generate(run, state, material, config, key, limit, emit, model):
    if not skill_enabled(run["policy"], "mindmap"):
        return "失败", "当前研究权限未启用思维脑图技能。"
    if not material:
        material = next((m["content"] for m in reversed(run.get("conversation", []))
                         if m["role"] == "assistant"), "")
    if not material:
        return "已完成", "没有可用的回答或报告。请在 /mindmap 后粘贴要整理的内容。"
    emit("trace", "加载 Skill · mindmap")
    root = expand_mindmap(material, config, key, limit, model=model, emit=emit)
    limit.before_dispatch()
    state["mindmap"] = root

    def outline(node, indent=""):
        yield indent + "- " + node["label"]
        for child in node["children"]:
            yield from outline(child, indent + "  ")

    return "已完成", "\n".join(outline(root))
