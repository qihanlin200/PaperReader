"""Prepare bounded runs and route immutable events to their owning project."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from lumileaf.services.analysis import AnalysisStopped
from .catalog import is_catalog_question
from .conversation import recent_messages
from .mindmap import mindmap_request
from .memory import history_sources, project_leads, validate_history, versions
from .storage import content_id, ensure_session, format_history, identify_evidence, session_memory
from .policy import resolve, permitted_sources, PAPER_MCP, WEB_MCP
from .workflow import execute


def snapshot(sources, config, paper_search, web_search, engine, *, metadata_only=False):
    versions = []
    for source in sources:
        if metadata_only:
            # A directory listing doesn't read or establish a version of the body.
            version = None
        elif source["kind"] == "paper":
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


def prepare_run(space, sources, question, config, *, old=None, history=None,
                paper_search=False, web_search=False, engine="bing", policy=None, turn_policy=None,
                preferences="", force_research=False, defer_versions=False, capability_version=None):
    session_id = ensure_session(space)
    if old and (old.get("project_id", space["id"]) != space["id"]
                or old.get("session_id", "default") != session_id):
        raise ValueError("不能跨会话续跑研究")
    policy = resolve({} if policy is None else policy, space.get("research_policy", {}),
                     {} if turn_policy is None else turn_policy, old.get("policy", {}) if old else {})
    sources = permitted_sources(sources, policy)
    paper_search = paper_search and bool((PAPER_MCP | {"crossref"}).intersection(policy["tools"]))
    web_search = web_search and bool((WEB_MCP | {"web", "openapi"}).intersection(policy["tools"]))
    if old:
        force_research = old.get("force_research", False)
    material = mindmap_request(question)
    if material is not None:
        force_research = paper_search = web_search = False
    # A retry needs content hashes now to decide whether checkpoints are valid.
    # New desktop turns wait for a source-consuming route on the worker.
    deferred = defer_versions and not old and bool(sources)
    scope = snapshot(sources, config, paper_search, web_search, engine,
                     metadata_only=deferred or (not force_research and is_catalog_question(question)))
    if deferred:
        scope["deferred"] = True
    if force_research:
        scope["force_research"] = True
    epochs = space.get("source_epochs", {})
    if epochs:
        scope["epochs"] = {s["id"]: epochs[s["id"]] for s in sources if s["id"] in epochs}
    conversation, memory, bindings, leads = [], "", [], []
    if material:
        history = ""
    if history is None:
        runs = space.get("runs", [])
        end = next((i for i, item in enumerate(runs) if old and item["id"] == old["id"]), len(runs))
        memory = session_memory(space) if material is None else ""
        allowed = {s["id"] for s in sources}
        conversation = recent_messages(space, runs[:end], allowed, bindings=bindings,
                                       live=None if deferred else versions(scope),
                                       for_map=material == "", report_only=material == "" and "报告" in question)
        if material is None and sources and (force_research or not is_catalog_question(question)):
            leads = project_leads(space, runs[:end], allowed, question)
        history = format_history(memory, conversation)
    scope["history_sources"] = history_sources(bindings)
    scope["policy"] = content_id(policy)
    if capability_version:
        scope["capabilities"] = capability_version
    scope["context"] = content_id([session_id, history, preferences])
    plan = old.get("plan", "") if old else ""
    reuse = bool(old and old.get("question") == question and old.get("scope") == scope
                 and all(item["source_version_id"] for item in scope["sources"]))
    workflow = deepcopy(old.get("workflow")) if reuse else None
    workflow = workflow or {"phase": "规划", "tasks": []}
    for field in ("publication", "approval", "final_reviews", "draft", "mindmap", "review_feedback",
                  "withheld", "closing", "active_revisions", "path_transitions", "issue_ledger",
                  "draft_blocks", "solutions", "writing_view", "rewrite_article", "revision_history",
                  "stalled_reviews", "contract", "review_read", "revision_count"):
        workflow.pop(field, None)
    if workflow["tasks"]:
        workflow["phase"] = "执行"
        if workflow.get("pending_revision"):
            review = workflow["reviews"][-1]
            workflow["reviews"] = [dict(review, id="check-1", reused_from=old["id"])]
        else:
            workflow.pop("reviews", None)
        for field in ("quality", "delivery_view", "stop_reason"):
            workflow.pop(field, None)
        workflow.pop("path_step", None)
        for task in workflow["tasks"]:
            if task["status"] == "已完成":
                task["reused_from"] = old["id"]
            elif task["status"] != "已跳过":
                task["status"] = "待执行"
    run_id = uuid4().hex
    task_id = old.get("task_id", old["id"]) if old else run_id
    related = [r for r in space.get("runs", []) if r.get("task_id", r["id"]) == task_id]
    latest = related[-1] if related else old
    if latest and old and latest["id"] != old["id"]:
        raise ValueError("该任务已有后续运行，请从最新记录续跑")
    return dict(
        conversation=conversation, memory=memory, force_research=force_research,
        history_versions=bindings if deferred and any(bindings) else [], project_leads=leads,
        session_id=session_id, preferences=preferences, policy=policy, epoch=latest.get("epoch", 1)+1 if latest else 1,
        usage_before=deepcopy(((latest or {}).get("workflow") or {}).get("usage",
                              (latest or {}).get("usage_before", {}))),
        id=run_id, project_id=space["id"], task_id=task_id,
        scope=scope, workflow=workflow, question=question, plan=plan,
        query=f"{question}\n{plan}", history=history, sources=[item["id"] for item in sources],
        status="运行中", answer="", trace=[], parent=old["id"] if old else None,
        evidence=deepcopy(old["evidence"]) if reuse else [],
        scanned=old["scanned"] if reuse else 0, academic=paper_search or web_search,
        paper_search=paper_search, web_search=web_search, search_engine=engine,
        academic_done=bool(reuse and old.get("academic_done")),
    )


def execute_run(run, sources, config, key, theme, limit, emit, *, include_model_details=False):
    sequence = 0
    node_id = "plan"
    anchors = {}

    def freeze_versions():
        scope = run.get("scope", {})
        if not scope.get("deferred"):
            return
        limit.before_dispatch()
        allowed = permitted_sources(sources, run["policy"])
        scope["sources"] = snapshot(allowed, config, scope["paper_search"], scope["web_search"],
                                    scope["search_engine"])["sources"]
        scope.pop("deferred")
        validate_history(run)
        forward("source_versions", scope)

    def forward(kind, value):
        nonlocal sequence, node_id
        if kind == "trace_scope":
            node_id = value
            return
        # Only the local trace viewer opts into model messages. Exports remain metadata-only.
        if kind == "trace_model" and not include_model_details:
            return
        if kind == "workflow":
            run["workflow"], run["evidence"] = deepcopy(value)
            if run["workflow"].get("mode") in ("lookup", "research"):
                freeze_versions()
            identify_evidence(run)
            value = (run["workflow"], run["evidence"])
        elif kind in ("checkpoint", "academic"):
            run["evidence"] = deepcopy(value)
            identify_evidence(run)
            value = run["evidence"]
        sequence += 1
        if kind == "trace":
            anchors[node_id] = sequence
        emit("run_event", dict(project_id=run["project_id"], run_id=run["id"],
                               session_id=run.get("session_id"), task_id=run["task_id"], epoch=run.get("epoch", 1),
                               sequence=sequence, node_id=node_id, trace_sequence=anchors.get(node_id), kind=kind, value=deepcopy(value)))

    def current_scope():
        scope = run.get("scope")
        if not scope:
            return True
        allowed = permitted_sources(sources, run["policy"])
        latest = snapshot(allowed, config, scope["paper_search"], scope["web_search"], scope["search_engine"])
        return latest["sources"] == scope["sources"] and latest["model_config"] == scope["model_config"]

    if limit is not None:
        limit.current_scope = current_scope
    try:
        if run.get("history_versions") and (run.get("force_research") or not is_catalog_question(run["question"])):
            freeze_versions()
        result = execute(run, sources, config, key, theme, limit, forward)
    except AnalysisStopped:
        result = ("已停止" if limit.stop.is_set() else "达到时间上限"), ""
    forward("done", result)
