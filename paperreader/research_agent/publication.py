"""Validate reviewer decisions against immutable blocks and visible primary sources."""
import re

from .evidence_context import citations, evidence_number
from .local_tools import request_calculation
from .citation_format import CITATION, UNVERIFIED


class ReviewFormatError(ValueError):
    """Metadata can be corrected without rewriting the answer."""


class ConflictFormatError(ReviewFormatError):
    """Only the conflict decisions may be repaired."""


class GoalMappingError(ReviewFormatError):
    def __init__(self, goal, message):
        super().__init__(message)
        self.goal = goal


def block_number(value):
    """Decode only in a paragraph field. Never coerce evidence or issue IDs."""
    if type(value) is int:
        return value if value > 0 else None
    if isinstance(value, str):
        match = re.fullmatch(r"B?([1-9][0-9]{0,8})", value.strip())
        if match:
            return int(match[1])
    return None


def block_ids(values, count):
    if not isinstance(values, list):
        raise ReviewFormatError("缺少段落编号列表。")
    numbers = [block_number(v) for v in values]
    if any(n is None or n > count for n in numbers) or len(set(numbers)) != len(numbers):
        raise ReviewFormatError(f"段落编号应在 1 至 {count} 之间，且不得重复。")
    return numbers


def normalize_check_blocks(result, count):
    """Canonicalize explicit block fields only. Never infer which blocks answer a goal."""
    checks = result.get("checks")
    if not isinstance(checks, list):
        return result
    fixed = []
    for check in checks:
        if not isinstance(check, dict) or "blocks" not in check or "refs" in check:
            fixed.append(check)
            continue
        values = check["blocks"]
        if isinstance(values, str) or type(values) is int:
            values = [values]
        if not isinstance(values, list) or not values:
            fixed.append(check)
            continue
        try:
            numbers = block_ids(values, count)
        except ReviewFormatError:
            return result
        fixed.append(dict(check, blocks=[f"B{n}" for n in numbers]))
    return dict(result, checks=fixed) if fixed != checks else result


def normalize_partition(result, blocks, originals):
    """Some legacy reviewers returned a complete block partition in numeric refs.
    Never guess from one ambiguous goal or reinterpret an explicit E identifier.
    """
    checks = result.get("checks")
    if (result.get("verdict") != "PASS" or result.get("covers_request") is not True
            or not isinstance(checks, list) or len(checks) < 2
            or any(not isinstance(c, dict) or "blocks" in c or c.get("status") != "met"
                   or not isinstance(c.get("refs"), list) or not c["refs"] for c in checks)):
        return result
    ids = [n for c in checks for n in c["refs"]]
    order = list(range(1, len(blocks)+1))
    approved = result.get("approved_blocks")
    if (any(type(n) is not int for n in ids) or sorted(ids) != order
            or approved != order or any(type(n) is not int for n in approved) or set(ids) <= originals
            or any(not citations("\n".join(blocks[n-1] for n in c["refs"])) for c in checks)):
        return result
    return dict(result, checks=[dict(goal=c.get("goal"), status="met",
                                     blocks=[f"B{n}" for n in c["refs"]]) for c in checks])


def _resolved_conflicts(result, conflicts, approved, refs, originals):
    # The local conflict ledger determines whether there is anything to close.
    # A reviewer may repeat a resolved editing issue (I…) in this optional field.
    if not conflicts:
        return {}
    decisions = result.get("resolutions", [])
    if not isinstance(decisions, list):
        raise ReviewFormatError("冲突核验记录格式错误。")
    known = {c["id"]: c for c in conflicts if isinstance(c, dict) and c.get("id")}
    closed = {}
    for item in decisions:
        key = item.get("id") if isinstance(item, dict) else None
        if not isinstance(key, str) or key not in known or key in closed:
            raise ReviewFormatError("冲突编号重复或不存在。")
        reason = item.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ReviewFormatError(f"{key} 缺少核销理由。")
        ids = block_ids(item.get("blocks"), len(refs))
        related = set(known[key]["refs"])
        cited = {n for i in ids for n in refs[i]}
        if not ids or not set(ids) <= approved or any(not related.intersection(refs[i]) for i in ids):
            raise ReviewFormatError(f"{key} 未关联引用对应证据的获准段落。")
        if not related <= originals or not cited <= originals:
            raise ValueError(f"{key} 仍有未回读的争议证据。")
        closed[key] = dict(blocks=ids, reason=reason.strip()[:400], refs=sorted(related & cited))
    return closed


def invalid_citation_blocks(blocks, originals):
    """Use the same rules before semantic review and at the publication boundary."""
    return {i for i, block in enumerate(blocks, 1)
            if not set(citations(block)) <= originals or UNVERIFIED in block
            or re.search(r"【[EB][^】]*】", CITATION.sub("", block))}


def release(result, goals, blocks, originals, conflicts, *, application=False, request=""):
    """Return the exact text and goal checks allowed to cross the publication boundary."""
    verdict, entries = result.get("verdict"), result.get("checks")
    if verdict not in ("PASS", "LIMITED") or not isinstance(entries, list):
        raise ReviewFormatError("独立审查没有返回有效的发布决定和逐项核验记录。")
    full = verdict == "PASS"
    issues = result.get("issues", [])
    if not isinstance(issues, list) or any(
            not isinstance(i, dict) or not isinstance(i.get("reason"), str) or not i["reason"].strip()
            for i in issues):
        raise ValueError("审查意见无法定位，需重新核对。")
    if full and (result.get("covers_request") is not True or issues):
        raise ValueError("草稿未覆盖全部验收目标或仍有未解决的问题。")
    required = {g["id"]: g.get("kind") for g in goals}
    refs = {i: citations(text) for i, text in enumerate(blocks, 1)}
    mapped = any(isinstance(c, dict) and "blocks" in c for c in entries)
    approved = set(refs) if full else set(block_ids(result.get("approved_blocks"), len(blocks)))
    if full and result.get("approved_blocks"):
        declared = block_ids(result["approved_blocks"], len(blocks))
        if set(declared) != approved:
            raise ValueError("全文通过与指定的获准段落范围不一致。")
    invalid = approved & invalid_citation_blocks(blocks, originals)
    try:
        closed = _resolved_conflicts(result, conflicts or [], approved, refs, originals)
    except ReviewFormatError as exc:
        raise ConflictFormatError(str(exc)) from exc
    pending = [c for c in conflicts or [] if not isinstance(c, dict) or c.get("id") not in closed]
    if pending and full and "resolutions" not in result:
        raise ConflictFormatError("缺少历史冲突的逐项核验记录。")
    disputed = {n for c in pending if isinstance(c, dict) for n in c["refs"]}
    blocked = invalid | {i for i in approved if disputed.intersection(refs[i])}
    # A PASS is not blanket permission to splice the draft into a new answer.
    # Only explicitly standalone, cited paragraphs may survive a local failure.
    limited = not full or bool(blocked or pending)
    if limited:
        if full:
            if not mapped or not result.get("independent_blocks"):
                raise ValueError("仍有相互冲突的证据。" if pending else "正文含未核验引用，缺少独立交付段落。")
            approved = set(block_ids(result["independent_blocks"], len(blocks)))
        approved = {i for i in approved - blocked if refs[i]}
        if not approved:
            raise ValueError("没有可独立交付且引用有效的段落。")
        if any(not set(d["blocks"]) <= approved for d in closed.values()):
            raise ValueError("核销依据未包含在限定交付段落中。")

    checked = {}
    for item in entries:
        n = item.get("goal") if isinstance(item, dict) else None
        if type(n) is not int or n not in required or n in checked:
            raise ReviewFormatError("审查记录中的目标编号重复或不在计划内。")
        status = item.get("status")
        if status not in ("met", "missing"):
            raise ReviewFormatError(f"目标 {n} 的核验状态无效。")
        if status == "met" and required[n] == "execution":
            raise ValueError(f"目标 {n} 缺少实际运行记录。")
        if status == "missing" and (full or item.get("refs") or item.get("blocks")):
            raise ValueError(f"目标 {n} 的核验状态与引用不符。")
        if mapped:
            try:
                ids = block_ids(item.get("blocks", []), len(blocks))
            except ReviewFormatError as exc:
                raise GoalMappingError(n, f"目标 {n} 的{exc}") from exc
            if status == "met" and not ids:
                raise GoalMappingError(n, f"目标 {n} 缺少对应段落。")
            selected = [i for i in ids if i in approved]
            numbers = list(dict.fromkeys(ref for i in selected for ref in refs[i]))
            if limited and len(selected) < len(ids):
                status = "partial" if numbers else "missing"
        else:
            # Legacy checks explicitly identified evidence rather than blocks.
            raw = item.get("refs")
            if not isinstance(raw, list):
                raise ReviewFormatError(f"目标 {n} 缺少引用列表。")
            numbers = [evidence_number(r) for r in raw]
            if any(type(r) is not int or r not in originals for r in numbers):
                raise ReviewFormatError(f"目标 {n} 的引用编号无效，或引用未能回读的原文。")
        if required[n] == "followup" and status == "met" and not mapped:
            raise ReviewFormatError(f"新增问题 {n} 必须定位到答案段落。")
        # A reviewed design can refer to a worked example in its own paragraphs.
        # Paper claims and the report as a whole still need verified sources.
        design = application and mapped and not limited and required[n] == "implementation"
        calculation = None
        if status == "met" and not numbers and required[n] != "followup" and not design:
            if application and mapped and not limited and request:
                goal = next(g for g in goals if g["id"] == n)
                calculation = request_calculation(request, goal, (blocks[i-1] for i in selected))
            if not calculation:
                raise GoalMappingError(n, f"目标 {n} 缺少原文依据。")
        checked[n] = dict(status={"met": "已满足", "partial": "部分满足", "missing": "缺证"}[status], refs=numbers)
        if calculation:
            checked[n]["request_calculations"] = calculation
        if mapped:
            checked[n]["blocks"] = [f"B{i}" for i in selected]
    if set(checked) != set(required):
        raise ReviewFormatError("审查遗漏了部分验收目标。")
    text = "\n\n".join(blocks[i-1] for i in sorted(approved))
    cited = set(citations(text))
    accepted = {r for check in checked.values() for r in check["refs"]}
    if not cited or not cited <= originals:
        raise ValueError("审查没有确认可用的原文依据。")
    if not accepted or not accepted <= cited or ((limited or not mapped) and cited != accepted):
        raise ReviewFormatError("目标所关联的依据与交付段落不符。")
    return dict(text=text, checked=checked, closed=closed, approved=sorted(approved),
                excluded=sorted(blocked), verdict="LIMITED" if limited else "PASS")
