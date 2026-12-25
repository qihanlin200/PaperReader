"""Local PDF passage retrieval with page and rectangle provenance."""
from collections import Counter
from dataclasses import dataclass
from math import log
import re
import unicodedata

from paperreader.services.lazy import fitz


WORDS = re.compile(r"[a-z0-9]+|[\u3400-\u9fff]+")
CITATION = re.compile(r"【(E[1-9][0-9]*)】")
ASSISTANT_QUESTION = re.compile(
    r"(?:请)?(?:你是谁|你叫什么(?:名字)?|你是(?:什么|哪个)模型|你能做什么|介绍(?:一下)?你自己)"
    r"|who are you|what(?: is|'s) your name|what model are you|what can you do|introduce yourself"
)
STOP_WORDS = set("a an and are about can does for how in is it of on or the this to was what which with".split())
# Small bilingual vocabulary for recurring paper questions.
TOPICS = {
    "长程": "long horizon",
    "长时程": "long horizon",
    "智能体": "agent agents",
    "研究问题": "research question problem",
    "贡献": "contribution contributions novelty",
    "方法": "method methods methodology approach",
    "实验": "experiment experiments experimental evaluation",
    "结果": "result results findings",
    "基线": "baseline baselines",
    "数据集": "dataset datasets benchmark",
    "消融": "ablation",
    "局限": "limitation limitations drawback",
    "结论": "conclusion conclusions",
    "复杂度": "complexity",
    "准确率": "accuracy",
    "训练": "training",
    "推理": "inference reasoning",
}


def asks_about_assistant(question):
    normalized = unicodedata.normalize("NFKC", question).casefold()
    return ASSISTANT_QUESTION.fullmatch(" ".join(normalized.rstrip(" ?!.。！").split())) is not None


def terms(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    for match in WORDS.finditer(text):
        word = match.group()
        if word.isascii():
            if word not in STOP_WORDS:
                yield word
        elif len(word) == 1:
            yield word
        else:
            yield from (word[i:i + 2] for i in range(len(word) - 1))


def query_terms(question):
    query = set(terms(question))
    for topic, synonyms in TOPICS.items():
        if topic in question:
            query.update(synonyms.split())
    # Queries often use a singular concept while survey prose uses its plural.
    for word in list(query):
        if word.isascii() and word.isalpha() and len(word) > 3:
            query.add(word[:-1] if word.endswith("s") else word + "s")
    return query


def asks_for_definition(question):
    return bool(re.search(r"什么是|是什么|定义|what (?:is|are)|defin(?:e|ition)", question, re.I))


DEFINITION_CUE = re.compile(
    r"we (?:refer to|define)|(?:is|are) defined as|refers? to|"
    r"定义为|是指", re.I)


@dataclass(frozen=True)
class Passage:
    page: int
    text: str
    rects: tuple
    # A search chunk can end in the middle of a PDF text block.
    continues: bool = False


class PassageIndex:
    def __init__(self, doc, *, check=None):
        self.passages = []
        flags = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
        for page_number, page in enumerate(doc):
            if check is not None:
                check()
            # Text-only blocks preserve column boundaries and per-line coordinates.
            for block in page.get_text("dict", flags=flags, sort=True)["blocks"]:
                lines, rects, length = [], [], 0
                for line in block.get("lines", ()):
                    text = "".join(span["text"] for span in line["spans"]).strip()
                    if not text:
                        continue
                    if lines and length + len(text) > 900:
                        self.passages.append(Passage(page_number, "\n".join(lines), tuple(rects), continues=True))
                        lines, rects, length = [], [], 0
                    lines.append(text)
                    rects.append(line["bbox"])
                    length += len(text) + 1
                if lines:
                    self.passages.append(Passage(page_number, "\n".join(lines), tuple(rects)))
        self.counts = [Counter(terms(passage.text)) for passage in self.passages]
        self.document_frequency = Counter(term for counts in self.counts for term in counts)

    def ranked(self, question, *, selection=None, quote=""):
        query = query_terms(question + " " + quote)
        definition = asks_for_definition(question)
        weights = {term: log(1 + len(self.passages) / frequency)
                   for term in query if (frequency := self.document_frequency.get(term))}

        def rank(index):
            passage = self.passages[index]
            counts = self.counts[index]
            score = sum(weight * min(3, counts[term]) for term, weight in weights.items())
            near = 0
            if selection and selection.rects and passage.page == selection.page:
                distance = min(abs(rect[1] - selection.rects[0][1]) for rect in passage.rects)
                near = 1 if distance < 90 else 0
            if score and definition and DEFINITION_CUE.search(passage.text):
                score *= 3
            return (near, score / (1 + len(passage.text) / 900))

        ranked = [(rank(i), passage) for i, passage in enumerate(self.passages)]
        ranked.sort(key=lambda match: match[0], reverse=True)
        return [
            passage for score, passage in ranked if score > (0, 0)
        ]

    def research_passages(self, question, outline, limit=6):
        """Read definition sections and neighboring prose before isolated hits."""
        ranked = self.ranked(question)
        if not asks_for_definition(question) or not outline:
            return ranked[:limit]
        query = query_terms(question)
        sections = []
        for index, (level, title, page) in enumerate(outline):
            if not re.search(r"definition|定义", title, re.I):
                continue
            # A heading such as "Definition" inherits its topic from its parent.
            parent = ""
            for prior_level, prior_title, _ in reversed(outline[:index]):
                if prior_level < level:
                    parent = prior_title
                    break
            overlap = len(query.intersection(terms(title + " " + parent)))
            if not overlap:
                continue
            end = page + 4
            for next_level, _, next_page in outline[index + 1:]:
                if next_level <= level:
                    end = next_page
                    break
            # Include a boundary page because PDF bookmarks may point to the
            # previous page when headings follow floats or continued paragraphs.
            sections.append((overlap, page - 1, min(end, page + 5)))
        if not sections:
            return ranked[:limit]
        sections.sort(reverse=True)
        _, start, end = sections[0]
        selected = []
        covered = set()
        for page in range(start, end + 1):
            candidates = [item for item in ranked if item.page == page]
            if not any(len(item.text) >= 300 and
                       len(query.intersection(terms(item.text))) >= 2 for item in candidates):
                continue
            page_passages = [item for item in self.passages if item.page == page]
            # Dense catalogs of cited systems are navigation figures, not the
            # continuous definition text this section read is looking for.
            citations = re.findall(r"\[\d[\d, ]*\]", " ".join(item.text for item in page_passages))
            if len(citations) > 30:
                continue
            if page == start:
                for position, item in enumerate(page_passages):
                    if re.fullmatch(r"[\d.\s]*(?:definition|定义)", item.text.strip(), re.I):
                        page_passages = page_passages[position:]
                        break
            # Once a relevant section is found, read its consecutive prose.
            # Multiple windows preserve formal definitions and later elaboration.
            group, size = [], 0
            for passage in page_passages:
                if group and size + len(passage.text) > 2400:
                    selected.append(Passage(page, "\n".join(item.text for item in group),
                                            tuple(rect for item in group for rect in item.rects)))
                    group, size = [], 0
                group.append(passage)
                size += len(passage.text)
                covered.add((passage.page, passage.text))
            if group:
                selected.append(Passage(page, "\n".join(item.text for item in group),
                                        tuple(rect for item in group for rect in item.rects)))
        selected = selected[:limit]
        for passage in ranked:
            if len(selected) >= limit:
                break
            if (passage.page, passage.text) not in covered:
                selected.append(passage)
            if len(selected) >= limit:
                break
        return selected

    def context(self, question, budget, *, selection=None, quote=""):
        candidates = ([selection] if selection else []) + self.ranked(
            question, selection=selection, quote=quote)
        parts, sources = [], {}
        for passage in candidates:
            if len(sources) >= 30:
                break
            tag = f"E{len(sources) + 1}"
            origin = "（用户手动选区）" if passage is selection else ""
            label = f"【{tag}】第 {passage.page + 1} 页{origin}\n"
            available = budget - len(label) - 2
            if available < 1:
                break
            if len(passage.text) > available:
                if parts:
                    continue
                if passage is selection:
                    # Its full text appears separately in the user's question.
                    passage = Passage(passage.page, "见问题引用选区"[:available], passage.rects)
                else:
                    passage = Passage(passage.page, passage.text[:available], passage.rects)
            segment = label + passage.text + "\n\n"
            parts.append(segment)
            sources[tag] = {"page": passage.page, "rects": passage.rects}
            budget -= len(segment)
        return "".join(parts), sources
