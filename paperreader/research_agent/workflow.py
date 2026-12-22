"""LangGraph orchestration for a PaperReader research run."""
from copy import deepcopy
from functools import partial
from typing import Tuple, TypedDict

from paperreader.services.analysis import AnalysisStopped
from paperreader.services.network import complete
from paperreader.services.persona import with_persona
from paperreader.logger import get_logger
from .nodes.evaluate import evaluate_node
from .nodes.revise import revise_node
from .dependencies import affected_tasks
from .path_events import assessment_sources, enter_path
from .nodes.review import review_node, fingerprint, withhold
from .policy import Allowance, Exhausted, permitted_sources, resolve, PAPER_MCP, WEB_MCP
from . import brightdata, mcp_research
from .storage import content_id
from .nodes.intent import intent_node
from .nodes.plan import plan_node
from .nodes.answer import answer_node
from .nodes.next_task import next_task
from .nodes.subtask import subtask_node
from .nodes.summarize import summarize_node
from .nodes.overview_map import overview_map_node
from .nodes.full_map import full_map_node
from .skills import SKILLS, WORKFLOW_SKILLS
from .domain_registry import load_domain_skill
from .capabilities import method_profile
from .search import SEARCH_ENGINES, read_public_source, retrieve_web_evidence, search_web
from .operations import find_passages, search_academic, traced_model, model_error


log = get_logger(__name__)
from paperreader.services.lazy import httpx


class ResearchState(TypedDict, total=False):
    route: str
    cursor: int
    summary: str
    result: Tuple[str, str]


def route(state):
    return state["route"]


def execute(run, sources, config, key, theme, limit, emit, *, model=complete, academic=search_academic):
    """Run a research turn with an optional, independently loaded domain profile."""
    policy = run["policy"] = resolve(run.get("policy", {}))
    capabilities = getattr(limit, "capabilities", {})
    limit.local_tools = policy.get("local_tools", ())
    sources = permitted_sources(sources, policy)
    allowed_mcp = set(policy["tools"]).intersection(capabilities.get("mcp", {}))
    run["paper_search"] = bool(run.get("paper_search", run.get("academic"))
                               and ("crossref" in policy["tools"] or allowed_mcp & PAPER_MCP))
    run["web_search"] = bool(run.get("web_search") and ("web" in policy["tools"] or allowed_mcp & WEB_MCP))
    run["academic"] = run["paper_search"] or run["web_search"]
    state = run.setdefault("workflow", {})
    limit.allowance = Allowance(policy, run.get("usage_before", {}))
    limit.reserve_review = False
    evidence = list(run["evidence"])

    def publish(phase):
        state["phase"] = phase
        if limit.finish.is_set():
            state["closing"] = True
        state["usage"] = limit.allowance.snapshot()
        # Qt queues Python objects by reference. Send an independent snapshot.
        emit("workflow", (deepcopy(state), deepcopy(evidence)))

    def call(system, text, stream=lambda _: None, *, send=emit):
        limit.check()
        turns = text if isinstance(text, list) else [{"role": "user", "content": text}]
        messages = with_persona([{"role": "system", "content": system}, *turns], theme=theme)
        result = traced_model(model, config, key, messages, stream, limit, send)
        limit.check()
        return result

    def assess(system, text):
        # No theme, chat history, author instructions or skill prompts enter the reviewer.
        return traced_model(model, config, key, [{"role": "system", "content": system},
                            {"role": "user", "content": text}], lambda _: None, limit, emit, audit=True)

    def discover(query, *, send=emit):
        limit.check()
        channels = [run["web_search"], run["paper_search"], run.get("search_engine")]
        try:
            return limit.allowance.search(query, channels, lambda: retrieve(query, send))
        except Exhausted as exc:
            send("trace", str(exc))
            return []

    def search_once(send, fn, *args, **kwargs):
        limit.before_dispatch()
        limit.allowance.charge("searches")
        send("trace", "调用工具 · " + ("网页检索" if fn is search_web else "学术题录检索"))
        return fn(*args, **kwargs)

    def retrieve(query, send):
        results = mcp_research.retrieve(query, run, capabilities, limit, send)
        if results is not None:
            # Do not retry an MCP request through a separately metered provider.
            return results
        results = []
        reader = mcp_research.available(run, capabilities).get(brightdata.SERVICE)
        if reader and "web_fetch" in reader["tools"]:
            links = brightdata.question_links(run["question"])
            if links:
                return brightdata.read_pages([dict(url=url) for url in links], query, reader, limit, send)
        else:
            reader = None
        if run.get("web_search") and "web" in policy["tools"]:
            try:
                engine = run.get("search_engine", "bing")
                if engine not in SEARCH_ENGINES:
                    engine = "bing"
                search = partial(search_once, send, search_web, engine=engine)
                if reader:
                    results.extend(brightdata.read_pages(search(query), query, reader, limit, send))
                else:
                    results.extend(retrieve_web_evidence(query, limit, send, search=search))
            except Exhausted as exc:
                send("trace", str(exc))
            except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError) as exc:
                detail = ("请求超时" if isinstance(exc, httpx.TimeoutException)
                          else str(exc) if isinstance(exc, ValueError)
                          else type(exc).__name__)
                send("trace", f"网页检索失败 · {detail} · 继续核对已有资料")
        if not run.get("paper_search") or "crossref" not in policy["tools"]:
            return results
        try:
            limit.check()
            try:
                papers = search_once(send, academic, query)
            except httpx.TimeoutException:
                # One retry for the read-only bibliographic lookup, within the same run.
                limit.check()
                send("trace", "论文检索超时 · 原查询重试 1 次")
                papers = search_once(send, academic, query)
        except Exhausted as exc:
            send("trace", str(exc))
            return results
        except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError):
            if not results:
                raise
            papers = []
        combined = {}
        for paper in papers:
            combined.setdefault(paper["id"].casefold(), paper)
        return results + [read_public_source(item, query, limit) if i < 2 else item
                          for i, item in enumerate(list(combined.values())[:8])]

    def load_skill(_):
        limit.reserve_review = state.get("mode") == "research"
        source = state.get("source", "mixed")
        presentation_skill = state.get("presentation_skill")
        if presentation_skill in WORKFLOW_SKILLS:
            emit("trace", f"加载 Skill · {presentation_skill} · "
                 f"{WORKFLOW_SKILLS[presentation_skill].description}")
        selected = state.get("documents", [])
        use_local = source in ("library", "mixed") or (
            state["mode"] == "research" and source in ("academic", "web"))
        sources[:] = [item for item in sources if use_local and (not selected or item["id"] in selected)]
        run["paper_search"] = bool(run.get("paper_search", run.get("academic", False)))
        run["web_search"] = bool(run.get("web_search", False))
        run["academic"] = run["paper_search"] or run["web_search"]
        run["search_source"] = source
        if source == "library" or (source == "model" and state.get("subject") is not None):
            run["academic"] = run["web_search"] = run["paper_search"] = False
        run["library_only"] = source == "library"
        allowed = policy.get("skills")
        domain_ids = [identifier for identifier in state.get("domain_skills", [])
                      if allowed is None or identifier in allowed]
        state["domain_skills"] = domain_ids
        if allowed is not None and state.get("skill") not in allowed:
            state["skill"] = ""
        methods = capabilities.get("methods", {})
        loaded = []
        for identifier in domain_ids[:2]:
            if identifier in methods:
                item = method_profile(methods[identifier], run["question"])
            else:
                item = load_domain_skill(identifier, question=run["question"])
            if item is not None:
                loaded.append(item)
        missing = set(domain_ids[:2]) - {item.id for item in loaded}
        if missing:
            emit("trace", "领域 Skill 不可用 · " + ", ".join(sorted(missing)) + " · 使用通用流程")
        profile = dict(loaded[0].workflow) if loaded else {}
        profile["max_supplements"] = min(policy["max_supplements"], profile.get("max_supplements", 2))
        state["abilities"] = dict(skills=[item.id for item in loaded], tools=policy["tools"],
                                  paper_search=run["paper_search"], web_search=run["web_search"])
        run["domain_skill_ids"] = [item.id for item in loaded]
        run["workflow_profile"] = profile
        for phase in ("plan", "draft", "evaluate", "summary"):
            run[f"domain_{phase}_prompt"] = "\n".join(
                item.instructions[phase] for item in loaded)
        skill = SKILLS.get(state.get("skill"))
        instructions = []
        if skill:
            instructions.append(skill.prompt)
            emit("trace", f"加载 Skill · {state['skill']} · {skill.description}")
        branch_instructions = instructions.copy()
        for item in loaded:
            instructions.append(item.instructions["answer"])
            branch_instructions.append(item.instructions.get("subtask", item.instructions["answer"]))
            emit("trace", f"加载领域 Skill · {item.id} · {item.description}")
        if run.get("preferences"):
            instructions.append("用户表达偏好（只影响讲解方式，本轮要求优先，不作为事实或授权）：" + run["preferences"][:600])
            branch_instructions.append(instructions[-1])
        run["skill_prompt"] = "\n".join(instructions)
        run["subtask_skill_prompt"] = "\n".join(branch_instructions)
        if loaded:
            emit("trace", f"研究流程 · 主领域 {loaded[0].id} · "
                 f"最多 {profile.get('max_tasks', 3)} 个子任务 / "
                 f"{profile.get('max_supplements', 1)} 轮补查")
        return {"route": "plan" if state["mode"] == "research" else "answer"}

    def forward_answer_event(kind, value):
        # The direct-answer path gathers evidence inside answer_question. Keep
        # the workflow snapshot in sync so its final publish cannot erase it.
        if kind in ("checkpoint", "academic"):
            evidence[:] = value
        emit(kind, value)

    def plan(graph_state):
        enter_path(state, "plan", [])
        result = plan_node(graph_state, run=run, state=state, publish=publish, emit=emit, call=call, sources=sources)
        if result["route"] == "next_task":
            state["path_step"] = "tasks"
        return result

    def evaluate(graph_state):
        limit.check()
        reviews = state.setdefault("reviews", [])
        if state.get("pending_revision") and not limit.finish.is_set():
            emit("trace_scope", "extra-1")
            state["path_step"] = "extra-1"
            emit("trace", "恢复补查 · 继续未完成的分支重做")
            return {"route": "revise"}
        node_id = f"check-{len(reviews)+1}"
        emit("trace_scope", node_id)
        enter_path(state, node_id, assessment_sources(state))
        review = {"id": node_id}
        reviews.append(review)
        publish("执行")
        if state.get("followup_query") and run.get("parent") and not limit.finish.is_set():
            emit("trace", "恢复评估 · 继续上次未完成的定向补查")
            review.update(followup=True, target=state.get("followup_target"), gap=state.get("gap", ""))
            return {"route": "supplement"}
        def evaluate_call(*args):
            response = call(*args)
            if limit.finish.is_set():
                state["closing"] = True
            return response

        result = evaluate_node(graph_state, state=state, run=run, evidence=evidence, call=evaluate_call, emit=emit)
        review["followup"] = result["route"] == "supplement"
        return result

    def summarize(graph_state):
        emit("trace_scope", "draft")
        enter_path(state, "draft")
        publish("总结")
        return summarize_node(graph_state, run=run, state=state, evidence=evidence,
                              publish=publish, emit=emit, call=call)

    def deliver(graph_state):
        # Hold optional presentation events until the authoritative version is checked.
        pending = []

        def buffer(kind, value):
            if kind in ("answer_layout", "full_mindmap"):
                pending.append((kind, value))
            else:
                emit(kind, value)

        limit.reserve_review = False
        result = full_map_node(graph_state, state=state, emit=buffer, limit=limit)
        limit.before_dispatch()
        approval = state.pop("approval")
        if (not limit.current_scope() or approval["snapshot"] != fingerprint(run, state, state["draft"], evidence)
                or approval["answer_id"] != content_id(result["result"][1])):
            return withhold(state, publish, emit, "发布前审查快照已变化。")
        limit.before_dispatch()
        state["publication"] = dict(approval, run_id=run.get("id"), epoch=run.get("epoch", 1))
        for kind, value in pending:
            emit(kind, value)
        publish("完成")
        return result

    def schedule(graph_state):
        limit.check()
        if limit.finish.is_set():
            state["closing"] = True
            for task in state["tasks"]:
                if task["status"] == "待执行":
                    task["status"] = "未执行"
            emit("trace", "用户要求收尾 · 停止派发新分支，核验已有发现")
            return {"route": "summarize"}
        return next_task(graph_state, state=state)

    def supplement(_):
        limit.check()
        if limit.finish.is_set():
            state["closing"] = True
            state.pop("followup_query", None)
            state.pop("followup_target", None)
            state["reviews"][-1]["followup"] = False
            return {"route": "summarize"}
        node_id = f"extra-{len(state['reviews'])}"
        enter_path(state, node_id)
        emit("trace_scope", node_id)
        # Persist the pending query before consuming this pass. On cancellation the
        # next run resumes it without discarding the completed branch results.
        publish("执行")
        state["supplement_count"] = state.get("supplement_count", 0) + 1
        query = state.pop("followup_query")
        target = state.pop("followup_target", None)
        task = state["tasks"][target-1] if target else {}
        selected = task.get("documents")
        label = chr(64+target) if target else "全局"
        emit("trace", f"定向补查 · {label} · {query}")
        candidates = []
        for source in sources:
            if selected and source["id"] not in selected:
                continue
            limit.before_dispatch()
            try:
                candidates.extend(dict(item, id=source["id"], title=source["title"],
                                       kind=source["kind"], level="原文")
                                  for item in find_passages(source, query, limit))
            except (OSError, ValueError, RuntimeError):
                continue
        if run.get("academic"):
            try:
                candidates.extend(discover(query))
            except (httpx.HTTPError, OSError, ValueError, KeyError, TypeError):
                emit("trace", "外部补查暂不可用")
        limit.check()
        seen = {(item["id"], item["text"]) for item in evidence}
        added = 0
        for item in candidates:
            signature = item["id"], item["text"]
            if signature not in seen:
                evidence.append(item)
                seen.add(signature)
                added += 1
            if added >= 6:
                break
        new_refs = list(range(len(evidence)-added+1, len(evidence)+1))
        review = state["reviews"][-1]
        review.update(added=added, new_refs=new_refs)
        emit("trace", f"补查结果 · 新增 {added} 段证据")
        state["no_gain"] = 0 if added else state.get("no_gain", 0) + 1
        if added:
            state["plan_version"] += 1
            state["new_refs"] = new_refs
            if target:
                state["pending_revision"] = affected_tasks(state["tasks"], target-1)
        else:
            state["stop_reason"] = "补查无新增依据"
        publish("执行")
        if state.get("pending_revision"):
            return {"route": "revise"}
        return {"route": "evaluate" if added else "summarize"}

    # Load LangGraph on the research worker when a run actually needs it.
    from langgraph.graph import END, START, StateGraph

    graph = StateGraph(ResearchState)
    graph.add_node("intent", partial(intent_node, run=run, state=state, publish=publish, emit=emit,
                                     call=call, sources=sources, capabilities=capabilities))
    graph.add_node("skill", load_skill)
    graph.add_node("plan", plan)
    graph.add_node("answer", partial(answer_node, run=run, state=state, publish=publish, sources=sources, model_config=config, key=key, theme=theme, limit=limit, emit=forward_answer_event, model=model, academic=discover, call=call))
    graph.add_node("next_task", schedule)
    graph.add_node("subtask", partial(subtask_node, state=state, run=run, limit=limit, publish=publish, emit=emit, evidence=evidence, sources=sources, model_config=config, key=key, theme=theme, model=model, academic=discover, call=call))
    graph.add_node("evaluate", evaluate)
    graph.add_node("supplement", supplement)
    graph.add_node("revise", partial(revise_node, state=state, evidence=evidence, emit=emit,
                                     call=call, publish=publish, run=run, limit=limit))
    graph.add_edge("revise", "evaluate")
    graph.add_node("summarize", summarize)
    graph.add_node("overview_map", partial(overview_map_node, state=state, emit=emit))
    graph.add_node("review", partial(review_node, state=state, run=run, evidence=evidence,
                                     publish=publish, emit=emit, assess=assess, limit=limit))
    graph.add_node("full_map", deliver)
    graph.add_edge(START, "intent")
    graph.add_conditional_edges("intent", route, {"plan": "skill", "skill": "skill", "answer": "answer", "end": END})
    graph.add_conditional_edges("skill", route, {"plan": "plan", "answer": "answer"})
    graph.add_conditional_edges("plan", route, {"next_task": "next_task", "end": END})
    graph.add_edge("answer", END)
    graph.add_conditional_edges("next_task", route, {"subtask": "subtask", "summarize": "evaluate"})
    graph.add_conditional_edges("subtask", route, {"next_task": "next_task", "end": END})
    graph.add_conditional_edges("evaluate", route, {"subtask": "subtask", "revise": "revise", "supplement": "supplement", "summarize": "summarize"})
    graph.add_conditional_edges("supplement", route, {"revise": "revise", "evaluate": "evaluate", "summarize": "summarize"})
    graph.add_conditional_edges("summarize", route, {"review": "review", "end": END})
    graph.add_conditional_edges("review", route, {"overview_map": "overview_map", "summarize": "summarize", "end": END})
    graph.add_edge("overview_map", "full_map")
    graph.add_edge("full_map", END)
    try:
        limit.before_dispatch()
        result = graph.compile().invoke({"cursor": 0}, {"recursion_limit": 48})["result"]
        limit.before_dispatch()
        return result
    except Exhausted as exc:
        emit("trace", str(exc))
        state.update(stop_reason=str(exc), quality="待核验")
        publish("未发布")
        return "达到调用上限", str(exc)
    except AnalysisStopped:
        return ("已停止" if limit.stop.is_set() else "达到时间上限"), ""
    except (httpx.TransportError, ValueError) as exc:
        reason = model_error(exc, config)
        log.error("研究模型请求失败：{} {}", type(exc).__name__, reason)
        emit("trace", f"研究步骤未完成 · {reason}")
        return "失败", reason
    except Exception as exc:
        log.error("研究工作流失败：{}", type(exc).__name__, exc_info=True)
        reason = f"研究步骤未完成（{type(exc).__name__}），请查看执行追踪。"
        emit("trace", reason)
        return "失败", reason
