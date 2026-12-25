"""End-to-end request budgets and version-scoped reuse without live model calls."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import fitz

from paperreader.research_agent.memory import navigation_leads
from paperreader.research_agent.operations import RunLimit
from paperreader.research_agent.paper_reading import Paper, PaperCache
from paperreader.research_agent.service import execute_run, prepare_run, snapshot
from paperreader.research_agent.workflow import execute


class EfficiencyTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "data.pdf"
        self.write_pdf("incremental delta updates")
        self.sources = [dict(id="a", title="Delta", kind="paper", path=str(self.path))]
        self.space = dict(id="efficiency", runs=[])
        self.addCleanup(PaperCache.discard, self.space["id"])
        self.config = dict(model="offline")
        self.calls = []
        self.extra = False
        self.limit = RunLimit()

    def write_pdf(self, text):
        with fitz.open() as doc:
            doc.new_page().insert_text((40, 80), text)
            doc.new_page().insert_text((40, 80), "permission to append only")
            doc.save(self.path)

    def prepare(self, **kwargs):
        return prepare_run(self.space, self.sources, "delta updates 如何实现", self.config,
                           force_research=True, **kwargs)

    def model(self, config, key, messages, **kwargs):
        system, prompt = messages[0]["content"], messages[-1]["content"]
        self.calls.append((system, prompt))
        if "仅定位用户" in system:
            return '{"source":"library","purpose":"apply"}'
        if "制定研究计划" in system:
            return json.dumps(dict(tasks=[dict(title="解析机制", question="delta", documents=[1],
                                                 reads=[dict(document=1, mode="pages", start=1)])]))
        if "评估关键主张" in system:
            self.assertIn("incremental delta", prompt)
            if self.extra and "permission to append" not in prompt:
                return json.dumps(dict(action="deepen", target=1, gap="写入权限",
                                       read=dict(ref=1, mode="pages", start=2)))
            return json.dumps(dict(action="finish", updates=[
                dict(id=1, finding="更新条目", status="足够", refs=[1, 2] if self.extra else [1])]))
        if "综合子任务结果" in system:
            return "只追加【E2】" if self.extra else "增量更新【E1】"
        if "独立审查最终草稿" in system:
            return json.dumps(dict(verdict="PASS", covers_request=True,
                                   checks=[dict(goal=1, status="met", blocks=["B1"])]))
        raise AssertionError(system[:80])

    def run_local(self, calls=5):
        run = self.prepare(policy=dict(max_model_calls=calls))
        latest = {}
        status, answer = execute(run, self.sources, self.config, "", "dark", self.limit,
                                 latest.__setitem__, model=self.model)
        self.assertEqual(status, "已完成", answer)
        workflow, evidence = latest["workflow"]
        run.update(status=status, answer=answer, evidence=evidence, workflow=workflow)
        return run

    def test_one_extra_read_adds_only_one_decision(self):
        self.extra = True
        run = self.run_local(6)
        state = run["workflow"]
        self.assertEqual(len(self.calls), 6)
        self.assertEqual(state["usage"]["model_calls"], 6)
        self.assertEqual(len(state["timing"]["requests"]), 6)
        self.assertTrue(state["timing"]["requests"][-1]["audit"])
        self.assertIn("完成", state["timing"]["stages"])
        self.assertEqual(state["tasks"][0]["cited"], [1, 2])
        self.assertEqual(state["publication"]["cited"], [2])
        self.assertEqual(state["supplement_count"], 1)
        self.assertEqual(self.calls[-2][1].count("permission to append"), 1)
        self.assertEqual(json.loads(self.calls[-1][1])["readable"], {})

    def test_cached_index_is_scoped_and_revalidated(self):
        with patch.object(Paper, "build", wraps=Paper.build) as build:
            first = self.run_local()
            self.space["runs"].append(first)
            self.limit = RunLimit()
            self.run_local()
            self.assertEqual(build.call_count, 1)
            self.assertIn("同课题历史相关页", self.calls[6][1])
            self.assertEqual(len(self.calls), 10)
            self.write_pdf("incremental delta changed")
            self.limit = RunLimit()
            self.run_local()
            self.assertEqual(build.call_count, 2)
            self.assertNotIn("同课题历史相关页", self.calls[11][1])
            self.assertNotIn("增量更新", self.calls[11][1])
            self.assertIn("delta changed", self.calls[12][1])
            self.limit = RunLimit()
            self.limit.papers.bind("efficiency", self.prepare(policy=dict(sources=[]))["scope"], [])
            self.run_local()
            self.assertEqual(build.call_count, 3)

    def test_derived_history_tracks_versions_beyond_the_context_window(self):
        first = self.run_local()
        self.space["runs"].append(first)
        for i in range(10):
            derived = self.prepare()
            derived.update(status="已完成", answer=f"沿用旧结论 {i}", evidence=[])
            self.space["runs"].append(derived)
        self.assertIn("沿用旧结论 9", self.prepare()["history"])
        self.assertNotIn(first["answer"], self.prepare()["history"])
        self.write_pdf("incremental delta changed")
        self.assertFalse(self.prepare()["conversation"])
        self.assertFalse(self.prepare(policy=dict(sources=[]))["conversation"])
        self.space["source_epochs"] = {"a": 1}
        self.assertFalse(self.prepare()["conversation"])

    def test_legacy_summary_without_dependency_metadata_uses_its_original_scope(self):
        summary = self.prepare()
        summary["scope"].pop("history_sources")
        summary.update(history="旧版上下文", status="已完成", answer="旧版转述")
        self.space["runs"].append(summary)
        self.assertIn("旧版转述", self.prepare()["history"])
        self.write_pdf("incremental delta changed")
        self.assertFalse(self.prepare()["conversation"])

    def test_deferred_validation_keeps_only_current_dependencies(self):
        chat = self.prepare()
        chat.update(status="已完成", answer="独立对话")
        self.space["runs"].append(chat)
        self.space["runs"].append(self.run_local())
        summary = self.prepare()
        summary.update(status="已完成", answer="旧资料的转述")
        self.space["runs"].append(summary)
        self.write_pdf("incremental delta changed")
        run = self.prepare(defer_versions=True)
        with patch("paperreader.research_agent.service.execute",
                   side_effect=lambda *args: execute(*args, model=self.model)):
            execute_run(run, self.sources, self.config, "", "dark", RunLimit(), lambda *_: None)
        self.assertIn("独立对话", run["history"])
        self.assertNotIn("旧资料的转述", run["history"])
        self.assertNotIn("旧资料的转述", str(self.calls[5:]))
        self.assertFalse(run["scope"]["history_sources"])

    def test_scope_removal_and_readd_cannot_restore_old_approval(self):
        old = self.run_local()
        self.space["runs"].append(old)
        self.space["source_epochs"] = {"a": 1}
        run = self.prepare(old=old)
        self.assertFalse(run["workflow"]["tasks"])
        self.assertNotIn("publication", run["workflow"])
        newer = self.prepare()
        self.assertFalse(newer["conversation"])
        self.assertFalse(newer["project_leads"])

    def test_deferred_hash_removes_changed_turn_before_first_model(self):
        old = self.run_local()
        self.space["runs"].append(old)
        self.write_pdf("incremental delta changed")
        run = self.prepare(defer_versions=True)
        self.assertTrue(run["history_versions"])
        with patch("paperreader.research_agent.service.execute",
                   side_effect=lambda *args: execute(*args, model=self.model)):
            execute_run(run, self.sources, self.config, "", "dark", RunLimit(), lambda *_: None)
        self.assertFalse(run["conversation"])
        self.assertNotIn("增量更新", run["history"])
        self.assertNotIn("同课题历史相关页", self.calls[6][1])

    def test_other_session_contributes_only_verified_navigation(self):
        old = self.run_local()
        old.update(session_id="private", answer="PRIVATE CONTENT")
        self.space["runs"].append(old)
        new = self.prepare()
        self.assertEqual(navigation_leads(new, [(1, self.sources[0])]), ["#1 p.1"])
        self.assertNotIn("PRIVATE CONTENT", str(new))
        for denied in (self.prepare(policy=dict(sources=[])), self.prepare(policy=dict(tools=[]))):
            self.assertFalse(denied["project_leads"])
        old["workflow"].pop("publication")
        self.assertFalse(self.prepare()["project_leads"])

    def test_cache_cannot_cross_project_or_content_version(self):
        scope = snapshot(self.sources, self.config, False, False, "bing")
        def lookup(project, active):
            limit = RunLimit()
            limit.papers.bind(project, active, self.sources)
            return limit.papers.lookup(self.sources[0], "delta", limit)[-1]
        self.addCleanup(PaperCache.discard, "other")
        self.assertFalse(lookup("efficiency", scope))
        self.assertTrue(lookup("efficiency", scope))
        self.assertFalse(lookup("other", scope))
        altered = deepcopy(scope)
        altered["sources"][0]["source_version_id"] = "changed"
        self.assertFalse(lookup("efficiency", altered))
        PaperCache.discard("efficiency", "a")
        self.assertFalse(lookup("efficiency", altered))

    def test_soft_deadline_uses_observed_model_times(self):
        limit = RunLimit(seconds=15)
        limit.record_call(limit.started-6, None, False, False, False)
        self.assertTrue(limit.time_for(2))
        self.assertFalse(limit.time_for(3))
        limit.check()
