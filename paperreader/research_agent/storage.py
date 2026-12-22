"""Versioned research records with atomic writes and legacy citation mapping."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
from threading import Lock


SCHEMA_VERSION = 3


_UNTITLED = ("默认会话", "新会话", "")


def name_session(session, question):
    """Use the first submitted question locally, without an extra model call."""
    from .operations import space_title
    if session.get("name") in _UNTITLED and not session.get("title_source") and question.strip():
        title = space_title(question)
        session["name"] = title if title != "新的研究对话" else " ".join(question.split())[:28]
        session["title_source"] = "question"


def ensure_session(space):
    """Keep the legacy run array and its positional links intact."""
    sessions = space.setdefault("sessions", [])
    if not sessions:
        sessions.append({"id": "default", "name": "新会话"})
    # Resolve legacy placeholders in one chronological pass, including spaces
    # whose original runs predate session IDs.
    pending = {s["id"]: s for s in sessions if not s.get("title_source") and s["name"] in _UNTITLED}
    if pending:
        for run in space.get("runs", []):
            key = run.get("session_id", sessions[0]["id"])
            if key in pending and run.get("question", "").strip():
                name_session(pending.pop(key), run["question"])
                if not pending:
                    break
        for session in pending.values():
            session["name"] = "新会话"
    if space.get("session_id") not in {s["id"] for s in sessions}:
        space["session_id"] = sessions[0]["id"]
    return space["session_id"]


def in_session(space, run):
    return run.get("session_id", "default") == space.get("session_id", "default")


def current_session(space):
    selected = ensure_session(space)
    return next(s for s in space["sessions"] if s["id"] == selected)


def retry_index(space, index=None):
    """Resolve legacy literal retries only within the same conversation."""
    end = len(space["runs"]) if index is None else index + 1
    for position in range(end - 1, -1, -1):
        run = space["runs"][position]
        if not in_session(space, run):
            continue
        if run["question"].strip() in ("重试", "重新尝试") and run["status"] == "失败":
            continue
        if run["status"] in ("失败", "未发布", "已停止", "达到时间上限", "已中断", "部分完成"):
            return position
        break
    return None


def session_memory(space):
    notes = []
    for label, item in (("课题", space), ("会话", current_session(space))):
        if item.get("memory"):
            notes.append(f"{label}备忘（仅作背景，不作为证据或授权）：{item['memory'][:1200]}")
    return "\n".join(notes)


def session_history(space, previous, allowed):
    from .conversation import recent_messages
    memory = session_memory(space)
    messages = recent_messages(space, previous, allowed)
    return format_history(memory, messages)


def format_history(memory, messages):
    turns = [("问：" if m["role"] == "user" else "答：") + m["content"] for m in messages]
    return "\n".join(([memory] if memory else []) + turns)


def content_id(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return sha256(encoded).hexdigest()


def identify_evidence(run):
    """Keep E-number ordering while attaching persistent identifiers."""
    versions = {item["source_id"]: item["source_version_id"]
                for item in run.get("scope", {}).get("sources", [])}
    mapping = {}
    for number, evidence in enumerate(run.get("evidence", []), 1):
        # Worker snapshots already contain IDs. Rebuild the positional mapping
        # without hashing every excerpt a second time on the UI thread.
        if "source_version_id" not in evidence:
            source_id = evidence.get("id", evidence.get("url", ""))
            version = versions.get(source_id)
            if version is None:
                # Legacy excerpts cannot establish the original file version.
                version = content_id([run["id"], source_id, evidence.get("text", "")])
            evidence["source_version_id"] = version
        if "evidence_id" not in evidence:
            evidence["evidence_id"] = content_id([
                evidence["source_version_id"], evidence.get("page"), evidence.get("line"),
                evidence.get("text", ""),
            ])
        mapping[str(number)] = evidence["evidence_id"]
    run["citation_map"] = mapping


def atomic_write(path, content):
    path = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb",
                                         dir=path.parent, prefix=path.name + ".",
                                         suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            if isinstance(content, str):
                stream.write(content.encode("utf-8"))
            else:
                stream.writelines(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class ResearchStore:
    def __init__(self, path):
        self.path = Path(path)
        self._writer = Lock()
        self._latest = None
        self._base = None

    def load(self):
        if not self.path.exists():
            return []
        original = self.path.read_text(encoding="utf-8")
        spaces = json.loads(original)
        if not isinstance(spaces, list):
            raise ValueError("研究记录格式无效")
        updated = deepcopy(spaces)
        version = max((s.get("schema_version", 1) for s in spaces), default=1)
        if version > SCHEMA_VERSION:
            raise ValueError("研究记录来自更新版本，请先升级应用")
        for space in updated:
            ensure_session(space)
            space["schema_version"] = SCHEMA_VERSION
            for run in space.get("runs", []):
                run.setdefault("session_id", space["sessions"][0]["id"])
                run.setdefault("epoch", 1)
                run.setdefault("project_id", space["id"])
                run.setdefault("task_id", run["id"])
                identify_evidence(run)
                if run.get("status") == "运行中":
                    run["status"] = "已中断"
                    state = run.get("workflow") or {}
                    if state.get("requirements"):
                        for key in ("approval", "mindmap", "publication"):
                            state.pop(key, None)
                        state["phase"] = "已中断"
                        run.pop("full_mindmap", None)
                        run.pop("answer_layout", None)
                    for message in run.get("interactions", []):
                        message.setdefault("reply", "运行中断，未完成追问。")
                    for task in state.get("tasks", []):
                        if task.get("status") == "执行中":
                            task["status"] = "已中断"
        if updated != spaces:
            backup = self.path.with_suffix(f".v{version}.bak")
            if not backup.exists():
                atomic_write(backup, original)
            self.save(updated)
        return updated

    def save(self, spaces):
        self._latest = None
        self._base = None
        for space in spaces:
            ensure_session(space)
            space["schema_version"] = SCHEMA_VERSION
        data = json.dumps(spaces, ensure_ascii=False).encode("utf-8")
        with self._writer:
            atomic_write(self.path, (data,))
        # Between explicit saves only the live run changes. Retain the exact
        # surrounding JSON so progress updates never encode historical traces.
        for space in spaces:
            for run in space.get("runs", []):
                if run.get("status") == "运行中":
                    encoded = json.dumps(run, ensure_ascii=False).encode("utf-8")
                    before, match, after = data.partition(encoded)
                    if match and encoded not in after:
                        self._base = run, before, after
                    return

    def checkpoint(self, run):
        """Freeze the live record on the UI thread. Only immutable bytes cross threads."""
        if self._base is None or self._base[0] is not run:
            return None
        _, before, after = self._base
        parts = before, json.dumps(run, ensure_ascii=False).encode("utf-8"), after
        token = self._latest = object()

        def write():
            with self._writer:
                if token is self._latest:
                    atomic_write(self.path, parts)

        return write
