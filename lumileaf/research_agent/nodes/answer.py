"""Research graph node: answer."""
from ..conversation import dialogue
from ..operations import CITATION, answer_question
from ..policy import skill_enabled
from ..answer_layout import layout_blocks, local_layout


def answer_node(_, *, run, state, publish, sources, model_config, key, theme, limit, emit, model, academic, call):
    if state:
        publish("作答")
    # Legacy mode-only decisions may still request an explicit search via the UI.
    if state.get("mode") == "chat" and state.get("source") == "model" and not run.get("academic"):
        emit("trace", "对话回复 · 结合本会话上下文")
        system = (
            "你是陪用户一起思考的研究伙伴。自然接话，先回应对方真正关心的事，按需要展开，别套用研究报告。"
            "以用户最新表达为准。承接最近相关的问答、指代、选项和约束，允许用户随时纠正你、切换话题。"
            "讨论时给具体判断和理由，教学时可结合例子分步解释。用户质疑时重新检查自己的说法。"
            "有合理理解就直接回答，必要时简短说明假设。确实无法继续时只问一个关键问题。"
            "本轮是对话，没有调用检索或执行工具。不要编造引用、执行记录或已完成的操作。"
            "区分会话记录、一般知识和推测。解释研究状态时依据记录，未发布的研究不能当成已核实结论，"
            "不要把核验比例直接当成未发布原因。信息不足时指出具体缺口。"
            + run.get("skill_prompt", ""))
        answer = call(system, dialogue(run, run["question"]), lambda text: emit("chunk", text))
        if not answer.strip():
            return {"result": ("失败", "模型未返回对话内容，请重试。")}
        publish("完成")
        return {"result": ("已完成", CITATION.sub("〔引用未核验〕", answer.strip()))}
    if state.get("mode") == "lookup" and state.get("subject"):
        # The resolved subject can include private context. Only expand the local search.
        run = dict(run, lookup_subject=state["subject"], query=state["subject"] + "\n" + run["query"],
                   academic_query=run.get("academic_query") or run["query"])
    status, answer = answer_question(run, sources, model_config, key, theme, limit, emit,
                                     model=model, academic=academic)
    if status == "已完成":
        if skill_enabled(run.get("policy", {}), "answer_layout"):
            emit("trace", "执行排版技能 · A2UI")
            cards = local_layout(layout_blocks(answer))
            emit("answer_layout", cards)
        if state:
            publish("完成")
    return {"result": (status, answer)}
