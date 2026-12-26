import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lumileaf.research_agent import capabilities as cap, codex_skills
from lumileaf.research_agent.operations import RunLimit
from lumileaf.research_agent.policy import resolve
from lumileaf.research_agent.service import prepare_run
from lumileaf.research_agent.tool_samples import skill_example
from lumileaf.research_agent.workflow import execute
from lumileaf.services.reading_skills import enabled_skills, reading_prompt


def write_skill(root, name, body="逐项核对基线差异"):
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: 对照实验审查\n---\n{body}", "utf-8")
    return folder


class CodexSkillTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.directory = self.root / "skills-source"
        self.skill = write_skill(self.directory, "compare-results")
        self.key = codex_skills.identifier(self.skill)
        self.config = cap.load_profiles(self.root)
        self.config["codex_skills"] = str(self.directory)
        self.layer = self.config["layers"].setdefault("global", {})

    def test_discovery_and_permissions(self):
        write_skill(self.directory / ".system", "benchmark")
        write_skill(self.directory / ".system", "compare-results", "影子技能")
        write_skill(self.directory, "library")
        write_skill(self.directory / ".cache", "hidden")
        bad = self.directory / "bad"
        bad.mkdir()
        (bad / "SKILL.md").write_text("not a skill")
        docs, skipped = codex_skills.scan(self.directory)
        self.assertEqual(set(docs), {"compare-results", "benchmark", "library"})
        self.assertEqual(len(skipped), 2)
        self.assertIs(cap.entries(self.config)["library"], cap.CATALOG["library"])
        self.assertNotIn(self.key, cap.runtime_settings(self.config, "p")["skills"])
        self.layer[self.key] = {"enabled": True}
        cap.save_profiles(self.root, self.config)
        entry = enabled_skills(self.root)[self.key]
        self.assertIn("成功加载", skill_example(entry)["output"])
        self.assertIn("逐项核对基线差异", reading_prompt(self.root, self.key, ""))
        self.assertNotIn("逐项核对基线差异", (self.root / "skills/capabilities.json").read_text())
        write_skill(self.directory, "compare-results", "新内容")
        self.assertIn("新内容", reading_prompt(self.root, self.key, ""))
        self.assertNotIn(self.key, cap.connected_skills({"codex_skills": str(self.directory / ".system")}))
        (self.root / "research-policy.json").write_text('{"global":{"skills":[]}}')
        self.assertEqual(enabled_skills(self.root), {})

    def test_mentions_are_exact_and_respect_the_allowlist(self):
        methods = cap.connected_skills(self.config)
        for question in ("用$compare-results评估论文", "用 $compare-results。"):
            self.assertEqual(codex_skills.mentions(question, methods, [self.key]), [self.key])
            self.assertEqual(codex_skills.mentions(question, methods, []), [])
        for question in ("$compare-results-long", "$compare-results$", "compare-results"):
            self.assertEqual(codex_skills.mentions(question, methods, None), [])

    def test_missing_source_and_revocation(self):
        self.layer[self.key] = {"enabled": True}
        cap.save_profiles(self.root, self.config)
        settings = cap.runtime_settings(self.config, "p")
        check = cap.live_guard(self.root, "p", {}, settings, lambda: True)
        self.assertTrue(check())
        del self.config["codex_skills"]
        cap.save_profiles(self.root, self.config)
        self.assertFalse(check())
        with self.assertRaises(ValueError):
            reading_prompt(self.root, self.key, "")
        self.assertTrue((self.skill / "SKILL.md").is_file())
        self.assertEqual(cap.connected_skills({"codex_skills": str(self.root / "missing")}), {})

    def test_research_routes_mentions_and_applies_project_limits(self):
        self.layer[self.key] = {"enabled": True}
        for enabled in (True, False):
            self.config["layers"]["project:p"] = {self.key: {"enabled": enabled}}
            settings = cap.runtime_settings(self.config, "p", {self.key: {"enabled": True}})
            policy = cap.authorize_run(settings, resolve(), [], False, False, self.fail)
            source = dict(id="data", kind="text", title="alpha.csv", text="alpha,score\na,3\nb,5")
            run = prepare_run({"id": "p"}, [source], "仅本地 用 $compare-results 统计 alpha 平均值",
                              {"model": "fake"}, policy=policy)
            limit = RunLimit()
            limit.capabilities = settings
            calls = []

            def model(config, key, messages, **kw):
                calls.append(str(messages))
                if len(calls) == 1:
                    return json.dumps(dict(source="library", domain_skills=[] if enabled else [self.key]))
                return "结果【E1】"

            status, _ = execute(run, [source], {"model": "fake"}, "", "dark", limit, lambda *_: None, model=model)
            self.assertEqual(status, "已完成")
            self.assertEqual(len(calls), 2)
            self.assertNotIn("逐项核对基线差异", calls[0])
            self.assertEqual("逐项核对基线差异" in calls[1], enabled)
            self.assertEqual(self.key in run["domain_skill_ids"], enabled)
