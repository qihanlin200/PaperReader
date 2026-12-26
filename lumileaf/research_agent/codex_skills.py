"""Read local Codex Agent Skills without installing packages or running scripts."""
import os
import re
from pathlib import Path

from . import agent_skills
from .storage import content_id


def default_folder():
    home = os.environ.get("CODEX_HOME")
    folder = (Path(home).expanduser() if home else Path.home() / ".codex") / "skills"
    alternate = Path.home() / ".agents" / "skills"
    return alternate if not home and not folder.is_dir() and alternate.is_dir() else folder


def read(folder, *, header_only=False):
    path = folder / "SKILL.md"
    if folder.parent.is_symlink() or folder.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError("技能目录和 SKILL.md 必须是本地普通目录和文件")
    if path.stat().st_size > agent_skills.MAX_DOCUMENT + agent_skills.MAX_HEADER + 32:
        raise ValueError("SKILL.md 过大")
    doc = agent_skills.read(folder, header_only=header_only)
    if not header_only and not doc.body:
        raise ValueError("SKILL.md 缺少正文")
    return doc


def scan(directory):
    """Only inspect the selected directory and its .system collection."""
    root = Path(directory)
    if not root.is_absolute() or root.is_symlink() or not root.is_dir():
        raise ValueError("找不到技能目录，请选择包含技能文件夹的目录。")
    docs, skipped = {}, []
    for collection in (root, root / ".system"):
        if collection.is_symlink() or not collection.is_dir():
            continue
        for folder in sorted(collection.iterdir()):
            if folder.name.startswith(".") or not folder.is_dir():
                continue
            try:
                doc = read(folder, header_only=True)
                # The reverse bridge targets Codex and must not feed its own launcher to a model.
                if doc.name in ("lumileaf", "paperreader") and doc.metadata.get("lumileaf-bridge") == "1":
                    continue
                if doc.name in docs:
                    raise ValueError("已存在同名个人技能")
                docs[doc.name] = (folder, doc)
            except (OSError, ValueError, TypeError) as exc:
                skipped.append(f"{folder.name} · {exc}")
    return docs, skipped


def mentions(question, candidates, allowed):
    """Allow Chinese prose directly beside an explicit $name, preserving user order."""
    names = {entry.name: key for key, entry in candidates.items()
             if key.startswith("codex.") and (allowed is None or key in allowed)}
    if not names or "$" not in question:
        return []
    choices = "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
    matches = re.findall(r"(?<![a-zA-Z0-9_$])\$(" + choices + r")(?![a-zA-Z0-9_$-])", question)
    return list(dict.fromkeys(names[name] for name in matches))[:2]


def identifier(folder):
    # Never transfer an approval to a different directory with the same skill name.
    return f"codex.{content_id(str(folder.parent))[:12]}.{folder.name}"
