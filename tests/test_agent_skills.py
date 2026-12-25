"""Standard Agent Skills packages, import boundaries and live selection."""
from dataclasses import asdict
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from paperreader.research_agent import agent_skills as skills, capabilities as cap, domain_registry
from paperreader.research_agent import skill_library as library, skill_packages as packages
from paperreader.research_agent.operations import RunLimit
from paperreader.research_agent.policy import resolve
from paperreader.research_agent.service import prepare_run
from paperreader.research_agent.workflow import execute


class AgentSkillTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.user = self.root / "user"
        patcher = patch.object(domain_registry, "USER_DOMAIN_ROOT", self.user)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.review = skills.BUNDLED / "literature-review"

    def test_all_bundled_documents_have_standard_names(self):
        folders = [*skills.BUNDLED.glob("*/SKILL.md"), *domain_registry.DOMAIN_ROOT.glob("*/SKILL.md")]
        self.assertEqual(len(folders), 20)
        for path in folders:
            doc = skills.read(path.parent)
            self.assertEqual(path.parent.name, doc.name)
            self.assertTrue(doc.body)
            self.assertTrue(doc.description)
        self.assertIn("computer_science", domain_registry.discover_domain_skills())
        (self.user / "game").mkdir(parents=True)
        self.assertEqual(library.read_skill("game")["origin"], "builtin")

    def test_all_upstream_packages_full_main_and_compact_subtask(self):
        cases = {
            "review": (13, "筛选", "references/core_workflow.md"),
            "critical": (10, "偏倚", "references/common_biases.md"),
            "hyp": (28, "预注册", "references/preregistration_and_open_science.md"),
            "stats": (8, "贝叶斯", "references/bayesian_statistics.md"),
            "eval": (4, "评估指标", "references/metrics.md"),
            "mem": (4, "记忆存储", "references/implementation.md"),
            "opt": (4, "上下文压缩", "references/optimization_techniques.md"),
            "debug": (7, "追溯根因", "root-cause-tracing.md"),
            "model": (6, "分布式", "references/distributed-eval.md"),
            "creator": (18, "评分", "agents/grader.md"),
        }
        self.assertEqual(set(cap.UPSTREAM), {"method." + key for key in cases})
        for key, (count, query, resource) in cases.items():
            with self.subTest(skill=key):
                entry = cap.CATALOG["method." + key]
                folder = cap.method_folder(entry.id)
                doc = skills.read(folder)
                name, files = cap.profile_files(entry, self.root)
                self.assertEqual((name, len(files)), (doc.name, count))
                self.assertIn(resource, files)
                self.assertTrue(any(f.startswith("LICENSE") for f in files))
                copy = library.copy_package(folder, "copy-" + key)
                self.assertEqual(copy["document"].body, doc.body)
                self.assertEqual(cap.document_steps(copy["document"]), entry.steps.split("|"))
                copied = packages.directory_files(copy["folder"])
                for file in files.keys() - {"SKILL.md"}:
                    self.assertEqual(copied[file], files[file])
                with patch.object(Path, "read_text", side_effect=AssertionError("unexpected reference read")):
                    plain = cap.method_profile(entry, "无关内容").instructions
                prompts = cap.method_profile(entry, query).instructions
                for phase in ("plan", "answer"):
                    self.assertIn(doc.body, prompts[phase])
                    self.assertIn(f"[{resource}]\n", prompts[phase])
                    self.assertNotIn(f"[{resource}]\n", plain[phase])
                branch = prompts["subtask"]
                self.assertEqual(branch, plain["subtask"])
                self.assertNotIn(doc.body, branch)
                self.assertIn(entry.steps.split("|")[0], branch)
                self.assertLess(len(branch.encode()), 1024)

    def test_only_two_matching_local_references_are_read(self):
        folder = cap.method_folder("method.stats")
        doc = skills.read(folder)
        prompt = skills.instructions(doc, folder, "贝叶斯 效应量 统计检验 报告规范")["answer"]
        self.assertEqual(prompt.count("\n[references/"), 2)
        self.assertIn(doc.body, prompt)
        self.assertNotIn("[scripts/", prompt)
        external = self.root / "external.md"
        external.write_text("Private content")
        notes = self.root / "references"
        notes.mkdir()
        (notes / "secret.md").symlink_to(external)
        linked = skills.Document(doc.fields, "references/secret.md\nreferences/../../external.md")
        result = skills.instructions(linked, self.root, "secret.md external.md")
        self.assertNotIn("Private content", result["answer"])

    def test_upstream_package_round_trip_and_opt_in(self):
        files = packages.directory_files(self.review)
        self.assertEqual(len(files), 13)
        data = library.import_domain_skill(self.review / "SKILL.md")
        self.assertIsNone(data["instructions"])
        self.assertEqual(data["document"].metadata["version"], "1.11")
        key = data["id"]
        self.assertNotIn(key, cap.runtime_settings({"custom": {}, "layers": {}}, None)["skills"])
        config = {"custom": {}, "layers": {"global": {key: {"enabled": True}}}}
        enabled = cap.runtime_settings(config, None)
        self.assertIn(key, enabled["skills"])
        self.assertNotIn("Bash", enabled["tools"])
        self.assertNotIn(key, cap.runtime_settings(config, None, {key: {"enabled": False}})["skills"])
        loaded = domain_registry.load_domain_skill(key, question="综述模板")
        self.assertIn(data["document"].body, loaded.instructions["answer"])
        self.assertIn("[assets/review_template.md]\n", loaded.instructions["answer"])
        self.assertIn("[Literature Review Title]", loaded.instructions["answer"])
        self.assertLessEqual(len(loaded.instructions["answer"].encode()), len(data["document"].body.encode()) + skills.REFERENCE_BYTES + 640)
        self.assertLess(len(loaded.instructions["subtask"]), len(loaded.instructions["answer"]))
        self.assertNotIn("[assets/review_template.md]\n", loaded.instructions["subtask"])
        self.assertNotIn(files["scripts/generate_pdf.py"].decode(), loaded.instructions["answer"])
        archive = library.export_skill(key, self.root / "review.zip")
        imported = library.import_domain_skill(archive, user_root=self.root / "other")
        self.assertEqual(packages.directory_files(imported["folder"]), files)
        with self.assertRaises(FileExistsError):
            library.import_domain_skill(archive)
        library.save_document(key, files["SKILL.md"].decode() + "\nEdited text.")
        self.assertIn("Edited text.", domain_registry.load_domain_skill(key).instructions["answer"])
        self.assertEqual(packages.directory_files(data["folder"])["assets/review_template.md"],
                         files["assets/review_template.md"])

    def test_plain_markdown_does_not_require_paperreader_fields_or_execute_scripts(self):
        raw = b"---\nname: check-facts\ndescription: >\n  Verify claims\n  against original sources.\n---\n# Check\n\nArbitrary body."
        package = self.root / "plain.zip"
        with zipfile.ZipFile(package, "w") as z:
            z.writestr("SKILL.md", raw)
            z.writestr("scripts/test.py", 'raise RuntimeError("not executable")')
            z.writestr("assets/diagram.png", b"\x89PNG\x00\xff")
        data = library.import_domain_skill(package)
        self.assertEqual((data["folder"] / "SKILL.md").read_bytes(), raw)
        catalog = domain_registry.discover_domain_skills()
        self.assertNotIn("Arbitrary body", str(catalog))
        self.assertIn("Arbitrary body", domain_registry.load_domain_skill("check-facts").instructions["plan"])
        self.assertEqual(packages.unpack(library.export_skill("check-facts", self.root / "new.zip")),
                         packages.unpack(package))

    def test_editable_review_copy_includes_every_resource(self):
        data = library.copy_package(self.review, "my-review")
        saved = packages.directory_files(data["folder"])
        original = packages.directory_files(self.review)
        self.assertEqual(saved.pop("SKILL.md"), original.pop("SKILL.md").replace(
            b"name: literature-review", b'name: "my-review"', 1))
        self.assertEqual(saved, original)
        with self.assertRaises(FileExistsError):
            library.copy_package(self.review, "my-review")

    def test_invalid_packages_never_replace_installed_files(self):
        library.import_domain_skill(self.review)
        target = self.user / self.review.name
        files = packages.directory_files(target)
        raw = files["SKILL.md"]
        link = zipfile.ZipInfo("scripts/link")
        link.external_attr = 0o120777 << 16
        for entries in (
            {"../outside": b"x", "SKILL.md": raw},
            {"x\\..\\escaped": b"x", "SKILL.md": raw},
            {"wrong/SKILL.md": raw},
            {"SKILL.md": raw, link: b"/tmp/test"},
            {"SKILL.md": raw, "skill.md": raw},
            {"SKILL.md": raw.replace(b"literature-review", b"Bad_Name", 1)},
            {"SKILL.md": b"---\nname: example\nname: test\ndescription: demo\n---\n"},
            {"SKILL.md": raw.replace(b"MIT license", b"!!python/name:os.system")},
        ):
            with zipfile.ZipFile(self.root / "bad.zip", "w") as z:
                for path, content in entries.items():
                    z.writestr(path, content)
            with self.assertRaises(ValueError):
                library.import_domain_skill(self.root / "bad.zip", replace=True)
            self.assertEqual(packages.directory_files(target), files)
        self.assertFalse((self.root / "outside").exists())

    def test_old_zip_and_simple_editor_migrate_without_storing_steps_in_settings(self):
        old = self.root / "old.zip"
        with zipfile.ZipFile(old, "w") as z:
            z.writestr("manifest.json", json.dumps(dict(id="old_id", description="Old", when="Always")))
            z.writestr("instructions.json", json.dumps({k: k for k in skills.STAGES}))
        data = library.import_domain_skill(old)
        self.assertEqual(data["id"], "old_id")
        self.assertEqual(list(data["folder"].iterdir()), [self.user / "old-id" / "SKILL.md"])
        item = cap.Entry("user." + "b"*32, "method", "测试", "测试", "edit", False,
                         "检查结果", "第一行\n第二行|第二步")
        config = {"custom": {item.id: asdict(item)}, "layers": {}}
        cap.save_profiles(self.root, config)
        self.assertNotIn("第一行", (self.root / "skills/capabilities.json").read_text())
        self.assertEqual(cap.entries(cap.load_profiles(self.root))[item.id], item)
        self.assertIn("第一行", cap.profile_files(item, self.root)[1]["SKILL.md"].decode())

    def test_staged_method_round_trip_and_runtime(self):
        stages = {key: f"核对 {key} | {title}" for key, title in skills.STAGES.items()}
        workflow = dict(min_tasks=1, max_tasks=2, max_supplements=0)
        item = cap.Entry("user." + "c"*32, "method", "复现检查", "我的创建", "edit", False,
                         "实验复现", domain_registry.stage_body(stages), "local.stat", workflow=workflow)
        config = {"custom": {item.id: asdict(item)}, "layers": {"global": {item.id: {"enabled": True}}}}
        cap.save_profiles(self.root, config)
        self.assertNotIn("核对", (self.root / "skills/capabilities.json").read_text())
        loaded = cap.load_profiles(self.root)
        self.assertEqual(cap.entries(loaded)[item.id], item)
        package, files = cap.profile_files(item, self.root)
        self.assertEqual(list(files), ["SKILL.md"])
        doc = skills.read(self.root / "skills/methods" / package)
        self.assertEqual(domain_registry.stages(doc), stages)
        self.assertEqual(domain_registry.manifest_for(doc)["workflow"], workflow)
        settings = cap.runtime_settings(loaded, "project")
        selected = cap.method_profile(settings["methods"][item.id])
        self.assertEqual(selected.instructions, stages)
        self.assertEqual(selected.workflow, workflow)
        disabled = cap.runtime_settings(loaded, "project", {item.id: {"enabled": False}})
        self.assertNotIn(item.id, disabled["methods"])

        calls = []

        def model(config, key, messages, **kwargs):
            calls.append(str(messages))
            if len(calls) == 1:
                return json.dumps(dict(source="library", domain_skills=[item.id]))
            return "核对完成【E1】"

        sources = [dict(id="alpha", kind="text", title="alpha.txt", text="alpha 实验记录")]
        policy = cap.authorize_run(settings, resolve(), sources, False, False, self.fail)
        run = prepare_run({"id": "project"}, sources, "仅本地 实验复现 alpha", {"model": "fake"}, policy=policy)
        limit = RunLimit()
        limit.capabilities = settings
        status, _ = execute(run, sources, {"model": "fake"}, "", "dark", limit, lambda *_: None, model=model)
        self.assertEqual(status, "已完成")
        self.assertEqual(run["workflow_profile"], workflow)
        self.assertIn(stages["answer"], calls[-1])
        for key in ("plan", "draft", "evaluate", "summary"):
            self.assertEqual(run[f"domain_{key}_prompt"], stages[key])
            self.assertNotIn(stages[key], calls[-1])

    def test_real_workflow_selection_only_sends_selected_review(self):
        entry = cap.CATALOG["method.review"]
        doc = skills.read(self.review)
        settings = {"custom": {}, "layers": {"global": {entry.id: {"enabled": True, "preferred": True}}}}
        for enabled in (True, False):
            selected = cap.runtime_settings(settings, "p", {entry.id: {"enabled": enabled}})
            policy = cap.authorize_run(selected, resolve(), [], False, False, self.fail)
            source = dict(id="data", kind="text", title="alpha.csv", text="alpha,score\na,3\nb,5")
            run = prepare_run({"id": "p"}, [source], "仅本地 系统性文献综述 alpha",
                              {"model": "fake"}, policy=policy)
            limit = RunLimit()
            limit.capabilities = selected
            calls = []

            def model(config, key, messages, **kwargs):
                calls.append("\n".join(m["content"] for m in messages))
                if len(calls) == 1:
                    return json.dumps(dict(source="library", domain_skills=[entry.id]))
                return "结果【E1】"

            status, _ = execute(run, [source], {"model": "fake"}, "", "dark", limit,
                                lambda *_: None, model=model)
            self.assertEqual(status, "已完成")
            self.assertEqual(len(calls), 2)
            self.assertNotIn(doc.body, calls[0])
            self.assertEqual(doc.body in calls[1], enabled)
            self.assertIn("alpha,score", calls[1])
            self.assertEqual("[references/core_workflow.md]\n" in calls[1], enabled)
            self.assertNotIn("allowed-tools: Read Write Edit Bash", calls[1])
