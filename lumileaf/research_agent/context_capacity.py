"""Capacity is a provider constraint. Unknown profiles try the complete request first."""

from lumileaf.services.analysis import ModelContextLimitError


def byte_size(text):
    return len(text.encode("utf-8"))


def input_capacity(config):
    """Approximate token settings in bytes, reserving output and chat framing once."""
    def positive(*names):
        return next((config[k] for k in names if type(config.get(k)) is int and config[k] > 0), None)

    if not config:
        return None
    window = positive("context_window", "context_length", "max_context_tokens")
    cap = positive("max_input_tokens")
    if window:
        output = positive("max_output_tokens", "max_completion_tokens") or window // 8
        cap = min(cap or window, window - output)
    return max(0, cap - 32) * 3 if cap is not None else None


def reduced_room(body, current=None):
    """Only after the provider refused this particular request, before any output."""
    size = byte_size(body)
    return min(size, current if current is not None else size) // 2


def request_with_evidence(config, prepare, send, emit, *, suffix=''):
    """Build the metadata and its visible references together on every attempt."""
    capacity = input_capacity(config)
    room = None
    while True:
        system, prefix, body, view = prepare(room)
        fixed = byte_size(system) + byte_size(prefix) + byte_size(suffix)
        if capacity is not None and fixed + byte_size(body) > capacity:
            room = capacity - fixed
            emit("trace", "超过模型配置的输入容量 · 按原文边界重新组织材料")
            if room <= 0:
                raise ModelContextLimitError("研究要求和已有发现已超过模型输入空间。")
            continue
        if not view["visible"] and view["skipped"]:
            raise ModelContextLimitError("当前模型无法容纳所需原文，未将缺失的材料视为已读。")
        try:
            result = send(system, prefix + body + suffix)
        except ModelContextLimitError as exc:
            if not body or getattr(exc, "partial_output", False):
                raise
            room = reduced_room(body, room)
            emit("trace", "模型拒绝超长输入 · 按原文边界重新组织材料")
            continue
        view.update(evidence_bytes=byte_size(body), input_bytes=fixed + byte_size(body))
        return result, view
