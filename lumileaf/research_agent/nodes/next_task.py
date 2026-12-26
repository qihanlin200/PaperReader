"""Skip reused batches without assuming topological order equals plan order."""
from ..dependencies import task_layers


def next_task(graph_state, *, state):
    tasks = state["tasks"]
    cursor = graph_state["cursor"]
    reached = False
    for layer in task_layers(tasks, batches=False):
        reached = reached or cursor in layer
        if reached and any(tasks[i]["status"] not in ("已完成", "已跳过") for i in layer):
            return {"cursor": layer[0], "route": "subtask"}
    return {"cursor": len(tasks), "route": "summarize"}
