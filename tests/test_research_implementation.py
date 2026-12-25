"""Offline regressions for implementation questions and source-bound writing."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

import fitz

from paperreader.research_agent.evidence_context import evidence_view
from paperreader.research_agent.implementation_sources import implementation_sources
from paperreader.research_agent.inquiry import apply_updates, reading_guide
from paperreader.research_agent.nodes.evaluate import evaluate_node
from paperreader.research_agent.operations import RunLimit
from paperreader.research_agent.synthesis import decision_materials, first_passages, visible_materials


class ImplementationTests(TestCase):
    def setUp(self):
        self.emit = Mock()
        question = dict(id=1, goal=1, question="参数", required=True, refs=[], against=[], status="未查", version=0)
        self.task = dict(title="method", goals=[1], refs=[1], status="已完成", answer="操作【E1】",
                         query="incremental updates reflection iterations", question="参数", documents=["a"])
        self.state = dict(purpose="apply", goal="如何实现", requirements=[
            dict(id=1, kind="implementation", text="参数设置", status="待审查")], questions=[question],
            tasks=[self.task], reviews=[], decisions=[])
        self.evidence = [dict(id=s, title="method", text="step", kind="paper", page=i)
                         for i, s in enumerate("aab")]

    def update(self, visible=(1, 2, 3), **row):
        review = {}
        apply_updates(self.state, dict(updates=[dict(id=1, status="足够", **row)]),
                      self.evidence, set(visible), review)
        return self.state["questions"][0], review

    def test_selective_cues(self):
        self.assertIn("下一次使用", reading_guide(self.state, "如何实现迭代"))
        self.assertNotIn("反馈归因", reading_guide(self.state, "只问发布和回滚"))
        self.assertFalse(reading_guide(dict(purpose="paper_review"), "是否证明了更新效果"))

    def test_reference_recovery_and_diagnostics(self):
        q, review = self.update(finding="步骤【E2】")
        self.assertEqual((q["status"], q["refs"]), ("足够", [2]))
        self.assertEqual(review["diagnostics"][0]["reasons"], ["行内引用补全"])
        q, _ = self.update(finding="步骤", refs=["E2"], against=["E1"])
        self.assertEqual((q["refs"], q["against"]), ([2], [1]))
        for fields, reason in [
                (dict(finding="步骤"), "缺少必要字段"),
                (dict(finding="步骤【E2】", refs=[1]), "行内引用与编号不一致"),
                (dict(finding="步骤", refs=["E3"]), "原文未展开"),
                (dict(finding="步骤", refs=[1, 3]), "原文未展开"),
                (dict(finding="步骤", refs=["2"]), "编号无效")]:
            q, review = self.update(visible=(1, 2), **fields)
            self.assertEqual(q["status"], "不足")
            self.assertIn(reason, review["diagnostics"][0]["reasons"])
            if "refs" in fields:
                self.assertEqual(q["refs"], [])
        self.evidence[1]["level"] = "题录"
        q, review = self.update(finding="步骤", refs=["E2"])
        self.assertIn("非原文", review["diagnostics"][0]["reasons"])

    def decide(self, call):
        reviews = self.state["reviews"]
        reviews.append(dict(id=str(len(reviews)+1), batch=[1]))
        evaluate_node({}, state=self.state, evidence=self.evidence, call=call, emit=self.emit)
        return reviews[-1]

    def test_decision_reuse_requires_unchanged_inputs(self):
        call = Mock(return_value=json.dumps(dict(action="finish", updates=[
            dict(id=1, status="足够", finding="步骤", refs=["E1"])])))
        self.decide(call)
        self.assertEqual(self.decide(call)["reused"], "1")
        self.assertEqual(call.call_count, 1)
        self.task["answer"] = "新结果【E2】"
        self.assertEqual(self.decide(call)["delta"]["tasks"], [1])
        self.state["focus"] = "局部问题"
        self.assertIn("request", self.decide(call)["delta"]["changes"])
        self.state["conflicts"] = [dict(task=1, refs=[2], claim="不兼容")]
        self.assertIn("conflicts", self.decide(call)["delta"]["changes"])
        self.evidence[1]["text"] = "changed"
        self.assertEqual(self.decide(call)["delta"]["materials"], [2])
        self.assertEqual(call.call_count, 5)

    def test_missed_section_replaces_old_full_window(self):
        self.evidence[0]["text"] = "A" * 23900
        self.evidence[1].update(text="target " * 100, heading="Incremental Updates",
                                reading="section", priority=(0, 0))
        self.task.update(refs=[1, 2], material_view=dict(visible=[1], skipped=[2], omitted_pages="p.2"))
        call = Mock(return_value=json.dumps(dict(action="finish", target=1, gap="incremental updates")))
        self.assertNotIn(2, self.decide(call)["visible"])
        self.assertIn(2, self.decide(call)["delta"]["materials"])
        self.assertIn("target ", call.call_args.args[1])

    def test_same_page_steps_and_basis_on_another_page(self):
        self.update(finding="两步", refs=["E1", "E2", "E3"], mechanisms=[
            dict(ref="E1", step="定位", failure_point="第二轮", wrong_action="重置", correction="保留",
                 principle="增量写", parameter="k", basis_ref="E2", basis="配置【E2】"),
            dict(ref="E1", step="提交", next_use="检索", parameter="m", basis_ref="E3", basis="跨论文")])
        groups = decision_materials(self.state, self.evidence)
        steps = visible_materials(groups, {1, 2, 3})[0]["mechanisms"]
        self.assertEqual([m["step"] for m in steps], ["定位", "提交"])
        self.assertEqual(steps[0]["basis_ref"], 2)
        self.assertEqual(steps[0]["principle"], "增量写")
        self.assertNotIn("basis", steps[1])
        self.assertNotIn("basis", visible_materials(groups, {1})[0]["mechanisms"][0])
        self.assertIn(2, first_passages(groups))

    def indexed(self, pages):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        source = dict(id="a", kind="paper", title="method", path=str(Path(root.name)/"method.pdf"))
        with fitz.open() as doc:
            for text in pages:
                doc.new_page().insert_text((25, 50), text)
            doc.save(source["path"])
        limit = RunLimit()
        rows, _, _ = limit.papers.lookup(source, "", limit, [dict(mode="pages", start=1, end=1)])
        self.evidence = [dict(rows[0], id="a", title="method", kind="paper")]
        return source, limit

    def test_configuration_and_failure_lesson_reach_writer_with_page_numbers(self):
        source, limit = self.indexed([
            "Figure 2: example\nHOLD_LAST = 2\nFailure point, flawed action, what should be done, general principle.",
            "Default configuration\nCOMPRESS_HOLD_LAST (5) keeps recent context.",
            "Table 7: Runtime configuration\nParameter Value\nCOMPRESS_HOLD_LAST 5"])
        implementation_sources(self.state, {}, [source], self.evidence, limit, self.emit)
        groups = decision_materials(self.state, self.evidence)
        text, view = evidence_view(self.state, self.evidence, self.emit, first=first_passages(groups))
        records = visible_materials(groups, set(view["visible"]))[0]["locators"]
        self.assertEqual({r["page"] for r in records}, {1, 2, 3})
        self.assertTrue(any(r["kind"] == "失败经验" for r in records))
        for value in ("HOLD_LAST = 2", "HOLD_LAST 5", "flawed action", "general principle"):
            self.assertIn(value, text)
        self.assertEqual(self.state["supplement_count"], 1)
        implementation_sources(self.state, {}, [source], self.evidence, limit, self.emit)
        self.assertEqual(len(self.evidence), 3)

    def test_no_search_without_allowance_or_outside_scope(self):
        source, limit = self.indexed(["Figure 1\nKEEP_TURNS = 2", "Configuration\nKEEP_TURNS = 5"])
        for run, auth in [(dict(policy=dict(max_supplements=0)), [source]), ({}, []),
                          (dict(question="只读第1页"), [source])]:
            state = dict(self.state)
            implementation_sources(state, run, auth, self.evidence, limit, self.emit)
            self.assertEqual(len(self.evidence), 1)

    def test_experiments_keep_separate_pages_and_settings(self):
        source, limit = self.indexed(["Incremental updates and reflection iterations.",
                                     "Table 18: Ablation on incremental updates\nWith 70.3 Without 56.9",
                                     "Table 19: Effect of reflection iterations\n3 65.8\n5 67.6"])
        implementation_sources(self.state, {}, [source], self.evidence, limit, self.emit)
        labels = {x["page"]: x["label"] for x in self.state["implementation_sources"]}
        self.assertIn("Table 18", labels[2])
        self.assertIn("Table 19", labels[3])
