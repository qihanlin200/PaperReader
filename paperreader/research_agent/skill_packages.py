"""Bounded, non-executable transport for a single Agent Skills directory."""
from io import BytesIO
from functools import partial
from pathlib import Path
import os
import stat
import tempfile
import unicodedata
from uuid import uuid4
import zipfile

from . import agent_skills as skills


MAX_FILES = 512
MAX_BYTES = 32 * 1024 * 1024


def _validate_path(name, seen):
    parts = name.split("/")
    if (len(parts) > 24 or len(name) > 512 or "\\" in name or ":" in name
            or any(not part or part in {".", ".."} or part.endswith((" ", "."))
                   or part.casefold() == ".git" or any(ord(c) < 32 for c in part)
                   or part.split(".")[0].upper() in {"CON", "AUX", "NUL", "PRN",
                      *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
                   for part in parts)):
        raise ValueError(f"不安全的技能文件路径：{name}")
    key = unicodedata.normalize("NFC", name).casefold()
    if key in seen:
        raise ValueError(f"技能包内的路径重复：{name}")
    seen.add(key)


def _collect(entries):
    files, seen, total = {}, set(), 0
    for name, size, reader in entries:
        _validate_path(name, seen)
        if name.startswith("__MACOSX/") or name.split("/")[-1] == ".DS_Store":
            continue
        total += size
        if len(files) >= MAX_FILES or total > MAX_BYTES:
            raise ValueError("单个技能包最多 512 个文件，解压后总大小不得超过 32 MB")
        data = reader()
        if len(data) != size:
            raise ValueError("技能文件大小不符")
        files[name] = data
    return files


def directory_files(folder):
    def entries():
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError("技能目录无效")
        for path in sorted(folder.rglob("*")):
            if path.is_symlink():
                raise ValueError("技能包不能包含符号链接")
            if path.is_dir():
                continue
            if not path.is_file():
                raise ValueError("技能包只能包含普通文件")
            yield path.relative_to(folder).as_posix(), path.stat().st_size, path.read_bytes
    return _collect(entries())


def _archive_files(archive):
    if len(archive.infolist()) > MAX_FILES * 2:
        raise ValueError("技能包包含过多条目")
    directories = set()
    for info in archive.infolist():
        mode = stat.S_IFMT(info.external_attr >> 16)
        if mode not in (0, stat.S_IFREG, stat.S_IFDIR) or info.flag_bits & 1:
            raise ValueError("技能包不允许链接、特殊文件或加密文件")
        if info.is_dir():
            _validate_path(info.filename[:-1], directories)
            continue
        yield info.filename, info.file_size, partial(archive.read, info)


def unpack(source):
    source = Path(source)
    if source.is_symlink():
        raise ValueError("不能导入符号链接")
    if source.is_dir() or source.name == "SKILL.md":
        folder = source if source.is_dir() else source.parent
        skills.read(folder)
        return directory_files(folder)
    try:
        with zipfile.ZipFile(source) as archive:
            files = _collect(_archive_files(archive))
    except (zipfile.BadZipFile, RuntimeError, EOFError) as exc:
        raise ValueError("技能压缩包无效") from exc
    if "SKILL.md" in files or set(files) == {"manifest.json", "instructions.json"}:
        return files
    parents = {p.partition("/")[0] for p in files}
    if len(parents) == 1:
        name = parents.pop()
        if name + "/SKILL.md" in files:
            skills.parse(BytesIO(files[name + "/SKILL.md"]), name)
            return {p.partition("/")[2]: data for p, data in files.items()}
    raise ValueError("请选择包含一个 SKILL.md 的技能目录或 ZIP 文件")


def install(root, name, files, *, replace=False):
    _validate_path(skills.check_name(name), set())
    skills.parse(BytesIO(files["SKILL.md"]), name)
    root.mkdir(parents=True, exist_ok=True)
    target = root / name
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise ValueError("技能目录无效")
    if target.exists() and not replace:
        raise FileExistsError(f"技能 {name} 已存在")
    previous = set(directory_files(target)) if target.exists() else set()
    if previous and "SKILL.md" not in previous and previous != {"manifest.json", "instructions.json"}:
        raise ValueError("目标目录包含其他文件")
    with tempfile.TemporaryDirectory(dir=root, prefix=".install-") as tmp:
        stage = Path(tmp) / name
        for relative, data in files.items():
            path = stage / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        backup = root / (".previous-" + uuid4().hex)
        if target.exists():
            os.replace(target, backup)
        try:
            os.replace(stage, target)
        except BaseException:
            if backup.exists():
                os.replace(backup, target)
            raise
        if backup.exists():
            # Preserve unrelated files on replacement. Old managed files can be retired.
            if previous <= set(files) | {"manifest.json", "instructions.json"}:
                os.replace(backup, Path(tmp) / "previous")
    return target


def export(destination, name, files):
    skills.parse(BytesIO(files["SKILL.md"]), name)
    destination = Path(destination)
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for relative, data in files.items():
            archive.writestr(f"{name}/{relative}", data)
    return destination
