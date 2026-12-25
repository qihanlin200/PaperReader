"""Bind a final review to the draft's citations and the available model input."""
import re

from paperreader.services.analysis import legacy_direct_limit
from paperreader.services.retrieval import query_terms, terms
from .delivery import purpose
from .evidence_context import citations, level
from .material_excerpts import excerpt_text, merged, select_spans
from .materials import render_passage
from .citation_format import CITATION
from .review_protocol import encode
from .revisions import open_issues


class ReviewSpaceError(ValueError):
    """A complete review cannot be dispatched without losing required material."""


def review_sources(state, evidence, cited):
    """Keep counterexamples and current repairs in every mode, including application."""
    protected = list(state.get("new_refs", []))
    protected.extend(n for n in state.get("delivery_view", {}).get("reread", []) if n in cited)
    protected.extend((state.get("review_read") or {}).get("refs", []))
    for entry in (*state.get("conflicts", []), *open_issues(state)):
        protected.extend(entry.get("refs", []))
    for question in state.get("questions", []):
        protected.extend(question.get("against", []))
    for claim in state.get("claims", []):
        if claim.get("support") == "冲突":
            protected.extend(claim.get("refs", []))
    refs = [*cited, *protected]
    if purpose(state) == "paper_review":
        for entry in (*state.get("questions", []), *state.get("claims", [])):
            refs.extend(entry.get("refs", []))
    order = [n for n in dict.fromkeys(refs) if type(n) is int and 1 <= n <= len(evidence)
             and level(evidence[n-1]) == "原文" and evidence[n-1].get("text", "").strip()]
    return order, set(protected)


def _input_size(config):
    """Estimate serialized prompt cost locally. Never probe a provider for its window."""
    def positive(*names):
        return next((config[k] for k in names if type(config.get(k)) is int and config[k] > 0), None)

    window = positive("context_window", "context_length", "max_context_tokens")
    cap = positive("max_input_tokens")
    if window:
        output = positive("max_output_tokens", "max_completion_tokens") or window // 8
        cap = min(cap or window, window - output)
    if cap is not None:
        # Estimate roughly three UTF-8 bytes per token. Leave room for chat framing.
        return (cap - 32) * 3, lambda s: len(s.encode("utf-8")), "estimated_bytes"
    # Older profiles carry no token counts. Reuse the full-text reader's input
    # estimate, reserving headroom for the answer instead of capping evidence.
    return legacy_direct_limit(config) * 7 // 8, len, "estimated_chars"


def _numbers(text):
    return {s.replace(",", "") for s in re.findall(r"\d+(?:,\d{3})*(?:\.\d+)?", text)}


def _anchors(n, item, blocks, saved):
    """Union intact passages for every use of E<n>, including the writer's excerpts."""
    spans = saved.get(n, [])
    if spans and not all(0 <= a < b <= len(item["text"]) for a, b in spans):
        spans = []
    numbers = _numbers(item["text"])
    writer_text = excerpt_text(item["text"], spans)
    spans = list(spans)
    for block in blocks:
        if n not in citations(block):
            continue
        claim = CITATION.sub("", block)
        tokens = query_terms(claim)
        # A page can contain a mechanism and a parameter table. Matching the
        # section title alone loses the actual values in the cited paragraph.
        required = numbers.intersection(_numbers(claim))

        def matches(candidate):
            text = excerpt_text(item["text"], candidate)
            if required:
                return required <= _numbers(text)
            return bool(tokens.intersection(terms(text)))

        match = select_spans(item, tokens, matches, minimum=True)
        if match:
            spans.extend(match)
        elif not writer_text or not required <= _numbers(writer_text):
            # There is no trustworthy excerpt for this use. Keep the entire source.
            return []
    return merged(spans)


def review_plan(state, evidence, order, protected, instruction, context, config, *, reduced=False):
    """Try whole originals first, then verbatim spans, then disjoint citation batches."""
    capacity, size, unit = _input_size(config or {})
    fixed = size(instruction) + size(encode(dict(context, evidence="")))
    room = capacity - fixed
    if room <= 0:
        raise ReviewSpaceError("草稿和验收要求已超出当前模型可用上下文。")

    def cost(body):
        # The evidence is a JSON string inside the actual request.
        return size(encode(body)[1:-1])

    whole = {n: render_passage(n, evidence[n-1], "原文") for n in order}
    full_cost = {n: cost(body) for n, body in whole.items()}
    total = sum(full_cost.values())
    if reduced:
        # Use the actual rejected batch. Reducing the combined size could
        # otherwise send the very same overlong request to the provider again.
        room = min(room, cost(context["evidence"]) * 2 // 3)
    info = dict(unit=unit, capacity=capacity, fixed=fixed, available=room, full=total)
    if total <= room:
        return [(order, "".join(whole.values()), [])], info

    saved = {row["ref"]: row["spans"] for row in state.get("delivery_view", {}).get("excerpts", [])}
    short, excerpts, costs = dict(whole), {}, dict(full_cost)
    for n in order:
        if n in protected:
            continue
        row = evidence[n-1]
        spans = _anchors(n, row, state["draft_blocks"], saved)
        if spans:
            body = render_passage(n, row, "原文", spans)
            amount = cost(body)
            if amount < costs[n]:
                short[n], excerpts[n], costs[n] = body, spans, amount

    groups = [order]
    if sum(costs.values()) > room:
        # All preceding requests use the same immutable draft. Reserve space for
        # the largest possible acknowledgement list on the final request.
        room -= size(encode({"prechecked": [f"E{n}" for n in order]}))
        # Check disputes and return-to-source evidence together in the final request.
        groups = [[n for n in order if n in protected]]
        remaining = [room - sum(costs[n] for n in groups[0])]
        if remaining[0] < 0:
            raise ReviewSpaceError("反例或补读原文无法在同一终审请求中完整核对。")
        for n in sorted((n for n in order if n not in protected), key=costs.get, reverse=True):
            if costs[n] > room:
                raise ReviewSpaceError(f"E{n} 的原文无法在当前模型上下文内安全节选。")
            index = next((i for i, space in enumerate(remaining) if costs[n] <= space), len(groups))
            if index == len(groups):
                groups.append([])
                remaining.append(room)
            groups[index].append(n)
            remaining[index] -= costs[n]
        groups.reverse()
    batches = []
    for group in groups:
        refs = [n for n in order if n in group]
        spare = room - sum(costs[n] for n in refs)
        parts, selected = [], []
        for n in refs:
            extra = full_cost[n] - costs[n]
            if extra <= spare:
                spare -= extra
                parts.append(whole[n])
            else:
                parts.append(short[n])
                selected.append(dict(ref=n, spans=excerpts[n]))
        batches.append((refs, "".join(parts), selected))
    return batches, info
