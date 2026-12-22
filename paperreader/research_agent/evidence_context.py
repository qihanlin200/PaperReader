"""Build bounded, auditable evidence views without cutting a quoted passage."""
import re

from .operations import CITATION


def level(entry):
    default = {"academic": "题录", "web": "搜索摘要"}.get(entry.get("kind"), "原文")
    return entry.get("level") or default


def citations(text):
    return list(dict.fromkeys(int(m[1]) for m in CITATION.finditer(text)))


def compact(text, limit):
    if len(text) <= limit:
        return text
    lines = sorted(text.splitlines(), key=lambda line: not bool(CITATION.search(line)))
    kept = []
    for line in lines:
        if len(line) + 1 <= limit:
            kept.append(line)
            limit -= len(line) + 1
    return "\n".join(kept) + "\n〔部分发现未展开〕"


def findings(tasks):
    return "\n\n".join(
        f"任务 {i} · {t.get('title', '')}（{t.get('status', '')}）\n{compact(t['answer'], 3600)}"
        for i, t in enumerate(tasks, 1))


def evidence_view(state, evidence, emit, *, budget=24000, restrict=None, first=()):
    # Numbering never changes, including when new evidence jumps to the front.
    priority = [*first, *state.get("new_refs", [])]
    for claim in state.get("claims", []):
        priority.extend(claim["refs"])
    for task in state["tasks"]:
        priority.extend(citations(task["answer"]))
    order = dict.fromkeys(priority + list(range(1, len(evidence)+1)))
    segments, visible, skipped = [], [], []
    for n in order:
        if not 1 <= n <= len(evidence) or (restrict is not None and n not in restrict):
            continue
        entry = evidence[n-1]
        location = f" p.{entry['page']+1}" if isinstance(entry.get("page"), int) else ""
        segment = (f"【E{n}】{entry.get('title', '')}{location}（{level(entry)}）\n"
                   f"{entry['text']}\n")
        if entry.get("calculated"):
            segment += "本地工具结果（非原文）：" + entry["calculated"] + "\n"
        if len(segment) > budget or not entry["text"].strip():
            skipped.append(n)
            continue
        segments.append(segment)
        visible.append(n)
        budget -= len(segment)
    view = dict(visible=visible, skipped=skipped)
    emit("trace", f"原文回读 · 完整段落 {len(visible)}/{len(visible)+len(skipped)} · 未展开 {len(skipped)}")
    return "".join(segments), view


def visible_citations(text, visible):
    return CITATION.sub(lambda m: m[0] if int(m[1]) in visible else "〔引用待验证〕", text)


def evidence_number(value):
    """Convert only an unambiguous E-number. Membership still needs validation."""
    if isinstance(value, str) and re.fullmatch(r"E[1-9][0-9]{0,8}", value):
        return int(value[1:])
    return value


def review_claims(entries, visible, evidence, count):
    claims = []
    for item in entries[:40] if isinstance(entries, list) else []:
        if not isinstance(item, dict):
            continue
        task, claim = item.get("task"), item.get("claim")
        if type(task) is not int or not 1 <= task <= count or not isinstance(claim, str) or not claim.strip():
            continue
        numbers = item.get("refs")
        numbers = [evidence_number(n) for n in numbers] if isinstance(numbers, list) else []
        refs = [n for n in numbers if type(n) is int and n in visible]
        support = item.get("support")
        if (support not in ("直接支持", "间接支持", "冲突") or not refs or len(refs) != len(numbers)
                or not any(level(evidence[n-1]) == "原文" for n in refs)):
            support = "待核验"
        claims.append(dict(task=task, claim=visible_citations(claim.strip()[:400], visible),
                           refs=list(dict.fromkeys(refs)), support=support))
    return claims


def quality_text(state):
    if not state.get("quality"):
        return ""
    claims = state.get("claims", [])
    supported = sum(c["support"] == "直接支持" for c in claims)
    parts = [state["quality"]]
    goals = state.get("requirements", [])
    if state.get("publication") and goals:
        met = sum(g.get("status") == "已满足" for g in goals)
        parts = ["终审通过" if state["publication"].get("verdict") == "PASS" else "限定交付",
                 f"{met}/{len(goals)} 项验收目标已满足"]
    elif claims:
        parts.append(f"{supported}/{len(claims)} 项主张有直接依据")
    if state.get("stop_reason"):
        parts.append(state["stop_reason"])
    return " · ".join(parts)
