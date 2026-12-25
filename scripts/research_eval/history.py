"""Read-only replay of local snapshots. No PDF paths, provider settings or stored requests are executed."""
import json
from pathlib import Path

from paperreader.research_agent.materials import segment
from paperreader.research_agent.memory import current_record
from paperreader.research_agent.operations import RunLimit, answer_question
from paperreader.research_agent.storage import content_id
from .metrics import performance, quality, ratio


def load_run(path, prefix):
    # ResearchStore.load performs migrations and recovery. Evaluation must never save to the source.
    spaces = json.loads(Path(path).read_text(encoding="utf-8"))
    matches = [(s, r) for s in spaces for r in s.get("runs", []) if r["id"].startswith(prefix)]
    if not prefix or len(matches) != 1:
        raise ValueError("历史运行编号未找到或不唯一")
    space, run = matches[0]
    allowed = {s["id"] for s in space["sources"]}
    if not current_record(space, run, allowed):
        raise ValueError("原运行的资料已移除或授权已变化")
    return run


def replay_task(run, number, required):
    """Freeze candidates, reassemble exactly one local request and inspect its actual payload."""
    tasks = run["workflow"]["tasks"]
    evidence = run["evidence"]
    if not 1 <= number <= len(tasks) or not required or any(
            not 1 <= n <= len(evidence) for n in required):
        raise ValueError("标注的任务序号或原文编号越界")
    if any(e.get("id") not in run["sources"] for e in evidence):
        raise ValueError("固定候选回放只接受原运行授权范围内的本地材料")
    task = tasks[number-1]
    role = task.get("role", "资料研究")
    purpose = run["workflow"].get("purpose") or ("paper_review" if role == "实验核查" else "apply")
    local = dict(evidence=evidence, scanned=0, history="", plan="", query=task["query"],
                 question=task["question"], role=role, library_only=True, workflow=dict(purpose=purpose))
    captured = {}
    def capture(config, key, messages, **kwargs):
        captured["payload"] = messages
        return "offline"

    status, _ = answer_question(local, [], {"model": "offline"}, "", "dark", RunLimit(),
                                captured.__setitem__, model=capture, before_web=lambda _: None)
    payload = captured.get("payload", [])
    prompt = payload[-1]["content"] if payload else ""
    actual = [n for n in captured.get("material_view", {}).get("visible", [])
              if segment(n, evidence[n-1]) in prompt]
    # Historical task-local E numbers may differ from final run numbers.
    prior = [c["messages"][-1]["content"] for key, c in run.get("trace_models", {}).items()
             if run.get("trace_nodes", {}).get(key) == f"task-{number}" and c.get("messages")]
    historical = ([n for n in required if any(evidence[n-1]["text"] in p for p in prior)]
                  if prior else None)
    missing = sorted(set(required) - set(actual))
    return dict(key=f"task-{number}", mode="selection", status=status, actual_calls=0, calls=0,
                fixture=content_id([evidence, local["question"], local["query"], role, purpose, required]),
                input_hash=content_id(payload), candidates=len(evidence), required_refs=required,
                historical_matches=historical, sent=actual, missing=missing,
                input_bytes=sum(len(m["content"].encode()) for m in payload),
                delivery_rate=ratio(len(required)-len(missing), len(required)),
                issues=["passage_missing"] if missing or not payload else [])


def validate_rubric(rubric):
    if not isinstance(rubric, dict) or set(rubric) - {"require", "forbid", "facts", "min_sources", "status"}:
        raise ValueError("评分文件含未知字段")
    def terms(values):
        return isinstance(values, list) and values and all(isinstance(v, str) and v.strip() for v in values)
    rules = rubric.get("require", {})
    if not isinstance(rules, dict) or any(not terms(v) for v in rules.values()):
        raise ValueError("require 需要逐项提供非空短语列表")
    if "forbid" in rubric and not terms(rubric["forbid"]):
        raise ValueError("forbid 需要非空短语列表")
    if not isinstance(rubric.get("facts", []), list):
        raise ValueError("facts 需要事实列表")
    for item in rubric.get("facts", []):
        if (not isinstance(item, dict) or set(item) - {"terms", "source", "page", "conditions"}
                or not isinstance(item.get("source"), str) or not item["source"] or not terms(item.get("terms"))
                or ("page" in item and (type(item["page"]) is not int or item["page"] < 1))
                or ("conditions" in item and not terms(item["conditions"]))):
            raise ValueError("事实需要原始资料 ID、短语列表和可选的页码、条件")
    if "min_sources" in rubric and (type(rubric["min_sources"]) is not int or rubric["min_sources"] < 0):
        raise ValueError("min_sources 需要非负整数")


def reader_scores(answer_hash, ratings):
    """Import two independent 0–2 ratings without sending text to another model."""
    if not ratings:
        return {}
    if not answer_hash or ratings.get("answer_hash") != answer_hash:
        raise ValueError("人工评分与已发布正文版本不符")
    scores = ratings.get("scores")
    if (not isinstance(scores, list) or len(scores) != 2 or not all(isinstance(s, dict) and s for s in scores)
            or scores[0].keys() != scores[1].keys()
            or any(type(n) is not int or not 0 <= n <= 2 for s in scores for n in s.values())):
        raise ValueError("需要两份同维度的 0 到 2 分整数评分")
    a, b = scores
    return dict(reader_score=ratio(sum(a.values()) + sum(b.values()), 4 * len(a)),
                disagreements=sum(a[k] != b[k] for k in a), rating_schema=content_id(sorted(a)))


def history_samples(run, targets, prices, rubric, ratings=None):
    validate_rubric(rubric)
    scope = run.get("scope", {})
    sources = scope.get("sources", [])
    conditions = [run.get("project_id"), run["question"], sources, scope.get("epochs"),
                  scope.get("model_config"), scope.get("context"),
                  run.get("policy"), scope.get("paper_search"), scope.get("web_search"), rubric]
    row = dict(key="recorded", mode="history", fixture=content_id(conditions),
               record_hash=content_id(run["id"]), **performance(run, prices), **quality(run, rubric))
    row.update(reader_scores(row["answer_hash"], ratings))
    if "status" not in rubric and row["status"] not in ("已完成", "部分完成"):
        row["issues"].append("not_delivered")
    row["versioned"] = bool(scope.get("model_config") and sources and
                            all(s.get("source_version_id") for s in sources))
    yield row
    for number, required in targets.items():
        try:
            yield replay_task(run, number, required)
        except (ValueError, TypeError, IndexError, KeyError) as exc:
            yield dict(key=f"task-{number}", mode="selection", fixture=content_id([number, required]),
                       status="失败", issues=["replay:" + type(exc).__name__])
