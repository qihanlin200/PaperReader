"""Version-bound history and project navigation. Never use an earlier answer as evidence."""
from paperreader.services.retrieval import query_terms, terms
from .paper_reading import expanded
from .storage import content_id, format_history


def versions(scope):
    return {s["source_id"]: s.get("source_version_id") for s in scope.get("sources", [])}


def history_sources(bindings):
    """Store the union, not a copy of every earlier turn. Versions and epochs live in scope."""
    return sorted({sid for deps in bindings for sid in deps})


def dependencies_for_turn(run):
    scope = run.get("scope", {})
    live = versions(scope)
    # Pre-existing derived answers have no lineage. Use their original scope
    # conservatively, including unavailable versions, until those turns age out.
    legacy_context = "history_sources" not in scope and (run.get("conversation") or run.get("history"))
    if run.get("evidence") or legacy_context:
        return live
    return {sid: live.get(sid) for sid in scope.get("history_sources", [])}


def current_record(space, run, allowed):
    if run.get("project_id", space["id"]) != space["id"]:
        return False
    previous = run.get("scope", {}).get("epochs", {})
    epochs = space.get("source_epochs", {})
    return all(sid in allowed and previous.get(sid, 0) == epochs.get(sid, 0)
               for sid in run.get("sources", []))


def validate_history(run):
    """Revalidate only source-bound turns after deferred file hashing on the worker."""
    bindings = run.pop("history_versions", [])
    if not bindings:
        return
    scope = run["scope"]
    live = versions(scope)
    old = run["conversation"]
    kept = {i: deps for i, deps in enumerate(bindings)
            if all(v and live.get(k) == v for k, v in deps.items())}
    scope["history_sources"] = history_sources(kept.values())
    run["conversation"] = [message for i in kept for message in old[2*i:2*i+2]]
    if len(old) != len(run["conversation"]):
        run["history"] = format_history(run["memory"], run["conversation"])
        scope["context"] = content_id([run["session_id"], run["history"], run["preferences"]])


def project_leads(space, previous, allowed, question):
    """Rank original locations used in approved answers. Do not copy private session text."""
    tokens = query_terms(expanded(question))
    if not tokens:
        return []
    scored = {}
    replaced = {r["parent"] for r in previous if r.get("parent")}
    for prior in reversed(previous[-32:]):
        if (prior.get("id") in replaced or prior.get("status") not in ("已完成", "部分完成")
                or not current_record(space, prior, allowed)):
            continue
        publication = (prior.get("workflow") or {}).get("publication") or {}
        if publication.get("verdict") not in ("PASS", "LIMITED"):
            continue
        deps = versions(prior.get("scope", {}))
        rows = prior.get("evidence", [])
        for n in publication.get("cited", [])[:24]:
            if type(n) is not int or not 1 <= n <= len(rows):
                continue
            row = rows[n-1]
            sid = row.get("id")
            if sid not in allowed or not deps.get(sid) or row.get("level", "原文") != "原文":
                continue
            position = row.get("page")
            if type(position) is not int:
                continue
            score = len(tokens.intersection(terms(row.get("text", "")[:900])))
            key = (sid, deps[sid], position + 1)
            if score:
                scored[key] = max(score, scored.get(key, 0))
    return sorted(scored, key=scored.get, reverse=True)[:6]


def navigation_leads(run, window):
    live = versions(run.get("scope", {}))
    numbers = {s["id"]: i for i, s in window}
    return [f"#{numbers[sid]} p.{page}" for sid, version, page in run.get("project_leads", [])
            if sid in numbers and live.get(sid) == version and version]
