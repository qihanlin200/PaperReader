"""Regression fixtures for page citations, local research joins and blocked batches."""
import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

import fitz

from paperreader.research_agent.decisions import advance, contract
from paperreader.research_agent.evidence_context import evidence_view
from paperreader.research_agent.implementation_sources import implementation_sources
from paperreader.research_agent.materials import normalize_page_citations
from paperreader.research_agent.nodes.plan import plan_node
from paperreader.research_agent.nodes.subtask import commit_result
from paperreader.research_agent.operations import RunLimit
from paperreader.research_agent.publication import GoalMappingError, invalid_citation_blocks, release
from paperreader.research_agent.revisions import patch_draft, review_issues
from paperreader.research_agent.service import prepare_run
from paperreader.research_agent.workflow import execute


class PageCitationTests(TestCase):
    def setUp(self):
        self.paper = dict(id="a", kind="paper", page=5, text="validation rule")

    def test_normalize_only_unambiguous_originals_in_current_view(self):
        text = "阈值【E1，p.6】，保留【E1】。理由【E1, p. 6】"
        expected = "阈值p.6【E1】，保留【E1】。理由p.6【E1】"
        for value in (text, expected):
            self.assertEqual(normalize_page_citations(value, [self.paper], {1}), expected)
        for value in ("【E1，p.5】", "p.9【E1】", "【E2，p.6】", "【E0，p.6】", "【E1，E2，p.6】",
                      "【E1，p.6，内容】", "【E1，p.6–7】", "【B1，p.6】"):
            with self.subTest(value=value):
                result = normalize_page_citations(value, [self.paper], {1})
                self.assertEqual(invalid_citation_blocks(["已知【E1】" + result], {1}), {1})
        for row in (dict(page=None), dict(kind="web"), dict(level="题录"), dict(text="")):
            result = normalize_page_citations("【E1，p.6】", [dict(self.paper, **row)], {1})
            self.assertEqual(result, "〔引用待验证〕")
        self.assertEqual(normalize_page_citations("【E1，p.6】", [self.paper], set()), "〔引用待验证〕")

    def test_page_list_is_checked_against_the_citation_group(self):
        rows = [self.paper, dict(self.paper, page=19)]
        for group in ("p.6、p.20【E1】【E2】", "p.6, p.20 【E1】 【E2】", "p.6【E1】；p.20【E2】"):
            self.assertEqual(normalize_page_citations(group, rows, {1, 2}), group)
        for group in ("p.6、p.21【E1】【E2】", "p.6、p.20【E1】", "p.6、p.20【E1】【E3】"):
            self.assertIn("〔引用待验证〕", normalize_page_citations(group, rows, {1, 2}))
        self.assertIn("〔引用待验证〕", normalize_page_citations("p.6、p.20【E1】【E2】", rows, {1}))

    def test_normalize_before_worker_numbering_changes(self):
        previous = dict(self.paper, id="b")
        task = {}
        answer = normalize_page_citations("验证【E1，p.6】", [self.paper], {1})
        commit_result(task, "已完成", answer, [self.paper], [previous])
        self.assertEqual(task["answer"], "验证p.6【E2】")
        self.assertEqual(task["cited"], [2])

    def test_bad_page_in_any_replacement_rolls_back_all_edits(self):
        state = dict(draft_blocks=["一", "只读", "三"], contract={},
                     issue_ledger=[dict(id=str(i), block=i, status="待修订") for i in (1, 3)])
        original = deepcopy(state)
        for ref in ("【E1，p.7】", "【E2，p.6】", "【E1，p.6 其他】"):
            call = Mock(return_value=json.dumps(dict(replacements=["甲【E1，p.6】", "丙" + ref])))
            self.assertIsNone(patch_draft(state, "", {1}, call, evidence=[self.paper, self.paper]))
            self.assertEqual(state, original)
        call = Mock(return_value=json.dumps(dict(replacements=["甲【E1，p.6】", "丙【E1】"])))
        self.assertEqual(patch_draft(state, "", {1}, call, evidence=[self.paper]), "甲p.6【E1】\n\n只读\n\n丙【E1】")


class RequestCalculationTests(TestCase):
    def decision(self, block, *, text="计算本地资源预算", kind="analysis", application=True):
        request = "总额度为 8,000，固定开销 200，预留 1,000，如何设置上限？"
        goals = [dict(id=1, kind=kind, text=text), dict(id=2, kind="mechanism")]
        result = dict(verdict="PASS", covers_request=True, checks=[
            dict(goal=i, blocks=[i], status="met") for i in (1, 2)])
        return release(result, goals, [block, "压缩机制【E1】"], {1}, [],
                       application=application, request=request)

    def test_calculation_uses_user_inputs_without_inventing_a_paper_reference(self):
        for block in ("可用 8000 - 200 - 1000 = 6800", "| 可用 | 8,000−1,000−200 | **6,800** |"):
            checked = self.decision(block)["checked"]
            self.assertEqual(checked[1]["refs"], [])
            self.assertTrue(checked[1]["request_calculations"][0].endswith("=6800"))
            self.assertEqual(checked[2]["refs"], [1])

    def test_reject_unverified_or_inapplicable_calculations(self):
        for block in ("8000-200=7000", "8000-500=7500", "8000-200-200=7600",
                      "8000-200=7800，但 8000-1000=6500", "固定 6,800", "8000-200=7800%"):
            with self.subTest(block=block), self.assertRaises(GoalMappingError):
                self.decision(block)
        for change in (dict(text="论文中的计算预算"), dict(text="比较两种设计"), dict(kind="mechanism"),
                       dict(kind="experiment"), dict(application=False)):
            with self.subTest(change=change), self.assertRaises(GoalMappingError):
                self.decision("8000-200=7800", **change)


class RepairContextTests(TestCase):
    def test_keep_existing_configuration_when_no_supplement_remains(self):
        intro = "Prior unrelated section. " * 80
        table = "Table 6 Runtime constants\nParameter\nValue\nNODE_LIMIT\n15,000\nunits: tokens"
        row = dict(id="a", title="System", level="原文", page=9, kind="paper", reading="section",
                   heading="Runtime configuration", text=intro+"\n"+table, block_ends=[len(intro)])
        task = dict(status="已完成", goals=[1], refs=[1], answer="", collect_only=True,
                    material_view=dict(ranked=[1], visible=[1], excerpts=[dict(ref=1, spans=[[0, 80]])]))
        state = dict(purpose="apply", tasks=[task], batch=[1], supplement_count=1,
                     requirements=[dict(id=1, text="原配置和本地参数")])
        evidence = [row]
        for stage in ("decision", "writing"):
            if stage == "writing":
                implementation_sources(state, dict(workflow_profile=dict(max_supplements=1)),
                                       [dict(kind="paper", id="a")], evidence, RunLimit(), Mock())
                self.assertEqual(state["implementation_sources"][0]["ref"], 1)
            body, view = evidence_view(state, evidence, Mock(), budget=400)
            self.assertIn(table, body)
            self.assertNotIn("Prior unrelated", body)
            self.assertEqual(view["visible"], [1])
        self.assertEqual(len(evidence), 1)
        self.assertEqual(state["supplement_count"], 1)

    def test_repair_expands_reviewer_sources_and_reserves_other_target_citations(self):
        state = dict(tasks=[], requirements=[dict(id=1, text="配置", kind="implementation", verify="能回读")],
                     final_reviews=[{}], delivery_view=dict(excerpts=[
                         dict(ref=i, spans=[[0, 10]]) for i in (1, 2, 3)]))
        issues = [dict(block=1, goal=1, reason="重读 E1 p.6，E99 和 SOME2 不是依据", suggestion="查 E1")]
        review_issues(state, dict(issues=issues), ["段落【E2】【E3】"], {1, 2, 3})
        self.assertEqual(state["issue_ledger"][0]["refs"], [1])
        rows = [dict(id=str(i), kind="paper", page=5, text=str(i)*400 + " target " + str(i))
                for i in (1, 2, 3)]
        text, view = evidence_view(state, rows, Mock(), budget=610, restrict={1, 2, 3},
                                   first=[1, 2, 3], expand=[1])
        self.assertEqual(view["visible"], [1, 2, 3])
        self.assertIn("target 1", text)
        self.assertNotIn("target 2", text)
        self.assertEqual([r["ref"] for r in view["excerpts"]], [2, 3])


class LocalDesignTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.sources = []
        for name in ("Delta", "Validate"):
            path = Path(directory.name) / (name + ".pdf")
            with fitz.open() as doc:
                doc.new_page().insert_text((36, 50), name + " original")
                doc.save(path)
            self.sources.append(dict(id=name, kind="paper", path=str(path), title=name))
        self.question = "根据资料给出可回滚方案并推演两次更新。只使用给定论文，不联网，不修改文件。"
        self.plan = dict(delivery=dict(kind="implementation", outcome="可回滚的方案"),
                         goals=[dict(text=t, verify="满足当前要求", kind="execution" if i == 4 else "implementation")
                                for i, t in enumerate(("增量机制", "验证规则", "组合方案", "推演两轮",
                                                       "遵守当前资料范围、禁网和不修改原文件的限制。"))],
                         tasks=[dict(title="增量", role="资料研究", question="Delta", goals=[1, 5],
                                     depends_on=[], documents=[1], reads=[dict(document=1, mode="pages", start=1)]),
                                dict(title="验证", role="实验核查", question="Validate", goals=[2],
                                     depends_on=[], documents=[2], reads=[dict(document=2, mode="pages", start=1)]),
                                dict(title="设计", role="交叉分析", question="定义状态机", goals=[3],
                                     depends_on=[1, 2], documents=[1, 2]),
                                dict(title="推演", role="交叉分析", question="比较第二轮基线", goals=[4],
                                     depends_on=[3], documents=[1, 2])])

    def plan_for(self, plan, purpose="apply", question=None):
        run = dict(library_only=True, question=question or self.question)
        state = dict(purpose=purpose)
        plan_node({}, run=run, state=state, publish=Mock(), emit=Mock(), sources=self.sources,
                  call=Mock(return_value=json.dumps(plan)))
        return state

    def test_local_join_writes_once_and_still_requires_independent_approval(self):
        calls = []
        def model(config, key, messages, **kwargs):
            system, prompt = messages[0]["content"], messages[-1]["content"]
            calls.append(prompt)
            if "仅定位用户" in system:
                return json.dumps(dict(source="library", purpose="apply"))
            if "制定研究计划" in system:
                return json.dumps(self.plan)
            if "评估关键主张" in system:
                self.assertIn("Delta original", prompt)
                self.assertIn("Validate original", prompt)
                self.assertIn("定义状态机", prompt)
                return json.dumps(dict(action="finish", updates=[
                    dict(id=1, finding="唯一机制说明", refs=[1], status="足够")]))
            if "综合子任务结果" in system:
                self.assertEqual(prompt.count("唯一机制说明"), 1)
                self.assertIn("比较第二轮基线", prompt)
                return "候选【E1，p.1】和验证【E2, p.1】。\n\n推演。"
            if "独立审查最终草稿" in system:
                payload = json.loads(prompt)
                self.assertEqual(payload["citations"]["B1"], ["E1", "E2"])
                self.assertNotIn("唯一机制说明", prompt)
                self.assertEqual(len(payload["goals"]), 5)
                self.assertEqual(prompt.count("推演两轮"), 1)
                return json.dumps(dict(verdict="PASS", covers_request=True, coverage=[[1], [1], [1], [2], [2]]))
            self.fail(system[:80])
        config = dict(model="offline")
        run = prepare_run(dict(id="test-local"), self.sources, self.question, config, force_research=True,
                          policy=dict(max_model_calls=5))
        status, answer = execute(run, self.sources, config, "", "dark", RunLimit(), Mock(), model=model)
        self.assertEqual((status, answer), ("已完成", "候选p.1【E1】和验证p.1【E2】。\n\n推演。"))
        state = run["workflow"]
        self.assertEqual(len(calls), 5)
        self.assertEqual(len(state["reviews"]), 1)
        self.assertEqual(len(state["final_reviews"]), 1)
        self.assertEqual(state["publication"]["cited"], [1, 2])
        self.assertEqual(len(state["tasks"]), 2)
        self.assertEqual([s["inputs"] for s in state["synthesis_steps"]], [["T1", "T2"], ["S1"]])
        self.assertEqual([s["goals"] for s in state["synthesis_steps"]], [[3], [4]])
        self.assertEqual({g for t in state["tasks"] for g in t["goals"]}, {1, 2, 3, 4, 5})

    def test_retain_required_work_and_source_boundaries(self):
        for change in (dict(web=True), dict(independent_check=True), dict(documents=[1]),
                       dict(reads=[dict(document=1, mode="pages", start=1)]), dict(depends_on=[]),
                       dict(role="反例检索"), dict(query="appendix thresholds"), dict(external_query="new evidence")):
            with self.subTest(change=change):
                plan = deepcopy(self.plan)
                plan["tasks"][2].update(change)
                self.assertEqual(len(self.plan_for(plan)["tasks"]), 4)
        for state in (self.plan_for(self.plan, "paper_review"), self.plan_for(self.plan, question="逐篇核对论文"),
                      self.plan_for(self.plan, question="请实际运行并给出结果")):
            self.assertNotIn("synthesis_steps", state)

    def test_scope_guard_never_downgrades_real_execution(self):
        for question in ("给出能执行的压缩方案", "设计方案，不需要实际运行"):
            state = dict(purpose="apply", tasks=[dict(title="任务")], requirements=[
                dict(id=1, text="仅使用这 18 篇论文，不联网，不修改原文件。", kind="execution", verify="检查资料范围")])
            contract(dict(question=question, library_only=True), state, {})
            self.assertEqual(state["requirements"][0]["kind"], "implementation")
        for question, text in (("请实际测试算法", "不联网"), ("继续", "不联网"),
                               ("如何实现", "禁止联网并复现指标"), ("如何实现", "运行实际代码")):
            state = dict(purpose="apply", tasks=[dict(title="任务")],
                         requirements=[dict(id=1, text=text, kind="execution", verify="检查")])
            contract(dict(question=question, library_only=True), state, {})
            self.assertEqual(state["requirements"][0]["kind"], "execution")

    def test_directed_lookup_retains_query_and_uses_local_collector(self):
        self.plan["tasks"][2]["query"] = "new algorithm appendix"
        state = self.plan_for(self.plan)
        self.assertEqual(state["tasks"][2]["query"], "new algorithm appendix")
        self.assertEqual(state["tasks"][2]["depends_on"], [1, 2])
        self.assertTrue(all(t["collect_only"] for t in state["tasks"]))
        self.plan["tasks"][2]["independent_check"] = True
        self.assertFalse(self.plan_for(self.plan)["combined_reading"])

    def test_blocked_chain_does_not_launch_a_decision_for_an_empty_batch(self):
        state = self.plan_for(self.plan, "paper_review")
        state["reviews"] = [{}]
        state["tasks"][0]["status"] = "部分完成"
        state["tasks"][1]["status"] = "已完成"
        self.assertFalse(advance(state, {}, Mock(), None))
        self.assertEqual([t["status"] for t in state["tasks"][2:]], ["受阻", "受阻"])
        self.assertNotIn("next_tasks", state["reviews"][0])
