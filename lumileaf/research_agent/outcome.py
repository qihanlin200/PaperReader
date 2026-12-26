"""Offline report sections. A report never grants publication or exposes raw drafts."""
from .evidence_context import level
from .revisions import open_issues


def outcome_sections(run):
    state = run.get("workflow") or {}
    status = run["status"]
    published = bool(state.get("publication")) and status in ("已完成", "部分完成")
    summary = state.get("withheld") or state.get("stop_reason", "")
    if not published and status in ("失败", "达到调用上限", "未发布"):
        summary = summary or run.get("answer", "")[:300]
    sections = [dict(title="研究报告", text=run["question"] + ("\n" + summary if summary else ""),
                     question="", area="header", summary=summary)]

    def add(title, text, question="", *, area="evidence"):
        # Preserve the original section order for saved follow-up links and exports.
        sections.append(dict(title=title, text=text, question=question,
                             area="questions" if question else area))

    goals = state.get("requirements", [])
    legacy = not goals and status in ("已完成", "部分完成") and bool(run.get("answer"))
    if goals:
        add("验收条件", "\n\n".join(
            f"{i}. " + " · ".join(filter(None, (g["text"], g.get("verify"), g.get("status", "待核对"))))
            + "".join(f"【E{n}】" for n in g.get("refs", []))
            for i, g in enumerate(goals, 1)))
    if published:
        revised = state["publication"].get("verdict") == "REVISED"
        title = "修订稿 · 未复审" if revised else "已核实结论" if status == "已完成" else "已核实部分"
        add(title, run["answer"], area="answer")
    elif legacy:
        add("历史回答 · 未记录独立审查", run["answer"], area="answer")
    else:
        add("发布状态", "本轮没有通过最终审查的正式结论。以下记录只用于后续核对。", area="status")

    groups = {}
    evidence = run.get("evidence", [])
    for claim in state.get("claims", []):
        if claim.get("resolved_conflict") and published:
            continue
        refs = [n for n in claim.get("refs", []) if type(n) is int and 1 <= n <= len(evidence)]
        direct = refs and all(level(evidence[n-1]) == "原文" for n in refs)
        support = claim.get("support")
        if support == "直接支持" and direct:
            if published:
                continue
            label = "有原文支持的阶段发现 · 尚未通过终审"
        elif support == "冲突":
            label = "证据冲突 · 不宜采信"
        else:
            label = "间接支持或依据不足 · 待核验"
        refs_text = "".join(f"【E{n}】" for n in refs)
        groups.setdefault(label, []).append(f"• {claim['claim']} {refs_text}")
    for label, items in groups.items():
        if label.startswith("有原文"):
            add(label, "\n\n".join(items), area="findings")
        else:
            add(label, "\n\n".join(items), f"请逐项核对「{label}」中的主张，指出原文与推断的区别。")
    if published:
        for item in state.get("issue_ledger", []):
            if item.get("kind") == "conflict" and item["status"] == "已解决":
                decision = item["resolution"]
                refs = "".join(f"【E{n}】" for n in decision["refs"])
                add(f"{item['id']} · 已核对", decision["reason"] + " " + refs)
    pending = open_issues(state)
    for item in pending:
        suggestion = item.get("suggestion") or "回读对应原文，核对冲突和适用条件，再修订相关段落。"
        add(f"{item['id']} · 存疑 · 出现 {len(item['rounds'])} 轮",
            f"{item['reason']}\n建议核查方向 · {suggestion}",
            f"请继续核查 {item['id']} 中的问题「{item['reason']}」，给出依据和可行的修正。")
    if state.get("gap"):
        gap = state["gap"]
        add("证据缺口", gap, f"请针对这个缺口补充证据并说明验证方法「{gap}」。")
    if not pending and not published and not legacy:
        reviews = state.get("final_reviews") or []
        last = reviews[-1].get("reason", "") if reviews else ""
        if last:
            add("最后一次审查意见", last, f"请继续核对审查意见「{last}」。")
        elif not state.get("gap"):
            add("后续建议", "查看执行追踪中的中断位置，确认可用资料和调用额度后再继续。",
                "这次研究停在哪一步？请说明恢复研究还需要哪些条件。")
    return sections
