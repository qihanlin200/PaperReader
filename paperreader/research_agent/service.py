"""Prepare bounded runs and route immutable events to their owning project."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from .storage import content_id, identify_evidence
from .workflow import execute


def snapshot(sources, config, paper_search, web_search, engine):
    versions = []
    for source in sources:
        if source["kind"] == "paper":
            digest = sha256()
            try:
                with Path(source["path"]).open("rb") as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(block)
                version = digest.hexdigest()
            except OSError:
                version = None
        else:
            version = content_id(source.get("text", ""))
        versions.append(dict(source_id=source["id"], source_version_id=version))
    return dict(sources=versions, paper_search=paper_search, web_search=web_search,
                search_engine=engine, model_config=content_id(config))


def prepare_run(space, sources, question, config, *, old=None, history="",
                paper_search=False, web_search=False, engine="bing"):
    scope = snapshot(sources, config, paper_search, web_search, engine)
    plan = old.get("plan", "") if old else ""
    reuse = bool(old and old.get("scope") == scope
                 and all(item["source_version_id"] for item in scope["sources"]))
    workflow = deepcopy(old.get("workflow")) if reuse else None
    workflow = workflow or {"phase": "规划", "tasks": []}
    if workflow["tasks"]:
        workflow["phase"] = "执行"
    run_id = uuid4().hex
    return dict(
        id=run_id, project_id=space["id"], task_id=old.get("task_id", old["id"]) if old else run_id,
        scope=scope, workflow=workflow, question=question, plan=plan,
        query=f"{question}\n{plan}", history=history, sources=[item["id"] for item in sources],
        status="运行中", answer="", trace=[], parent=old["id"] if old else None,
        evidence=deepcopy(old["evidence"]) if reuse else [],
        scanned=old["scanned"] if reuse else 0, academic=paper_search or web_search,
        paper_search=paper_search, web_search=web_search, search_engine=engine,
        academic_done=bool(reuse and old.get("academic_done")),
    )


def execute_run(run, sources, config, key, theme, limit, emit):
    sequence = 0

    def forward(kind, value):
        nonlocal sequence
        # Store diagnostics as metadata. Prompt and response bodies stay out of records.
        if kind == "trace_model":
            return
        if kind == "workflow":
            run["workflow"], run["evidence"] = deepcopy(value)
            identify_evidence(run)
            value = (run["workflow"], run["evidence"])
        elif kind in ("checkpoint", "academic"):
            run["evidence"] = deepcopy(value)
            identify_evidence(run)
            value = run["evidence"]
        sequence += 1
        emit("run_event", dict(project_id=run["project_id"], run_id=run["id"],
                               sequence=sequence, kind=kind, value=deepcopy(value)))

    result = execute(run, sources, config, key, theme, limit, forward)
    forward("done", result)
