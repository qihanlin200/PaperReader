"""Versioned research records with atomic writes and legacy citation mapping."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile


SCHEMA_VERSION = 2


def content_id(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return sha256(encoded).hexdigest()


def identify_evidence(run):
    """Keep E-number ordering while attaching persistent identifiers."""
    versions = {item["source_id"]: item["source_version_id"]
                for item in run.get("scope", {}).get("sources", [])}
    mapping = {}
    for number, evidence in enumerate(run.get("evidence", []), 1):
        source_id = evidence.get("id", evidence.get("url", ""))
        version = versions.get(source_id)
        if version is None:
            # Legacy excerpts cannot establish the original file version.
            version = content_id([run["id"], source_id, evidence.get("text", "")])
        evidence.setdefault("source_version_id", version)
        evidence.setdefault("evidence_id", content_id([
            evidence["source_version_id"], evidence.get("page"), evidence.get("line"),
            evidence.get("text", ""),
        ]))
        mapping[str(number)] = evidence["evidence_id"]
    run["citation_map"] = mapping


def atomic_write(path, content):
    path = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                         dir=path.parent, prefix=path.name + ".",
                                         suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class ResearchStore:
    def __init__(self, path):
        self.path = Path(path)

    def load(self):
        if not self.path.exists():
            return []
        original = self.path.read_text(encoding="utf-8")
        spaces = json.loads(original)
        if not isinstance(spaces, list):
            raise ValueError("研究记录格式无效")
        updated = deepcopy(spaces)
        for space in updated:
            space["schema_version"] = SCHEMA_VERSION
            for run in space.get("runs", []):
                run.setdefault("project_id", space["id"])
                run.setdefault("task_id", run["id"])
                identify_evidence(run)
                if run.get("status") == "运行中":
                    run["status"] = "已中断"
        if updated != spaces:
            backup = self.path.with_suffix(".v1.bak")
            if not backup.exists():
                atomic_write(backup, original)
            self.save(updated)
        return updated

    def save(self, spaces):
        atomic_write(self.path, json.dumps(spaces, ensure_ascii=False))
