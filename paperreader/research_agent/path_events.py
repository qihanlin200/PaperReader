"""Record actual entries into visible research steps, independently of UI layout."""
from .dependencies import dependencies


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
