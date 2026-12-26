"""Offline execution checks for the desktop capability settings."""
from dataclasses import asdict
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from lumileaf.research_agent import capabilities as cap
from lumileaf.research_agent.local_tools import column_summary
from lumileaf.research_agent.operations import RunLimit
from lumileaf.research_agent.policy import resolve
from lumileaf.research_agent.service import prepare_run
from lumileaf.research_agent.workflow import execute


class CapabilityTests(unittest.TestCase):
    def test_runtime_capabilities_are_listed(self):
        # OpenAPI is a transport. Imported operations have individual catalog cards.
        self.assertEqual(len(cap.CATALOG), len(cap.BUILTINS))
        self.assertEqual({path.parent for path in cap.agent_skills.BUNDLED.glob("*/SKILL.md")},
                         {cap.method_folder(a.id) for a in cap.BUILTINS if a.skill})
        self.assertEqual((cap.LIVE_TOOLS - {"openapi"}) | set(cap.SYSTEM_CATEGORIES) | {cap.MCP_SERVER},
                         {a.id for a in cap.BUILTINS if a.system or (not a.skill and not a.preview)})
        for entry in cap.BUILTINS:
            self.assertFalse(set(entry.deps.split()) - cap.CATALOG.keys(), entry.id)
        self.assertEqual(set(cap.CATALOG["answer_layout"].deps.split()), set(cap.REPORT_TOOLS))

    def test_report_tools_respect_approval_and_project_restrictions(self):
        self.global_settings["local.quarto"] = dict(ask=True)
        self.topic["local.visual_explainer"] = dict(enabled=False)
        settings = cap.runtime_settings(self.config, "p", {"local.visual_explainer": dict(enabled=True)})
        requests = []
        policy = cap.authorize_run(settings, resolve(), [], False, False, lambda a: requests.append(a.id))
        self.assertEqual(requests, ["local.quarto"])
        self.assertEqual(cap.report_tools(policy), {"local.mer"})
        self.assertEqual(cap.report_access(self.config, "p", resolve()), {"local.mer", "local.quarto"})
        self.assertEqual(cap.report_access(self.config, "p", resolve({"local_tools": []})), set())

    def test_legacy_report_recovers_only_planned_automatic_output_tools(self):
        legacy = ["local.pdf", "local.table", "local.chart", "local.html",
                  "local.check", "local.stat", "local.mer"]
        run = dict(policy=resolve(dict(local_tools=legacy)), answer_layout={"blocks": ["结论"]},
                   trace=[["time", "排版选择 · Visual Explainer 论文引用分布、Quarto 目录与章节"]])
        self.assertEqual(cap.saved_report_tools(run, set(cap.REPORT_TOOLS)), set(cap.REPORT_TOOLS))
        self.assertEqual(cap.saved_report_tools(run, {"local.quarto"}), {"local.mer", "local.quarto"})
        self.assertEqual(run["policy"]["local_tools"], sorted(legacy))
        for restrictions in (dict(skills=[]), dict(local_tools=[]), dict(tools=[])):
            run_copy = dict(run, policy=dict(run["policy"], **restrictions))
            self.assertFalse(cap.saved_report_tools(run_copy, set(cap.REPORT_TOOLS)) - {"local.mer"})
        run["trace"] = []
        self.assertEqual(cap.saved_report_tools(run, set(cap.REPORT_TOOLS)), {"local.mer"})

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = cap.load_profiles(self.root)
        self.global_settings = self.config["layers"]["global"] = {}
        self.topic = self.config["layers"]["project:p"] = {}

    def test_system_skills_ignore_old_switch_settings_but_respect_run_policy(self):
        system = set(cap.SYSTEM_CATEGORIES)
        for key in system:
            self.global_settings[key] = {"enabled": False}
            self.topic[key] = {"enabled": False}
        settings = cap.runtime_settings(self.config, "p", {"library_qa": {"enabled": False}})
        self.assertTrue(system.issubset(settings["skills"]))
        self.assertFalse(system.intersection(settings["methods"]))
        restricted = cap.authorize_run(settings, resolve({"skills": ["library_qa"]}), [], False, False, self.fail)
        self.assertEqual(restricted["skills"], ["library_qa"])

    def test_disabled_parent_cannot_be_overridden(self):
        self.global_settings["web"] = {"enabled": False}
        self.topic["web"] = {"enabled": True}
        self.topic["method.impl"] = {"enabled": False}
        settings = cap.runtime_settings(self.config, "p", {"method.impl": {"enabled": True}})
        self.assertNotIn("web", settings["tools"])
        self.assertNotIn("method.impl", settings["skills"])
        self.assertIn("method.impl", cap.runtime_settings(self.config, "other")["skills"])
        limited = cap.authorize_run(settings, resolve({"skills": [], "tools": []}), [], True, True, self.fail)
        self.assertEqual(limited["skills"], [])
        self.assertEqual(limited["tools"], [])

    def test_interactive_permission_and_live_revocation(self):
        self.global_settings["crossref"] = dict(ask=True)
        self.topic["crossref"] = dict(ask=False)
        self.topic["local.pdf"] = dict(enabled=False)
        cap.save_profiles(self.root, self.config)
        settings = cap.runtime_settings(cap.load_profiles(self.root), "p")
        requests = []
        policy = cap.authorize_run(settings, resolve(), [{"id": "a", "kind": "paper"}],
                                   True, False, lambda a: requests.append(a.id))
        self.assertEqual(requests, ["crossref"])
        self.assertNotIn("crossref", policy["tools"])
        self.assertEqual(policy["sources"], [])
        guard = cap.live_guard(self.root, "p", {}, settings, lambda: True)
        self.assertTrue(guard())
        self.global_settings["library"] = dict(enabled=False)
        cap.save_profiles(self.root, self.config)
        self.assertFalse(guard())

    def test_legacy_mcp_approval_and_custom_http_cannot_be_dispatched(self):
        self.global_settings["mcp.git"] = dict(connected=True, enabled=True, grant=["搜索源码~search_code"])
        profile = cap.Entry("user." + "a"*32, "tool", "检索", "自定义", "link", False,
                            "查论文", "q|JSON|只读", address="https://example.org/query")
        self.config["custom"][profile.id] = asdict(profile)
        self.global_settings[profile.id] = dict(enabled=True)
        cap.save_profiles(self.root, self.config)
        settings = cap.runtime_settings(cap.load_profiles(self.root), "p")
        self.assertNotIn(profile.id, settings["tools"])
        self.assertNotIn("mcp.git", settings["tools"])
        self.assertNotIn("example.org", str(settings))

    def test_custom_skill_is_loaded_only_on_selection_and_respects_restrictions(self):
        entry = cap.Entry("user." + "b"*32, "method", "复查", "测试", "edit", False,
                          "检查这组成绩", "必须展示累计差异|提供反例")
        self.config["custom"][entry.id] = asdict(entry)
        self.global_settings[entry.id] = dict(enabled=True, preferred=True)
        cap.save_profiles(self.root, self.config)
        for enabled in (True, False):
            settings = cap.runtime_settings(cap.load_profiles(self.root), "p", {entry.id: dict(enabled=enabled)})
            policy = cap.authorize_run(settings, resolve(), [], False, False, self.fail)
            source = dict(id="data", kind="text", title="alpha.csv", text="alpha,score\na,3\nb,5")
            run = prepare_run({"id": "p"}, [source], "仅本地 统计 alpha 平均值", {"model": "fake"}, policy=policy)
            limit = RunLimit()
            limit.capabilities = settings
            calls = []

            def model(config, key, messages, **kw):
                calls.append(str(messages))
                if len(calls) == 1:
                    return json.dumps(dict(source="library", domain_skills=[entry.id]))
                return "结果【E1】"

            status, _ = execute(run, [source], {"model": "fake"}, "", "dark", limit, lambda *_: None, model=model)
            self.assertEqual(status, "已完成")
            self.assertEqual(len(calls), 2)
            self.assertEqual("匹配时优先" in calls[0], enabled)
            self.assertNotIn("累计差异", calls[0])
            self.assertEqual("累计差异" in calls[1], enabled)
            self.assertIn("score 均值 4", calls[1])

    def test_incomplete_table_does_not_produce_false_statistics(self):
        for text in ("a,b\n1,2\n3", "a,b\nword,nan", "a,a\n1,2", ""):
            self.assertIsNone(column_summary(dict(title="data.csv", text=text), "统计"))

    def test_pdf_table_retains_page_and_bounds_and_can_be_switched_off(self):
        import fitz
        from lumileaf.research_agent.operations import find_passages

        path = self.root / "grid.pdf"
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((50, 48), "Table 1: response time (ms)")
            page.insert_text((50, 202), "Note: median across runs.")
            for x in (50, 150, 250):
                page.draw_line((x, 60), (x, 180))
            for y in (60, 100, 140, 180):
                page.draw_line((50, y), (250, y))
            for i, value in enumerate(("label", "score", "A", "15", "B", "20")):
                page.insert_text((60 + i % 2 * 100, 80 + i // 2 * 40), value)
            doc.save(path)
        limit = RunLimit()
        source = {"kind": "paper", "path": str(path)}
        query = "提取第 1 页表格 score"
        self.assertFalse(any(x.get("table") for x in find_passages(source, query, limit)))
        limit.local_tools = ["local.table"]
        row = find_passages(source, query, limit)[0]
        self.assertTrue(row["table"])
        self.assertEqual(row["page"], 0)
        self.assertIn("A\t15", row["text"])
        self.assertTrue(row["text"].startswith("Table 1: response time (ms)"))
        self.assertTrue(row["text"].endswith("Note: median across runs."))
        self.assertEqual(len(row["rects"][0]), 4)

    def test_unrelated_new_grant_does_not_stop_or_expand_active_run(self):
        settings = cap.runtime_settings(self.config, "p")
        guard = cap.live_guard(self.root, "p", {}, settings, lambda: True)
        self.assertTrue(guard())
        self.global_settings["method.debug"] = dict(enabled=True)
        cap.save_profiles(self.root, self.config)
        self.assertTrue(guard())
        self.assertNotIn("method.debug", settings["methods"])
