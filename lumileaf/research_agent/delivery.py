"""Tie planning, synthesis and review to one user-facing outcome."""
import re


OUTCOMES = {
    "implementation": "先给能动手的最小方案。说明输入、操作、预期输出、成败检验和失败处理，可用示例辅助讲解。",
    "explanation": "先直答，再用一个例子说明因果机制、适用条件和常见误解。",
    "decision": "先给推荐和取舍，再说明哪个条件会改变选择。",
    "diagnosis": "先给最有区分度的检查，再说明不同结果对应的原因和下一步。",
    "verification": "先给判断，再说明支持和反驳它的关键证据、成立条件及未知项。",
    "survey": "先综合共同点、差异和演进，再按用户指定的范围展开对照。",
    "other": "直接交付用户要求的成果，首段让用户知道答案和下一步。",
}

PURPOSE_GUIDE = (
    '按用户要解决的问题选择 purpose。借鉴资料设计、实现、改进或选型用 apply，论文是参考。'
    '仅当用户要评议论文本身的主张、证据或实验可靠性时用 paper_review。'
    '同时要求核查既有断言并设计检验该断言的对照时，以断言核查为主；仅为自己的方案选型仍用 apply。'
    '问作者如何实现、为什么这样设计、参数怎么选均不等于评审。其余如普通解释、综述用 general。'
)


def purpose(state):
    # Scope resolution precedes planning. Older runs only have the delivery contract.
    if state.get("purpose") in ("apply", "paper_review", "general"):
        return state["purpose"]
    kind = state.get("delivery", {}).get("kind")
    if kind == "verification":
        return "paper_review"
    return "apply" if kind in ("implementation", "decision", "diagnosis") else "general"


# A paper's ablation can guide a parameter choice. Only suppress an unrelated
# demand for academic validation, never a factual error in the proposed answer.
_AUDIT = re.compile(
    r"(?:缺少?|未提供|没有|不足|核查|核对|补充|补做|验证).{0,8}(?:消融|对照实验|显著性检验)|"
    r"(?:论文|作者|实验|证据|消融|论据).{0,10}(?:严谨|充分|可靠性|归因是否成立)|"
    r"(?:missing|lack of|no)\s+(?:an?\s+)?(?:ablation|control experiment)", re.I)
_ACTION = re.compile(
    r"参数|阈值|选型|取舍|开销|部署|回滚|复现步骤|用户方案|失效|适用条件|"
    r"误引|错引|错误|不符|不支持|夸大|断言|声称|草稿|parameter|threshold|trade.off", re.I)


def paper_only(state, item, *fields):
    """Scope guard shared by planning, investigation and independent review."""
    if not isinstance(item, dict) or purpose(state) == "paper_review":
        return False
    if item.get("gap_kind") == "paper_review":
        return True
    if purpose(state) != "apply":
        return False
    text = " ".join(item[k] for k in fields if isinstance(item.get(k), str))
    return bool(_AUDIT.search(text) and not _ACTION.search(text))


_WALKTHROUGH = re.compile(r"示例|例子|举例|推演|走法|可运行|walkthrough|worked example", re.I)
_EXECUTION = re.compile(
    r"(?<!可)运行(?!反馈|环境|机制)|跑|实测|执行(?!反馈|环境|机制)|测试|复现.{0,6}(?:指标|结果)|"
    r"\b(?:run|execute|benchmark|measure|reproduce)\b", re.I)
_DESIGN_REQUEST = re.compile(
    r"(?:设计|制定|拟定|规划|给出|提出|提供).{0,18}(?:实验|方案|流程|策略|计划|规则|判据|条件|标准|步骤|方法)")
_DESIGN_GOAL = re.compile(
    r"^(?:规定|说明|明确|定义|设计|制定|给出|列明|列出|提出|解释|描述).{0,42}"
    r"(?:条件|触发|时机|何时|窗口|标准|阈值|判据|规则|流程|步骤|策略|方案)")
_DESIGN_CHECK = re.compile(
    r"读者(?:能|可)|能否(?:说明|判断|区分|给出)|说明|明确|列出|描述|解释|写明|给出|包含|覆盖|区分|可据此")
_OBSERVED_WORK = re.compile(
    r"(?:实际|真实|现场|立即|亲自|现在|帮我|替我|直接|已经|已完成).{0,12}"
    r"(?:操作|部署|发布|下线|停用|回滚|回退|验证|测量|采集|统计|日志|数据|结果|指标|耗时|实验)|"
    r"(?:并|然后|再|接着|以及|请|同时|完成|开展|实施|进行|做)(?:在.{1,10}上)?"
    r"(?:做|完成|开展|实施|进行|部署|上线|下线|停用|回滚|回退|采集|测量|测一下|测出|验证|复现)|"
    r"(?:完成|开展|实施|进行|做)(?:一轮|一次|一组|该|这个|对照|线上|线下|最小){0,3}(?:实验|试验|测评|评测)|"
    r"(?:给出|提交|提供|附上|返回|报告|汇报|输出)(?:本次|实地|真实|实际|实验|测量|原始|线上){1,3}(?:结果|数据|记录|日志|指标|耗时|通过率)")

_SOURCE_LIMIT = re.compile(
    r"(?:(?:遵守|限定|仅限|仅使用|只使用|仅用|只用|限于|使用)?(?:本轮|当前|所给|指定|提供的|本地|授权|已有|给定的?)?"
    r"\s*(?:这\s*)?(?:\d+\s*篇\s*)?(?:资料|论文|文献|文件|PDF|来源)(?:范围|限制)?|"
    r"(?:不|禁止|不得|禁用|禁)(?:联网(?:检索|搜索)?|网|修改(?:原文件|原文|文件|论文|PDF)))"
    r"(?:的限制)?[，、,。及和与\s]*", re.I)

_LOCATOR = re.compile(r"页码|页号|章节|图表|表号|图号|出处|引用位置|来源位置|原文位置|PDF\s*页", re.I)
_CITATION_TASK = re.compile(
    r"(?:(?:为|给|对)?(?:每项|每个|所有|各项|主要|关键|核心|相关|重要)*(?:事实|说法|依据|论断|主张|判断|结论|引文))?"
    r"(?:都|均|需|须|应)?(?:提供|标注|标明|注明|标出|附上|列明|给出|附有|补充|定位)"
    r"(?:(?:可追溯|可核查|具体|对应|准确|相关)的?)?"
    r"(?:PDF|页码|页号|章节|图表|附录|表号|图号|算法号|出处|引用|原文|来源|定位|位置|编号|标题|"
    r"论文|具体|对应|以及|或者|及|和|与|或|的|、|，|,|/|\s)+[。.]?", re.I)
_DESIGN_INTENT = re.compile(r"(?:设计|拟定|规划|制定|提出|给出).{0,28}(?:迭代|流程|方案|策略|步骤|计划|闭环)")
_DESIGN_OPERATION = re.compile(r"回退|回滚|撤销|恢复|降级|失败处理|触发条件|验收规则|停止条件|保留规则")
_PAPER_REQUIREMENT = re.compile(
    r"论文|文献|文中|作者|原文|原始配置|原始参数|证据|出处|引文|引用|页码|章节|图表|"
    r"核对|复核|核查|核实|验证了|复现|证明|实证|实验结果|实测|评议|消融|数据集|"
    r"原方法|原算法|原实验|研究结论|对比研究|比较.{0,12}(?:方法|研究)")


def _guidance_request(run, state):
    request = run["question"] + " " + (state.get("focus") or "")
    request = re.sub(r"(?:无需|不用|不必|不要|不需要)(?:实际)?(?:运行|执行|实测|跑)|(?:能|可)执行的", "", request)
    request = re.sub(r"(?:何时|什么时候|是否)继续|测试(?=方案|计划|设计|标准|用例)", "", request)
    if _EXECUTION.search(request) or _OBSERVED_WORK.search(request) or re.search(r"继续|接着|按上次|如前所述", request):
        return ""
    return request


def source_constraint(run, state, goal):
    """A read-only scope rule does not request an experiment. Never relax a mixed goal."""
    if not (purpose(state) == "apply" and goal.get("kind") == "execution" and run.get("library_only")
            and not run.get("academic") and not run.get("web_search") and not run.get("paper_search")):
        return False
    if not _guidance_request(run, state) or _EXECUTION.search(goal["verify"]) or _OBSERVED_WORK.search(goal["verify"]):
        return False
    return not _SOURCE_LIMIT.sub("", goal["text"].strip())


def citation_only(run, state, goal):
    """A request to locate supporting passages still needs source-backed paragraphs."""
    if goal.get("kind") != "execution" or not _CITATION_TASK.fullmatch(goal["text"].strip()):
        return False
    check = goal["verify"]
    return bool(_LOCATOR.search(_guidance_request(run, state)) and _LOCATOR.search(goal["text"])
                and _LOCATOR.search(check) and not _EXECUTION.search(check) and not _OBSERVED_WORK.search(check))


def design_only(run, state, goal):
    """Only an explicitly requested design with operational safeguards can be uncited."""
    if purpose(state) != "apply" or goal.get("kind") != "analysis":
        return False
    text, verify = goal["text"].strip(), goal["verify"]
    if not (_DESIGN_INTENT.search(_guidance_request(run, state)) and _DESIGN_INTENT.match(text)
            and _DESIGN_OPERATION.search(text + " " + verify) and _DESIGN_CHECK.search(verify)):
        return False
    # A named phase in a proposed workflow is not an instruction to execute it.
    check = re.sub(r"(?<=[、，,])(?:运行|执行)[与和及](?:评测|评估|验证)(?=[、，,；;。])", "", verify)
    description = text + " " + check
    return not (_PAPER_REQUIREMENT.search(description) or _EXECUTION.search(description)
                or _OBSERVED_WORK.search(description))


def example_only(run, state, goal):
    """Only classify instructions when both request and acceptance test are prospective."""
    if purpose(state) != "apply" or goal.get("kind") != "execution":
        return False
    request = _guidance_request(run, state)
    description = goal["text"] + " " + goal["verify"]
    if (not request or _EXECUTION.search(description) or _OBSERVED_WORK.search(description)
            or _PAPER_REQUIREMENT.search(description)):
        return False
    return bool(_WALKTHROUGH.search(description) or (
        _DESIGN_REQUEST.search(request) and _DESIGN_GOAL.match(goal["text"].strip())
        and _DESIGN_CHECK.search(goal["verify"])))


def purpose_prompt(state):
    return {
        "apply": "以解决用户自己的问题为目标。按约束检索可借鉴的机制、步骤、设计理由和参数依据，"
                 "比较取舍，组合成可操作的方案。区分原文做法与迁移建议。无需评审参考论文的实验严谨性。",
        "paper_review": "用户要求评议论文本身。围绕所问主张严格核对原文、对照、实验条件、反例和推论边界。",
        "general": "按原问选择相关材料并直接回答，勿自行增加论文评审。",
    }[purpose(state)]


PLAN_GUIDE = (
    "从原话推断用户读完要做什么，遵守其指定的形式、深度和排除项。"
    "若原问明确排除举例、只要简答或指定了无法展开推演的格式，请将该限制逐字摘录到 delivery.format_constraint，否则省略。"
    "delivery.kind 选择 " + "|".join(OUTCOMES) + "，outcome 写用户可以完成的具体行动。"
    "只有评审论文论据时才用 verification。参考论文解决问题时按用户目标选 implementation、decision 或 diagnosis。"
    "只将实现该行动的必要条件设为 goals。来源目录仅代表可用资料，限定来源也不要求逐篇覆盖。"
    "只用给定材料、不联网或不修改文件是范围约束，不能列为 execution。"
    "设计实验、说明操作时机和判定条件用 implementation，要求实际操作或实测结果才用 execution。"
    "迁移设计和回退办法用 implementation。论文事实与出处随相应解决步骤说明，不单列任务。"
    "方案组合、数字推演和参数取舍保留为交付要求，由主 Agent 完成，不另建只依赖已有材料的任务。"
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


def delivery_for(run, plan, *, intent=None):
    spec = plan.get("delivery")
    spec = spec if isinstance(spec, dict) else {}
    kind = spec.get("kind")
    if intent == "paper_review" and kind != "verification":
        kind, spec = "verification", {}
    elif intent in ("apply", "general") and kind == "verification":
        kind, spec = ("implementation" if intent == "apply" else "other"), {}
    if not isinstance(kind, str) or kind not in OUTCOMES:
        implementation = any(g.get("kind") == "implementation" for g in plan.get("goals") or [])
        kind = "implementation" if implementation else "other"
    outcome = spec.get("outcome")
    delivery = dict(kind=kind, outcome=outcome.strip() if isinstance(outcome, str) and outcome.strip()
                    else run["question"], check=OUTCOMES[kind])
    constraint = spec.get("format_constraint")
    if isinstance(constraint, str) and constraint.strip() and constraint.strip() in run["question"]:
        delivery["format_constraint"] = constraint.strip()
    return delivery


def guidance(state):
    delivery = state.get("delivery")
    if not delivery:
        return ""
    return ("原话和用户明确限制优先于计划及领域建议。交付目标：" + delivery["outcome"]
            + "。验收：" + delivery["check"] + "只保留会改变答案、适用条件或下一步的证据。")
