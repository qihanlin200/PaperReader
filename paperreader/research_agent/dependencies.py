"""Task numbers in plans are one-based. Internal indices are zero-based."""


def dependencies(tasks):
    """Preserve legacy parallel groups. Reject invalid edges, never guess independence."""
    if any("depends_on" in task for task in tasks):
        graph = []
        for i, task in enumerate(tasks):
            parents = task.get("depends_on")
            if not isinstance(parents, list) or any(type(p) is not int or not 1 <= p <= i for p in parents):
                return [list(range(n)) for n in range(len(tasks))]
            graph.append(list(dict.fromkeys(p - 1 for p in parents)))
        return graph
    layers = []
    for i, task in enumerate(tasks):
        if (i and task.get("parallel") is True and tasks[i-1].get("parallel") is True
                and len(layers[-1]) < 3):
            layers[-1].append(i)
        else:
            layers.append([i])
    return [layers[n-1] if n else [] for n, layer in enumerate(layers) for _ in layer]


def task_layers(tasks, *, batches=True):
    """Logical levels are independent of worker limits and legacy batch display."""
    graph = dependencies(tasks)
    remaining = set(range(len(tasks)))
    layers = []
    while remaining:
        ready = [i for i in sorted(remaining) if remaining.isdisjoint(graph[i])]
        if batches:
            layers.extend(ready[n:n+3] for n in range(0, len(ready), 3))
        else:
            layers.append(ready)
        remaining.difference_update(ready)
    return layers


def affected_tasks(tasks, target):
    affected = {target}
    for i, parents in enumerate(dependencies(tasks)):
        if affected.intersection(parents):
            affected.add(i)
    return sorted(affected)


def local_synthesis(tasks):
    """Find a trailing join over the same explicitly scoped local readings.

    Keep the analysis questions in dependency order. A separate read, source,
    worker prerequisite, or independent check must retain its own node.
    """
    split = next((i for i, t in enumerate(tasks) if t["role"] == "交叉分析"), len(tasks))
    if not split or any(t["role"] not in ("资料研究", "实验核查") for t in tasks[:split]):
        return []
    steps = []
    for i, task in enumerate(tasks[split:], split+1):
        parents = task["depends_on"]
        if (task["role"] != "交叉分析" or not parents or task["reads"] or task["external_query"]
                or task["query"] != task["question"][:350]
                or not task["documents"] or not all(tasks[n-1]["documents"] for n in parents)):
            return []
        inherited = {doc for n in parents for doc in tasks[n-1]["documents"]}
        if set(task["documents"]) != inherited:
            return []
        steps.append(dict(step=f"S{i-split}", inputs=[f"T{n}" if n <= split else f"S{n-split}" for n in parents],
                          question=task["question"], goals=list(task["goals"])))
    return steps


def refine_plan(tasks, entries):
    """Only relax explicitly nonessential edges on fresh, validated plans."""
    unique, numbers, seen, changes = [], {}, {}, []
    for number, (task, entry) in enumerate(zip(tasks, entries), 1):
        needs = entry.get("input_needs")
        parents = task["depends_on"]
        # Older models can return bare edges. Missing, ambiguous or malformed
        # explanations must never silently drop a prerequisite.
        if (isinstance(needs, list) and len(needs) == len(parents)
                and all(isinstance(n, dict) and type(n.get("task")) is int
                        and n.get("kind") in ("required", "order", "context")
                        and isinstance(n.get("output"), str) and n["output"].strip() for n in needs)
                and {n["task"] for n in needs} == set(parents)):
            by_parent = {n["task"]: n for n in needs}
            for p in parents:
                if by_parent[p]["kind"] != "required":
                    changes.append(f"移除非必要依赖 {p} → {number}")
            parents = [p for p in parents if by_parent[p]["kind"] == "required"]
            task["input_needs"] = {str(numbers[p]): by_parent[p]["output"][:160] for p in parents}
        task["depends_on"] = list(dict.fromkeys(numbers[p] for p in parents))
        signature = (task["role"], task["question"], task["query"], task["external_query"],
                     tuple(tuple(sorted(r.items())) for r in task.get("reads", [])),
                     task["web"], tuple(sorted(task["documents"])), tuple(task["depends_on"]),
                     tuple(sorted(task.get("input_needs", {}).items())))
        if signature in seen and entry.get("independent_check") is not True:
            existing = seen[signature]
            numbers[number] = existing
            original = unique[existing-1]
            original["goals"] = sorted(set(original["goals"] + task["goals"]))
            changes.append(f"合并重复任务 {number} 至 {existing}")
        else:
            unique.append(task)
            numbers[number] = len(unique)
            if entry.get("independent_check") is not True:
                seen[signature] = len(unique)
    return unique, changes
