"""Tie planning, synthesis and review to one user-facing outcome."""
import re


OUTCOMES = {
    "implementation": "先给能动手的最小方案。用同一例子说明输入、操作、预期输出、成败检验和失败处理。",
    "explanation": "先直答，再用一个例子说明因果机制、适用条件和常见误解。",
    "decision": "先给推荐和取舍，再说明哪个条件会改变选择。",
    "diagnosis": "先给最有区分度的检查，再说明不同结果对应的原因和下一步。",
    "verification": "先给判断，再说明支持和反驳它的关键证据、成立条件及未知项。",
    "survey": "先综合共同点、差异和演进，再按用户指定的范围展开对照。",
    "other": "直接交付用户要求的成果，首段让用户知道答案和下一步。",
}

PLAN_GUIDE = (
    "从原话推断用户读完要做什么，遵守其指定的形式、深度和排除项。"
    "delivery.kind 选择 " + "|".join(OUTCOMES) + "，outcome 写用户可以完成的具体行动。"
    "只将实现该行动的必要条件设为 goals。来源目录仅代表可用资料，限定来源也不要求逐篇覆盖。"
    "除非用户明确要求，不安排文献图谱、全库盘点、逐篇实验对照、引用统计或分阶段路线。"
    "默认只安排一项聚焦调查，有独立缺口才拆分。最后的综合、写报告和审查由后续环节负责，不另设子任务。"
    "优先用 documents 指定最相关的资料，不因资料多增加任务。"
)

# Guard against turning the size of the library into an acceptance criterion.
_INVENTORY = re.compile(r"逐篇|每篇|各篇|文献角色图谱|(?:全部|所有|全库|\d+\s*篇).{0,5}(?:图谱|角色|矩阵|文献清单)")
_REQUEST = re.compile(
    r"逐篇|每一?篇|各篇|综述|文献图谱|文献角色|全库盘点|逐一|一一|"
    r"(?:对比|比较|总结|分析|归纳|梳理|整理|列出).{0,10}(?:论文|文献|文章|篇|资料)|"
    r"(?:论文|文献|文章|篇|资料).{0,8}(?:异同|对比|比较|区别|差异)|"
    r"literature review|each (?:paper|article)|paper.by.paper", re.I)
_EXCLUDE = re.compile(r"(?:不要|无需|不必|不用|避免|禁止).{0,4}(?:逐篇|每篇|逐一|综述|文献图谱)")


def inventory_requested(run):
    question = run["question"]
    if _EXCLUDE.search(question):
        return False
    if _REQUEST.search(question):
        return True
    if re.search(r"继续|刚才|上次|上述|之前|前面|按这个|接着", question):
        for message in reversed(run.get("conversation", [])):
            if message["role"] == "user" and _REQUEST.search(message["content"]):
                return not _EXCLUDE.search(message["content"])
    return False


def expands_scope(run, plan):
    if inventory_requested(run):
        return False
    fields = [plan.get("goal", "")]
    if isinstance(plan.get("delivery"), dict):
        fields.append(plan["delivery"].get("outcome", ""))
    for item in (plan.get("goals") or []) + plan["tasks"]:
        fields.extend(item.get(k, "") for k in ("text", "verify", "title", "question"))
    return any(_INVENTORY.search(_EXCLUDE.sub("", str(v))) for v in fields)


def delivery_for(run, plan):
    spec = plan.get("delivery")
    spec = spec if isinstance(spec, dict) else {}
    kind = spec.get("kind")
    if not isinstance(kind, str) or kind not in OUTCOMES:
        implementation = any(g.get("kind") == "implementation" for g in plan.get("goals") or [])
        kind = "implementation" if implementation else "other"
    outcome = spec.get("outcome")
    return dict(kind=kind, outcome=outcome.strip()[:250] if isinstance(outcome, str) and outcome.strip()
                else run["question"][:250], check=OUTCOMES[kind])


def guidance(state):
    delivery = state.get("delivery")
    if not delivery:
        return ""
    return ("原话和用户明确限制优先于计划及领域建议。交付目标：" + delivery["outcome"]
            + "。验收：" + delivery["check"] + "只保留会改变答案、适用条件或下一步的证据。")
