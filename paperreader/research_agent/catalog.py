"""Local research-space inventory and model-facing document numbers."""
import re


_LIBRARY = r"(?:当前|现在|目前)?(?:我的|本课题的|课题的)?(?:知识库|资料库|文献库)(?:里|中|内|里面)?"
_ITEMS = r"(?:资料|论文|文章|文献|文件|内容|文档)"
_INVENTORY = re.compile(
    rf"(?:请|麻烦)?(?:帮我|告诉我)?(?:"
    rf"{_LIBRARY}(?:目前|现在|当前)?(?:一共|都)?有(?:哪些|什么|多少[份篇个]?|几[份篇个]){_ITEMS}?"
    rf"|(?:列出|列一下|查看|展示|显示|看看){_LIBRARY}的?(?:全部|所有)?{_ITEMS}?"
    rf"|{_LIBRARY}的?{_ITEMS}?(?:目录|清单|列表)"
    rf")(?:呢|吗)?"
)


def is_catalog_question(question):
    # Only whole requests qualify. "知识库里有哪些论文提到了 X" needs evidence.
    text = "".join(question.split()).rstrip("？?。！!")
    return bool(_INVENTORY.fullmatch(text))


def catalog_answer(sources):
    if not sources:
        return "当前课题的知识库暂时为空。请在左侧「知识库」添加资料。"
    titles = [f"{i}. {' '.join(item['title'].split())}" for i, item in enumerate(sources, 1)]
    return "\n".join([f"当前课题的知识库共有 {len(sources)} 份资料。", *titles])


def document_ids(documents, sources):
    """Resolve only numbers shown in the prompt, including JSON string numbers."""
    numbers = {str(i): item["id"] for i, item in enumerate(sources[:24], 1)}
    values = documents if isinstance(documents, list) else [documents]
    return list(dict.fromkeys(numbers[key] for value in values
                              if (key := str(value).strip()) in numbers))


def named_document(question, sources):
    """Recover a single unambiguous title or paper name such as 'SkillRL: …'."""
    titles = re.findall(r"《([^》]+)》", question)
    if titles:
        exact = [item["id"] for item in sources if item["title"].strip() == titles[0]]
        return exact[0] if len(titles) == len(exact) == 1 else None
    matches = []
    for item in sources:
        name = re.split("[:：]", item["title"], maxsplit=1)[0].strip()
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{2,}", name):
            continue
        if re.search(rf"(?<![A-Za-z0-9_-]){re.escape(name)}(?![A-Za-z0-9_-])", question, re.IGNORECASE):
            matches.append(item["id"])
    return matches[0] if len(matches) == 1 else None
