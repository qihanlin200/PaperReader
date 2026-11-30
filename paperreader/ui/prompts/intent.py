"""Instructions and parsing for the shared reading and followup composer."""

import json
import re


INTENT_INSTRUCTION = """你只负责判断用户这次输入要启动哪种论文任务。只返回 JSON：
{"intent":"quick|deep|followup|continue","target":"analysis|followup|auto"}
quick：对整篇论文做大致、简要、快速分析，或未指定深度的分析、概述、询问文章讲什么。
deep：明确要求详细、完整、深入地分析整篇论文或精读。
followup：针对论文具体内容、术语、段落、证据等提问；详细解释某一问题仍属于追问。
continue：要求继续、恢复、接着完成刚才停止或异常中断的任务。target 指定要继续分析或追问；不明确则 auto。
若用户引用了 PDF 选中文字且并非明确继续，优先 followup。不要回答问题本身。"""


def parse_intent(response):
    """Return a validated route, even if the model wraps its JSON in a fence."""
    match = re.search(r"\{[^{}]*\}", response or "", re.S)
    if not match:
        raise ValueError("意图识别未返回有效 JSON。")
    data = json.loads(match.group())
    intent = data.get("intent")
    target = data.get("target", "auto")
    if intent not in {"quick", "deep", "followup", "continue"} or target not in {
        "analysis", "followup", "auto"
    }:
        raise ValueError("意图识别返回了未知任务类型。")
    return intent, target
