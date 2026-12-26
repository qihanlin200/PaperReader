"""One evidence marker per reference. Only the program renders PDF locators."""
import re


_ID = r"[1-9][0-9]{0,8}"
CITATION = re.compile(rf"【E({_ID})】")
UNVERIFIED = "〔引用待验证〕"
MARKER_RULE = (
    "引用格式统一为【E数字】，数字只能取自本次原文区的编号。多个来源分别用括号连续标注。"
    "括号内只放编号，不带论文名、页码或说明。"
)
CITATION_RULE = MARKER_RULE + "需要标注页码时由程序按原文添加。"


def requests_pages(question):
    if re.search(r"(?:不用|不必|不需要|不要|无需|不要求|勿).{0,10}(?:页码|页号)|"
                 r"(?:without|no|omit|skip)\s+(?:pdf\s+)?page", question, re.I):
        return False
    return bool(re.search(r"页码|页号|标(?:明|注).{0,8}第几页|\bpage numbers?\b", question, re.I))


_LABEL = r"(?:PDF[ \t]*)?(?:p{1,2}\.?[ \t]*[0-9]+|第?[0-9]+[ \t]*页)"
_BEFORE_PAGE = re.compile(rf"[（(]?(?<![A-Za-z])({_LABEL})[ \t]*[）)]?[ \t]*$", re.I)
_AFTER_PAGE = re.compile(rf"[ \t]*[（(]?[ \t]*({_LABEL})[ \t]*[）)]?", re.I)
_RANGE = re.compile(r"[ \t]*[-–—~.][ \t]*(?:p{1,2}\.?[ \t]*)?[0-9]", re.I)
_BRACKET = re.compile(r"【[ \t]*[EeＥｅ][ \t]*[0-9０-９][^【】\r\n]*】")
_ASCII = re.compile(r"(?<![!\\A-Za-z0-9_\[\]])(?:\[[ \t]*[Ee][ \t]*[0-9][^\[\]\r\n]*\])+(?![\[(:])")
_FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})")
_INLINE_CODE = re.compile(r"(`+[^`\n]*`+)")
_WIDTH = str.maketrans("Ｅｅ０１２３４５６７８９．", "Ee0123456789.")
_HEAD = re.compile(rf"E[ \t]*({_ID})(?![0-9])", re.I)
_SIMPLE_GROUP = re.compile(rf"E{_ID}(?:[ \t]*[、，,;；][ \t]*E{_ID})+", re.I)
_NOTE = re.compile(r"(?:脚注|footnote|(?:依据|参见|详见|注[:：]).{1,120})", re.I)


def pdf_page(evidence, n):
    """Return a one-based PDF page, never a metadata-only locator."""
    if type(n) is not int or not 1 <= n <= len(evidence):
        return None
    row = evidence[n-1]
    page = row.get("page")
    if (row.get("kind") == "paper" and (row.get("level") or "原文") == "原文"
            and type(page) is int and page >= 0 and row.get("text", "").strip()):
        return page + 1
    return None


def _parse_item(item, evidence, visible, reread):
    """Parse a single bracket item, consuming every character including any qualifier."""
    head = _HEAD.match(item)
    if not head:
        return
    n = int(head[1])
    rest = item[head.end():]
    if not rest:
        return f"【E{n}】" if n in visible else None
    if rest[0] not in " \t，,、:：":
        return
    page = pdf_page(evidence, n)
    if page is None or (n not in visible and n not in reread):
        return
    rest = rest.lstrip(" \t，,、:：")
    # A title is redundant information, never a way to select a different ID.
    if not re.match(_LABEL, rest, re.I):
        fields = re.split(r"[,，]", rest, maxsplit=1)
        title = (evidence[n-1].get("title") or "").strip().casefold()
        alias = fields[0].strip().strip("《》").casefold()
        if not alias or len(fields) != 2 or alias not in (title, re.split("[:：]", title)[0].strip()):
            return
        rest = fields[1].strip()
    locator = re.match(_LABEL, rest, re.I)
    if not locator or re.search("[0-9]+", locator[0])[0] != str(page):
        return
    tail = rest[locator.end():].strip()
    if tail:
        # Keep a prose qualifier visible to the reviewer. No hidden extra locator.
        note = tail.lstrip(",， ").strip()
        if not _NOTE.fullmatch(note) or re.search(r"(?<![a-z])[EB][ \t]*[0-9]|[\[\]【】]|" + _LABEL, note, re.I):
            return
        tail = f"（{note}）"
    return f"p.{page}【E{n}】{tail}"


def _canonical_group(match, evidence, visible, reread):
    item = match[0][1:-1].strip().translate(_WIDTH)
    if _SIMPLE_GROUP.fullmatch(item):
        parts = re.split("[、，,;；]", item)
    else:
        parts = re.split("[;；]", item)
    parsed = [_parse_item(part.strip(), evidence, visible, reread) for part in parts]
    if not all(parsed):
        return UNVERIFIED
    result = "".join(parsed)
    if len(parts) == 1 and result.startswith("p."):
        # The model occasionally repeats the same locator inside and outside
        # the brackets. Keep the external one so it still has to match the PDF.
        before = match.string[max(0, match.start()-64):match.start()]
        if _BEFORE_PAGE.search(before) or _suffix(match.string, match.end()):
            result = result[result.index("【"):]
    return result


def _markers(text, transform, *, allow_ascii=True):
    """Keep ASCII array subscripts, Markdown links and code out of the citation parser."""
    text = _BRACKET.sub(transform, text)
    if "[" not in text:
        return text
    def convert(m):
        if not allow_ascii:
            return UNVERIFIED
        return _BRACKET.sub(transform, m[0].replace("[", "【").replace("]", "】"))

    lines, fence = [], ""
    for line in text.splitlines(keepends=True):
        marker = _FENCE.match(line)
        if marker:
            if not fence:
                fence = marker[1]
            elif marker[1].startswith(fence) and not line[marker.end():].strip():
                fence = ""
        if not fence and not marker and "[" in line:
            pieces = _INLINE_CODE.split(line)
            for i in range(0, len(pieces), 2):
                pieces[i] = _ASCII.sub(convert, pieces[i])
            line = "".join(pieces)
        lines.append(line)
    return "".join(lines)


def mask_unbound_markers(text):
    """Legacy branch IDs must never acquire a meaning in another branch's namespace."""
    return _markers(text, lambda m: m[0] if CITATION.fullmatch(m[0]) else UNVERIFIED, allow_ascii=False)


def _group_positions(text):
    # A verified multi-page list binds every reference in the group, not
    # just the first. Do not append more pages or bind its last page twice.
    return {ref.start() for group in _LEADING_PAGE.finditer(text)
            if len(re.findall("[0-9]+", group[1])) > 1
            for ref in CITATION.finditer(text, group.start(2), group.end(2))}


def _suffix(text, end):
    loc = _AFTER_PAGE.match(text, end)
    if loc and text.startswith("【E", loc.end()) and loc[0].strip() == loc[1]:
        return None  # The next marker owns that leading locator.
    return loc


def supply_pdf_pages(text, evidence, visible):
    """Attach a verified page to an existing marker, never invent or replace a citation."""
    grouped = _group_positions(text)

    def add_page(m):
        n = int(m[1])
        page = pdf_page(evidence, n)
        if n not in visible or page is None:
            return m[0]
        before = text[max(0, m.start() - 48):m.start()]
        if m.start() in grouped or _BEFORE_PAGE.search(before) or _suffix(text, m.end()):
            return m[0]
        separator = " " if before and before[-1].isascii() and before[-1].isalnum() else ""
        return f"{separator}p.{page}{m[0]}"

    return CITATION.sub(add_page, text)


_PAGE = rf"[pP]\.[ \t]*{_ID}"
_SPAN = rf"{_PAGE}(?:[ \t]*[–—~-][ \t]*(?:[pP]\.[ \t]*)?{_ID})?"
_LEADING_PAGE = re.compile(
    rf"(?<![A-Za-z])(?:[（(][ \t]*)?({_SPAN}(?:[ \t]*[、，,][ \t]*{_SPAN})*)(?:[ \t]*[）)])?"
    rf"((?:[ \t]*【E{_ID}】)+)")
_REF = r"【E[0-9]+】"
_LOCATOR = r"[pP]\.[ \t]*[0-9]+"
_WRAPPED = rf"(?:[（(][ \t]*{_LOCATOR}[ \t]*[）)]|{_LOCATOR})"
_PAGE_PAIR = rf"(?:{_REF}[ \t]*{_WRAPPED}|{_WRAPPED}[ \t]*{_REF})"
_PAIR_SEP = r"[ \t]*[、，,][ \t]*"
_LIST_ITEM = re.compile(rf"{_PAGE_PAIR}|[A-Za-z]?[0-9]+[ \t]*{_LOCATOR}")
# A bare E-number is only meaningful inside a list anchored by a complete
# bracketed citation and its own page. Catch lookalikes, but never promote them.
_ADJACENT_PAGES = re.compile(rf"{_PAGE_PAIR}(?:[ \t]*{_PAGE_PAIR}|{_PAIR_SEP}(?:{_LIST_ITEM.pattern}))+")
_PARENS = str.maketrans("", "", "()（）")
_PAGE_CONTINUATION = re.compile(
    rf"(?<=[0-9])[A-Za-z0-9_]|[ \t]*(?:【[EB]|{_LOCATOR}|[-–—~.][ \t]*(?:[0-9]|{_LOCATOR}))"
    rf"|{_PAIR_SEP}{_LOCATOR}")
_VERIFIED_FORMAT = re.compile(
    rf"(?:【E({_ID})】[ \t]*|E({_ID})[ \t]+)[pP]\.[ \t]*({_ID})"
    rf"|[pP]\.[ \t]*({_ID})[ \t]*【E({_ID})】")


def normalize_page_citations(text, evidence, visible, *, reread=()):
    """Move a matching PDF locator outside a citation, in the current call's namespace."""
    def original_page(n):
        return pdf_page(evidence, n) if n in visible or n in reread else None

    def check_locators(match):
        refs = [int(n) for n in re.findall(r"[0-9]+", match[2])]
        pages = set()
        for span in re.split("[、，,]", match[1]):
            ends = [int(p) for p in re.findall("[0-9]+", span)]
            # A range needs a passage for every page. Bound expansion by
            # the number of actual references, even for a very large end.
            if not 0 <= ends[-1] - ends[0] < len(refs):
                return UNVERIFIED
            pages.update(range(ends[0], ends[-1]+1))
        # One locator qualifies its adjacent citation. An explicit page list
        # qualifies the group, e.g. p.5、p.20【E1】【E2】.
        if len(pages) == 1:
            valid = original_page(refs[0]) in pages
        else:
            valid = {original_page(n) for n in refs} == pages
        return match[0] if valid else UNVERIFIED

    def pair_pages(match):
        # A plain citation can sit at either end of an otherwise fully
        # paginated run. Let check_locators check the leading pages in place.
        if match.string.startswith("【E", match.end()) and not re.search(_PAIR_SEP, match[0]):
            return match[0]
        # Disallow a partial match of a range, decimal, extra citation or longer ID.
        if _PAGE_CONTINUATION.match(match.string, match.end()):
            return UNVERIFIED
        # A word ending in p. cannot grant permission to expand a bare identifier.
        ambiguous = (match[0][0] in "pP" and match.start()
                     and re.match(r"[A-Za-z]", match.string[match.start()-1]))
        # Without punctuation, keep the direction set by the first pair.
        # Otherwise p.3【E7】p.4【E8】 could bind the second page to the first E.
        parts, end, leading = [], 0, None
        for item in _LIST_ITEM.finditer(match[0]):
            separator = match[0][end:item.start()]
            pair = _VERIFIED_FORMAT.fullmatch(item[0].translate(_PARENS).strip())
            if not pair or (ambiguous and pair[2]):
                return UNVERIFIED
            if end and not separator.strip() and leading != bool(pair[4]):
                return UNVERIFIED
            ref, page = int(pair[1] or pair[2] or pair[5]), int(pair[3] or pair[4])
            if (pair[2] and ref not in visible) or original_page(ref) != page:
                return UNVERIFIED
            parts.extend((separator, f"p.{page}【E{ref}】"))
            end, leading = item.end(), bool(pair[4])
        return "".join(parts)

    text = _markers(text, lambda m: _canonical_group(m, evidence, visible, reread))
    text = _ADJACENT_PAGES.sub(pair_pages, text)
    text = _LEADING_PAGE.sub(check_locators, text)
    grouped = _group_positions(text)

    def check_adjacent(m):
        page = str(original_page(int(m[1])))
        before = text[max(0, m.start()-64):m.start()]
        leading = _BEFORE_PAGE.search(before)
        if leading and m.start() not in grouped and re.search("[0-9]+", leading[1])[0] != page:
            return UNVERIFIED
        loc = _suffix(text, m.end())
        if not loc:
            return m[0]
        if re.search("[0-9]+", loc[1])[0] != page or _RANGE.match(text, loc.end()):
            return UNVERIFIED
        return m[0]

    return CITATION.sub(check_adjacent, text)
