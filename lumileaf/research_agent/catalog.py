"""Local research-space inventory and model-facing document numbers."""
import re
import unicodedata

from lumileaf.services.retrieval import query_terms, terms
from .paper_reading import expanded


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
        return "当前课题的知识库暂时为空。请在上方「知识库」页签导入文档。"
    titles = [f"{i}. {' '.join(item['title'].split())}" for i, item in enumerate(sources, 1)]
    return "\n".join([f"当前课题的知识库共有 {len(sources)} 份资料。", *titles])


def _rank_titles(sources, question):
    named, _, _ = title_mentions(question, sources)
    tokens = query_terms(expanded(question))
    rows = []
    for i, item in enumerate(sources, 1):
        title = item["title"]
        score = (bool(title and title in question) or item["id"] in named,
                 len(tokens.intersection(terms(title))))
        rows.append((score, i, item))
    return sorted(rows, key=lambda row: row[0], reverse=True)


def catalog_window(sources, question, limit=64):
    """Keep original ordinals, including late titles in large authorized libraries."""
    if len(sources) <= limit:
        return list(enumerate(sources, 1))
    return [(i, item) for _, i, item in _rank_titles(sources, question)[:limit]]


def related_titles(sources, question, limit=6):
    """Offer topic context only. A match grants neither evidence nor a routing decision."""
    if not sources:
        return []
    return [" ".join(item["title"].split())[:100]
            for score, _, item in _rank_titles(sources, question)[:limit] if any(score)]


def document_ids(documents, sources, *, question=""):
    """Resolve only numbers shown in the prompt, including JSON string numbers."""
    numbers = {str(i): item["id"] for i, item in catalog_window(sources, question)}
    values = documents if isinstance(documents, list) else [documents]
    return list(dict.fromkeys(numbers[key] for value in values
                              if (key := str(value).strip()) in numbers))


def title_mentions(question, sources):
    """Return unique title hints, positive coordination and whether scope needs reasoning."""
    def normalize(text):
        return re.sub(r"\^(?=\d)", "", unicodedata.normalize("NFKC", text))

    text = normalize(question)
    folded = text.casefold()
    matches = {}
    for item in sources:
        head, sep, _ = normalize(item["title"]).partition(":")
        name = " ".join(head.split())
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_ -]{2,95}", name):
            continue
        aliases = [(name, re.I)]
        words = name.split()
        if sep and 3 <= len(words) <= 7 and all(w.isalpha() for w in words):
            # A derived acronym must be capitalized and unique within this authorized catalog.
            aliases.append(("".join(w[0] for w in words).upper(), 0))
        for alias, flags in aliases:
            if alias.casefold() not in folded:
                continue
            for hit in re.finditer(rf"(?<![A-Za-z0-9_-]){re.escape(alias)}(?![A-Za-z0-9_-])", text, flags):
                matches.setdefault(hit.span(), set()).add(item["id"])
    names, gaps, end, ambiguous = {}, [], 0, False
    for (start, stop), ids in sorted(matches.items(), key=lambda x: (x[0][0], -x[0][1])):
        if start < end:
            continue
        if len(ids) != 1:
            ambiguous = True
            continue
        if names:
            gaps.append(text[end:start].strip(" 《》"))
        names[next(iter(ids))] = text[start:stop]
        end = stop
    # A name can also occur as an exclusion, comparison target or example. In that
    # case preserve the scope decision and never infer permission to add a paper.
    scope = re.sub(rf"(?:只|仅)(?:使用|用|依据)[^，。；,\n]{{0,12}}?(?<!\d){len(sources)}\s*篇\s*(?:PDF|论文|资料)",
                   "", text, flags=re.I)
    limited = re.search(r"排除|忽略|除去|除了|跳过|无需|不(?:要|必|读|用|使用|看|考虑|纳入|参考|包括|含|查|引用|涉及)|禁止|"
                        r"(?:只|仅|限)(?:能|允许)?(?:读|看|用|使用|依据|限于|参考|选择|查|引用|从|基于|讨论|考虑|分析)|"
                        r"限于|限定|第\s*[\d一二三四五六七八九十]+\s*篇|"
                        r"\b(?:only|except|exclude|excluding|without|not|ignore|rather than)\b", scope, re.I)
    joint = len(names) > 1 and not (ambiguous or limited) and all(
        re.fullmatch(r"(?:的[^，。；,;]{1,18})?(?:和|与|及|以及|、|,|,?\s*and|&|vs\.?)", gap, re.I)
        for gap in gaps)
    complex_scope = bool(ambiguous or limited or len(names) > 1 or re.search(
        r"对比|比较|分别|结合|综合|多篇|各篇|逐篇|两篇|并列|综述|评议|核查|\b(?:compare|both|versus)\b", text, re.I))
    return names, joint, complex_scope


def named_document(question, sources):
    """Recover a single unambiguous title or paper name."""
    titles = re.findall(r"《([^》]+)》", question)
    if titles:
        exact = [item["id"] for item in sources if item["title"].strip() == titles[0]]
        return exact[0] if len(titles) == len(exact) == 1 else None
    matches, _, complex_scope = title_mentions(question, sources)
    return next(iter(matches)) if len(matches) == 1 and not complex_scope else None
