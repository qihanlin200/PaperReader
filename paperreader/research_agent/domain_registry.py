"""Discover standard Agent Skills and read legacy installations during migration."""
import json
import re
from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_data_dir

from . import agent_skills as skills


DOMAIN_ROOT = Path(__file__).with_name("domain_skills")
USER_DOMAIN_ROOT = Path(user_data_dir("PaperReader", appauthor=False)) / "skills" / "domains"
SKILL_ID = re.compile(r"^[a-z][a-z0-9_]*$")  # Legacy runtime identifiers only.
WORKFLOW = ("min_tasks", "max_tasks", "max_supplements", "default_external_source")


@dataclass(frozen=True)
class DomainSkill:
    id: str
    description: str
    when: str
    workflow: dict
    instructions: dict


def validate_workflow(profile):
    if not isinstance(profile, dict) or set(profile) - set(WORKFLOW):
        raise ValueError("领域工作流配置无效")
    minimum = profile.get("min_tasks", 2)
    maximum = profile.get("max_tasks", 3)
    supplements = profile.get("max_supplements", 1)
    if (type(minimum) is not int or type(maximum) is not int or
            type(supplements) is not int or not 1 <= minimum <= maximum <= 5 or
            not 0 <= supplements <= 3 or
            profile.get("default_external_source", "academic") not in ("academic", "web")):
        raise ValueError("领域工作流范围无效")


def skill_name(identifier):
    if isinstance(identifier, str) and SKILL_ID.fullmatch(identifier):
        return skills.slug(identifier)
    return skills.check_name(identifier)


def stage_body(instructions):
    return "\n\n".join(f"## {title}\n\n{instructions[key]}" for key, title in skills.STAGES.items())


def staged_text(manifest, instructions, *, display_name=None):
    """The five-stage editor is an authoring convenience for ordinary Markdown."""
    name = skill_name(manifest["id"])
    metadata = {"paperreader-editor": "stages", "paperreader-id": manifest["id"],
                "paperreader-when": manifest["when"]}
    if display_name:
        metadata["display-name"] = display_name
    for key, value in manifest.get("workflow", {}).items():
        metadata["paperreader-" + key] = str(value)
    return skills.render(name, manifest["description"], stage_body(instructions), metadata)


def manifest_for(doc):
    meta = doc.metadata
    identifier = meta.get("paperreader-id", doc.name)
    if skill_name(identifier) != doc.name:
        raise ValueError("技能名称与内部标识不匹配")
    when = meta.get("paperreader-when", doc.description)
    if not isinstance(when, str) or not when.strip():
        raise ValueError("适用场景无效")
    result = {"id": identifier, "description": doc.description, "when": when}
    workflow = {}
    for key in WORKFLOW:
        if "paperreader-" + key in meta:
            value = meta["paperreader-" + key]
            if key != "default_external_source" and not str(value).isdecimal():
                raise ValueError("领域工作流参数必须是非负整数")
            workflow[key] = value if key == "default_external_source" else int(value)
    if workflow:
        validate_workflow(workflow)
        result["workflow"] = workflow
    return result


def stages(doc):
    if doc.metadata.get("paperreader-editor") != "stages":
        return None
    return parse_stage_body(doc.body)


def parse_stage_body(body):
    titles = list(skills.STAGES.values())
    parts = re.split(r"(?m)^## (" + "|".join(titles) + r")[ \t]*\r?$", body)
    if parts[1::2] != titles or parts[0].strip() or not all(s.strip() for s in parts[2::2]):
        return None  # Preserve hand-edited Markdown without imposing section headings.
    return dict(zip(skills.STAGES, (s.strip() for s in parts[2::2])))


def _legacy(path):
    if path.is_symlink() or path.stat().st_size > skills.MAX_DOCUMENT:
        raise ValueError("旧技能文件无效")
    return json.loads(path.read_text("utf-8"))


def definition(folder, *, header_only=False):
    if folder.is_symlink():
        raise ValueError("技能目录不能是符号链接")
    path = folder / "SKILL.md"
    if path.exists() or path.is_symlink():
        doc = skills.read(folder, header_only=header_only)
        manifest = manifest_for(doc)
        if header_only:
            if doc.metadata.get("paperreader-editor") != "stages":
                manifest["opt_in"] = True
            return manifest
        instructions = stages(doc)
        return dict(manifest=manifest, instructions=instructions, document=doc, folder=folder)
    manifest = _legacy(folder / "manifest.json")
    if (not isinstance(manifest, dict) or manifest.get("id") != folder.name
            or not SKILL_ID.fullmatch(folder.name) or not all(
                isinstance(manifest.get(k), str) and manifest[k].strip() for k in ("description", "when"))):
        raise ValueError("旧技能清单无效")
    validate_workflow(manifest.get("workflow", {}))
    if header_only:
        return manifest
    instructions = _legacy(folder / "instructions.json")
    if not isinstance(instructions, dict) or not all(
            isinstance(instructions.get(k), str) and instructions[k].strip() for k in skills.STAGES):
        raise ValueError("旧技能指令无效")
    return dict(manifest=manifest, instructions=instructions, folder=folder)


def installed(root):
    if not root.is_dir():
        return
    for folder in sorted(root.iterdir()):
        if folder.name.startswith(".") or not folder.is_dir() or folder.is_symlink():
            continue
        try:
            manifest = definition(folder, header_only=True)
        except (ValueError, OSError, TypeError):
            continue
        yield folder, manifest


def resolve_folder(root, identifier):
    path = root / skill_name(identifier)
    return path if path.exists() or path.is_symlink() else root / identifier


def _roots(root):
    return (Path(root),) if root is not None else (DOMAIN_ROOT, USER_DOMAIN_ROOT)


def _is_disabled(skill_id, root=None):
    return ((Path(root) if root is not None else USER_DOMAIN_ROOT) / ".disabled" / skill_id).is_file()


def discover_domain_skills(root=None):
    catalog = {}
    for folder in _roots(root):
        for _, data in installed(folder):
            if not _is_disabled(data["id"], root):
                catalog[data["id"]] = {key: data[key] for key in ("id", "description", "when", "opt_in")
                                       if key in data}
    return catalog


def domain_skill_catalog(root=None):
    return "；".join(f"{skill['id']}：{skill['description']}。适用：{skill['when']}"
                    for skill in discover_domain_skills(root).values())


def load_domain_skill(skill_id, root=None, *, question=""):
    try:
        skill_name(skill_id)
    except ValueError:
        return None
    if _is_disabled(skill_id, root):
        return None
    for root_path in reversed(_roots(root)):
        folder = resolve_folder(root_path, skill_id)
        try:
            data = definition(folder)
            manifest = data["manifest"]
            if manifest["id"] != skill_id:
                continue
            instructions = data["instructions"] or skills.instructions(data["document"], folder, question)
            return DomainSkill(skill_id, manifest["description"], manifest["when"],
                               manifest.get("workflow", {}), instructions)
        except (OSError, ValueError, TypeError):
            continue
    return None
