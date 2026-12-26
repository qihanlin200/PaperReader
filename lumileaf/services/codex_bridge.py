"""Install one managed Codex skill without changing Codex configuration."""
from hashlib import sha256
import os
import re
from pathlib import Path
import shlex
import sys

from lumileaf.research_agent.storage import atomic_write


def skill_path():
    home = os.environ.get("CODEX_HOME")
    directory = Path(home).expanduser() if home else Path.home() / ".codex"
    return directory / "skills" / "lumileaf" / "SKILL.md"


def command():
    if getattr(sys, "frozen", False):
        return [sys.executable, "--codex"]
    # Keep the virtual environment path, even when python is a symlink.
    script = Path(__file__).resolve().parents[1] / "cli.py"
    return [sys.executable, "-I", "-B", str(script)]


def document():
    template = Path(__file__).resolve().parents[1] / "assets" / "codex" / "SKILL.md"
    if os.name == "nt":
        line = "& " + " ".join("'" + part.replace("'", "''") + "'" for part in command())
    else:
        line = shlex.join(command())
    text = template.read_text("utf-8").replace("@COMMAND@", line)
    return text.replace("@DIGEST@", sha256(text.encode()).hexdigest(), 1)


def status():
    path = skill_path()
    if path.is_symlink() or path.parent.is_symlink():
        return "conflict"
    if not path.exists():
        return "absent"
    if not path.is_file():
        return "conflict"
    try:
        actual = path.read_text("utf-8")
    except (OSError, UnicodeError):
        return "conflict"
    expected = document()
    if actual == expected:
        return "installed"
    # Only update an unedited, previously generated document.
    match = re.search(r'(?m)^  lumileaf-content: "([0-9a-f]{64})"$', actual)
    if match and sha256(actual.replace(match[1], "@DIGEST@", 1).encode()).hexdigest() == match[1]:
        return "outdated"
    return "conflict"


def install():
    path = skill_path()
    state = status()
    if state == "conflict":
        raise ValueError("已有同名技能或本地修改，已保留原文件。")
    if state == "absent":
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as stream:
            stream.write(document())
    elif state == "outdated":
        atomic_write(path, document())
    return path


def uninstall():
    if status() != "installed":
        raise ValueError("当前技能与安装版本不一致，已保留原文件。")
    path = skill_path()
    path.unlink()
    try:
        path.parent.rmdir()
    except OSError:
        pass  # The directory may contain unrelated user files.
