"""Manage Agent Skills directories. JSON packages are accepted for migration only."""
from dataclasses import asdict
from io import BytesIO
import json
from pathlib import Path
import re
from uuid import uuid4

from . import agent_skills as skills, domain_registry, skill_packages
from .skills import POSTPROCESS_SKILLS, SKILLS, WORKFLOW_SKILLS


INSTRUCTION_KEYS = tuple(skills.STAGES)
SYSTEM_SKILLS = (
    ("task", SKILLS),
    ("workflow", WORKFLOW_SKILLS),
    ("postprocess", POSTPROCESS_SKILLS),
)


def _roots(user_root=None, builtin_root=None):
    return (Path(user_root) if user_root is not None else domain_registry.USER_DOMAIN_ROOT,
            Path(builtin_root) if builtin_root is not None else domain_registry.DOMAIN_ROOT)


def _staged(manifest, instructions):
    if not isinstance(manifest, dict) or not isinstance(instructions, dict):
        raise ValueError("技能清单和指令无效")
    if (not all(isinstance(manifest.get(k), str) and manifest[k].strip()
                for k in ("id", "description", "when"))
            or set(manifest) - {"id", "description", "when", "workflow"}):
        raise ValueError("请填写技能名称、描述和适用场景")
    if set(instructions) != set(INSTRUCTION_KEYS) or not all(
            isinstance(v, str) and v.strip() for v in instructions.values()):
        raise ValueError("请填写规划、初判、回答、评估和总结五段指令")
    domain_registry.validate_workflow(manifest.get("workflow", {}))
    return domain_registry.staged_text(manifest, instructions).encode("utf-8")


def _summary(data, origin, overridden=False):
    return {"id": data["id"], "category": "domain", "description": data["description"],
            "when": data["when"], "origin": origin, "editable": True, "overridden": overridden,
            "opt_in": data.get("opt_in", False)}


def list_skills(*, user_root=None, builtin_root=None):
    user_root, builtin_root = _roots(user_root, builtin_root)
    domains = {}
    for root, origin in ((builtin_root, "builtin"), (user_root, "user")):
        for _, data in domain_registry.installed(root):
            key = data["id"]
            if not domain_registry._is_disabled(key, user_root):
                domains[key] = _summary(data, origin, key in domains)
    result = [domains[k] for k in sorted(domains)]
    for category, group in SYSTEM_SKILLS:
        for key, spec in group.items():
            result.append(dict(id=key, category=category, description=spec.description, when=spec.when,
                               origin="system", editable=False, overridden=False))
    return result


def list_disabled_skills(*, user_root=None, builtin_root=None):
    user_root, builtin_root = _roots(user_root, builtin_root)
    result = []
    for folder, manifest in domain_registry.installed(builtin_root):
        if domain_registry._is_disabled(manifest["id"], user_root):
            result.append({**_summary(manifest, "builtin"), **domain_registry.definition(folder),
                           "disabled": True, "editable": False})
    return result


def read_skill(skill_id, category="domain", *, user_root=None, builtin_root=None):
    user_root, builtin_root = _roots(user_root, builtin_root)
    if category == "domain":
        user = domain_registry.resolve_folder(user_root, skill_id)
        builtin = domain_registry.resolve_folder(builtin_root, skill_id)
        if not domain_registry._is_disabled(skill_id, user_root):
            for folder, origin in ((user, "user"), (builtin, "builtin")):
                try:
                    data = domain_registry.definition(folder)
                except FileNotFoundError:
                    continue
                if data["manifest"]["id"] == skill_id:
                    return dict(id=skill_id, category=category, **data, editable=True,
                                origin=origin, overridden=origin == "user" and builtin.is_dir())
    for kind, group in SYSTEM_SKILLS:
        if kind == category and skill_id in group:
            return dict(id=skill_id, category=kind, spec=asdict(group[skill_id]),
                        origin="system", editable=False, overridden=False,
                        folder=skills.BUNDLED / skills.slug(skill_id))
    raise FileNotFoundError(f"找不到技能：{skill_id}")


def _install(files, user_root, replace):
    raw = files["SKILL.md"]
    doc = skills.parse(BytesIO(raw))
    key = domain_registry.manifest_for(doc)["id"]
    if key in {"library", "web", "crossref", *(k for _, group in SYSTEM_SKILLS for k in group)}:
        raise ValueError("该名称由系统能力保留")
    root, builtin = _roots(user_root)
    existing = domain_registry.resolve_folder(root, key)
    original = domain_registry.resolve_folder(builtin, key)
    for folder in (existing, original):
        if folder.exists():
            metadata = domain_registry.definition(folder, header_only=True)
            if metadata["id"] != key:
                raise ValueError("技能名称与现有技能的兼容标识冲突")
            if not replace:
                raise FileExistsError(f"技能 {key} 已存在")
    target = skill_packages.install(root, doc.name, files, replace=replace)
    if existing != target and existing.is_dir():
        existing.rename(root / (".legacy-" + uuid4().hex))
    (root / ".disabled" / key).unlink(missing_ok=True)
    return read_skill(key, user_root=root)


def save_domain_skill(manifest, instructions, *, user_root=None):
    raw = _staged(manifest, instructions)
    root, _ = _roots(user_root)
    folder = domain_registry.resolve_folder(root, manifest["id"])
    files = skill_packages.directory_files(folder) if (folder / "SKILL.md").is_file() else {}
    files["SKILL.md"] = raw
    return _install(files, root, True)


def save_document(skill_id, text, *, user_root=None):
    """Edit a free-form skill without flattening its frontmatter or losing assets."""
    data = read_skill(skill_id, user_root=user_root)
    files = skill_packages.directory_files(data["folder"])
    files["SKILL.md"] = text.encode("utf-8")
    doc = skills.parse(BytesIO(files["SKILL.md"]), data["folder"].name)
    if domain_registry.manifest_for(doc)["id"] != skill_id:
        raise ValueError("不能在编辑时更改技能名称")
    return _install(files, user_root, True)


def delete_domain_skill(skill_id, *, user_root=None):
    root, builtin = _roots(user_root)
    data = read_skill(skill_id, user_root=root)
    if data["origin"] == "user":
        # A skill can contain unrelated local resources. Retire the directory intact.
        data["folder"].rename(root / (".removed-" + uuid4().hex))
    if domain_registry.resolve_folder(builtin, skill_id).is_dir():
        markers = root / ".disabled"
        if markers.is_symlink() or (markers / skill_id).is_symlink():
            raise ValueError("技能状态目录无效")
        markers.mkdir(parents=True, exist_ok=True)
        (markers / skill_id).touch(exist_ok=True)
    return True


def restore_domain_skill(skill_id, *, user_root=None, builtin_root=None):
    user_root, builtin_root = _roots(user_root, builtin_root)
    domain_registry.definition(domain_registry.resolve_folder(builtin_root, skill_id))
    marker = user_root / ".disabled" / skill_id
    if marker.is_symlink() or not marker.is_file():
        raise FileNotFoundError(f"技能未停用：{skill_id}")
    marker.unlink()
    return read_skill(skill_id, user_root=user_root, builtin_root=builtin_root)


def import_domain_skill(source, *, replace=False, user_root=None):
    files = skill_packages.unpack(source)
    if "SKILL.md" not in files:
        files = {"SKILL.md": _staged(json.loads(files["manifest.json"]),
                                      json.loads(files["instructions.json"]))}
    return _install(files, user_root, replace)


def copy_package(folder, name, *, user_root=None):
    """Keep upstream resources when creating an editable copy."""
    name = skills.check_name(name)
    if name == folder.name:
        raise ValueError("请为副本选择其他名称")
    files = skill_packages.directory_files(folder)
    source = files["SKILL.md"].decode("utf-8")
    source = re.sub(r"(?m)^name:[ \t]*[^\r\n]+", f'name: "{name}"', source, count=1)
    files["SKILL.md"] = source.encode("utf-8")
    skills.parse(BytesIO(files["SKILL.md"]), name)
    return _install(files, user_root, False)


def skill_files(data):
    folder = data["folder"]
    if (folder / "SKILL.md").is_file():
        files = skill_packages.directory_files(folder)
    else:
        files = {"SKILL.md": _staged(data["manifest"], data["instructions"])}
    return skills.slug(data["id"]), files


def export_skill(skill_id, destination, category="domain", *, user_root=None, builtin_root=None):
    data = read_skill(skill_id, category, user_root=user_root, builtin_root=builtin_root)
    return skill_packages.export(destination, *skill_files(data))
