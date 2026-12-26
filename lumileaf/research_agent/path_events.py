"""Record actual entries into visible research steps, independently of UI layout."""
from .dependencies import dependencies


def supplement_evidence(review):
    """Older records put both newly indexed and reopened passages in new_refs."""
    reopened = list(dict.fromkeys(review.get("reopened_refs", ())))
    refs = review.get("added_refs", review.get("new_refs", ()))
    added = [n for n in dict.fromkeys(refs) if n not in reopened]
    # The IDs are authoritative. Old count-only records have no IDs to list.
    count = len(added) if "added_refs" in review or "new_refs" in review else review.get("added", 0)
    return added, reopened, count


def supplement_summary(review, *, identifiers=False):
    added, reopened, count = supplement_evidence(review)

    def part(label, total, refs):
        suffix = "（" + "、".join(f"E{n}" for n in refs) + "）" if identifiers and refs else ""
        return f"{label} {total} 段{suffix}"

    return " · ".join((part("新增", count, added), part("重读", len(reopened), reopened)))


def supplement_result(run, key, fallback):
    """Resolve historical trace text against the recorded pass, if available."""
    reviews = (run.get("workflow") or {}).get("reviews", [])
    number = key.removeprefix("extra-")
    if key.startswith("extra-") and number.isdigit() and 0 < int(number) <= len(reviews):
        review = reviews[int(number)-1]
        if "new_refs" in review or "added_refs" in review or "reopened_refs" in review:
            return supplement_summary(review, identifiers=True)
    return fallback


def enter_path(state, target, sources=None):
    # Only the coordinator enters steps. Progress snapshots and trace messages
    # (including concurrent worker messages) must never create transitions.
    if sources is None:
        sources = [state["path_step"]] if state.get("path_step") else []
    state.setdefault("path_transitions", []).append(dict(target=target, sources=list(sources)))
    state["path_step"] = "tasks" if target.startswith("task-") else target


def assessment_sources(state):
    """Join the outputs of this dispatch, not the last worker to finish."""
    previous = state.get("path_step", "")
    reviews = state.get("reviews", [])
    if state.get("batch"):
        return [f"task-{n}" for n in state["batch"]]
    if previous.startswith("extra-"):
        return [previous]
    if reviews and reviews[-1].get("spawned"):
        return [f"task-{reviews[-1]['spawned']}"]
    if previous.startswith("revise-"):
        prefix = f"revise-{len(reviews)}-"
        entries = [e for e in state.get("path_transitions", []) if e["target"].startswith(prefix)]
        parents = {p for e in entries for p in e["sources"]}
        return [e["target"] for e in entries if e["target"] not in parents]
    tasks = state["tasks"]
    graph = dependencies(tasks)
    dispatched = [i for i, task in enumerate(tasks) if task["status"] not in ("未执行", "受阻", "待执行")]
    parents = {p for i in dispatched for p in graph[i]}
    return [f"task-{i+1}" for i in dispatched if i not in parents]
