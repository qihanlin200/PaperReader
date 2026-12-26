"""Offline coverage of synthesis, scoped rereads and deterministic release checks."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock

import fitz

from lumileaf.research_agent.evidence_context import evidence_view
from lumileaf.research_agent.operations import RunLimit
from lumileaf.research_agent.inquiry import apply_updates
from lumileaf.research_agent.publication import normalize_check_blocks
from lumileaf.research_agent.service import prepare_run
from lumileaf.research_agent.synthesis import decision_materials, first_passages, visible_materials
from lumileaf.research_agent.workflow import execute


class SynthesisTests(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.config = dict(model="offline")
        self.src = dict(id="a", title="Delta", kind="paper", path=str(Path(root.name)/"a.pdf"))
        with fitz.open() as doc:
            for text in ("incremental rules", "Only the curator can append entries", "unused page"):
                doc.new_page().insert_text((40, 80), text)
            doc.set_toc([[1, "Rules", 1], [1, "Permissions", 2], [1, "Other", 3]])
            doc.save(self.src["path"])
        self.sources = [self.src, dict(id="b", title="Replay", kind="text",
                                      text="Replay rejected changes before publication.")]
        self.plan = dict(delivery=dict(kind="implementation", outcome="做一个可回滚的更新器"),
                         goals=[dict(text="更新规则", kind="implementation", verify="能验证和回滚")],
                         tasks=[dict(title="找写入机制", question="incremental", query="incremental",
                                     goals=[1], depends_on=[], documents=[1],
                                     reads=[dict(document=1, mode="pages", start=1)])])
        self.limit = RunLimit()
        self.calls, self.audits = [], []
        self.recovery = None
        self.new_questions = []
        self.mechanisms = {}
        self.initial = "规则增量写入【E1】\n\n提交候选。"
        self.final = "由管理器追加【E2】，回放退化则保留旧版。"
        self.read = dict(question=1, ref="E1", mode="pages", start=2, criterion="确认写入者")
        self.rework = dict(verdict="REWORK", issues=[dict(goal=1, block="B2", reason="缺少写入权限")],
                           read=self.read)
        self.passed = dict(verdict="PASS", covers_request=True,
                           checks=[dict(goal=1, status="met", blocks=["B1", "B2"])])
        self.verdicts = [self.rework, self.passed]
        self.external = Mock(side_effect=AssertionError("unexpected external request"))

    def model(self, config, key, messages, **kwargs):
        system, prompt = messages[0]["content"], messages[-1]["content"]
        if system.startswith("你是 Answer Layout"):
            # Track research calls separately from the new presentation pass.
            return json.dumps(dict(engine="native", groups=[]))
        self.calls.append((system, prompt))
        if "仅定位用户" in system:
            reply = dict(source="mixed", purpose="apply")
        elif "制定研究计划" in system:
            reply = self.plan
        elif "研究与通用对话助手" in system:
            return "先回放【E1】" if "Replay rejected" in prompt else "增量更新【E1】"
        elif "评估关键主张" in system:
            if self.recovery and not self.state["tasks"][0]["refs"]:
                return json.dumps(dict(action="deepen", target=1, gap="缺少写入权限", query="permissions",
                                       read=self.recovery))
            refs = [task["material_view"]["visible"][0] for task in self.state["tasks"]]
            claims = [dict(task=i, claim=text, refs=[n], support="直接支持")
                      for i, (text, n) in enumerate(zip(["追加", "回放"], refs), 1)]
            reply = dict(action="finish", claims=claims, updates=[dict(id=1, status="足够", finding="追加", refs=refs,
                                                       proposal="先试写", rationale="可撤销", **self.mechanisms), *self.new_questions])
        elif "综合子任务结果" in system:
            refs = [task["cited"][0] for task in self.state["tasks"]]
            self.initial = self.initial.format(*refs)
            return self.initial
        elif "独立审查最终草稿" in system:
            self.audits.append(json.loads(prompt))
            reply = self.verdicts.pop(0)
        elif "局部修订" in system:
            self.patch = json.loads(prompt)
            reply = dict(patches=[dict(block="B2", text=self.final)])
        else:
            raise AssertionError(system[:120])
        return json.dumps(reply)

    def execute(self, **policy):
        self.run = prepare_run(dict(id="p"), self.sources, "借鉴局部更新和回放设计可回滚的规则管理器",
                               self.config, force_research=True, paper_search=True, policy=policy)
        self.state = self.run["workflow"]
        result = execute(self.run, self.sources, self.config, "", "dark", self.limit,
                         lambda *_: None, model=self.model, academic=self.external)
        self.external.assert_not_called()
        return result

    def test_first_miss_can_reopen_an_authorized_page_without_an_evidence_id(self):
        self.plan["tasks"][0]["reads"] = [dict(document=1, mode="section", query="notfoundXYZ")]
        self.recovery = dict(document=1, mode="pages", start=2)
        self.verdicts = [self.passed]
        self.assertEqual(self.execute(max_model_calls=6)[0], "已完成")
        self.assertEqual(len(self.calls), 6)
        self.assertIn("2 Permissions", self.calls[2][1])
        self.assertIn("Only the curator", self.calls[3][1])
        self.assertNotIn("unused page", self.calls[3][1])
        self.assertEqual(self.state["supplement_count"], 1)
        self.assertEqual(self.state["publication"]["cited"], [1])

    def test_missed_read_cannot_switch_to_another_paper(self):
        self.sources[1] = dict(self.src, id="b", title="Other")
        self.plan["tasks"][0]["reads"] = [dict(document=1, mode="section", query="notfoundXYZ")]
        self.recovery = dict(document=2, mode="pages", start=2)
        self.assertEqual(self.execute()[0], "未发布")
        self.assertNotIn("supplement_count", self.state)
        self.assertEqual(len(self.calls), 3)

    def test_complementary_papers_and_uncited_design_step(self):
        self.plan["tasks"].append(dict(title="找验证机制", question="Replay", goals=[1],
                                       depends_on=[], documents=[2]))
        self.verdicts = [self.passed]
        self.initial = "追加规则【E{0}】，借鉴回放【E{1}】。\n\n建议先试写，回放失败时保留旧版。"
        self.assertEqual(self.execute(), ("已完成", self.initial))
        self.assertEqual(len(self.calls), 5)
        view = self.state["delivery_view"]
        self.assertEqual(view["paragraphs"]["B1"]["sources"], ["a", "b"])
        self.assertEqual(view["paragraphs"]["B2"], dict(goals=[1], refs=[], sources=[]))
        self.assertIn("交接时机", self.calls[-2][0])
        self.assertNotIn("先试写", str(self.audits[0]["questions"]))
        self.assertCountEqual(self.audits[0]["readable"].values(), ["paper", "text"])
        self.assertEqual(view["by_goal"][0]["sources"], [[n] for n in view["paragraphs"]["B1"]["refs"]])

    def test_mechanism_handoff_preserves_facts_and_separates_design(self):
        self.plan["tasks"].append(dict(title="回放", question="Replay", goals=[1],
                                       depends_on=[], documents=[2]))
        self.mechanisms = dict(mechanisms=[
            dict(ref=1, step="生成差异", input="规则", output="变更集", reason="避免全量重写",
                 parameter="每次一条", basis="限制影响范围"),
            dict(ref=2, step="回放", input="变更集", output="回放结果", requires="保留历史版本")],
            links=[{"kind": "compose", "from": 1, "to": 2, "handoff": "提交前回放变更集",
                    "condition": "版本相同", "fallback": "失败则保留旧版", "test": "注入失败样本"}])
        self.verdicts = [self.passed]
        self.initial = "增量更新【E{0}】，回放【E{1}】。\n\n建议提交前先回放。"
        self.assertEqual(self.execute(max_model_calls=5)[0], "已完成")
        self.assertEqual(len(self.calls), 5)
        self.assertIn("mechanisms", self.calls[2][0])
        group = self.state["delivery_view"]["by_goal"][0]
        self.assertEqual(group["mechanisms"][0]["basis"], "限制影响范围")
        self.assertEqual(group["links"][0]["kind"], "compose")
        self.assertEqual(self.calls[-2][1].count("提交前回放变更集"), 1)
        self.assertIn("避免全量重写", self.calls[-2][1])
        self.assertNotIn("避免全量重写", self.calls[-1][1])

    def test_mechanisms_follow_visibility_scope_and_withdrawal(self):
        state = dict(purpose="apply", requirements=[dict(id=1, kind="implementation")],
                     tasks=[dict(goals=[1], answer="", refs=[1,2,3,4,5], status="已完成")],
                     questions=[dict(id=1, goal=1, required=True, status="未查", refs=[], version=0)])
        evidence = [dict(id=n, text="x") for n in ("a","b","a","c","d")]
        evidence[3]["level"] = "题录"
        row = dict(id=1, status="足够", finding="机制", refs=[1,2,3],
                   mechanisms=[dict(ref=1, step="生成", output="候选", parameter="k=2"),
                               dict(ref=2, step="检查"), dict(ref=3, step="说明"),
                               dict(ref=4, step="题录不可用"), dict(ref=5, step="未读原文")],
                   links=[{"from":1, "to":2, "kind":"compose", "handoff":"发送候选"},
                          {"from":1, "to":3, "kind":"alternative", "condition":"同源"},
                          {"from":1, "to":5, "kind":"adapt", "handoff":"未读"}])
        apply_updates(state, dict(updates=[row]), evidence, {1,2,3,4}, {})
        groups = decision_materials(state, evidence)
        group = visible_materials(groups, {1,2,3,4,5})[0]
        self.assertEqual([m["ref"] for m in group["mechanisms"]], [1,2,3])
        self.assertNotIn("basis", group["mechanisms"][0])
        self.assertEqual([edge["kind"] for edge in group["links"]], ["verify"])
        self.assertEqual(group["links"][0]["missing"], ["condition", "input"])
        self.assertNotIn("links", visible_materials(groups, {1})[0])
        apply_updates(state, dict(updates=[dict(id=1, withdraw=True, effect="假设失效", status="不足")]),
                      evidence, {1,2,3}, {})
        self.assertNotIn("mechanisms", state["questions"][0])
        self.assertNotIn("links", state["questions"][0])

    def test_added_question_can_be_addressed_by_a_design_step(self):
        self.new_questions = [dict(goal=1, question="写入失败后怎样恢复", effect="决定故障处理", status="不足")]
        self.initial = "规则增量写入【E1】。\n\n建议用临时版本试写，失败时回滚到旧版。"
        self.passed["checks"].append(dict(goal=2, status="met", blocks=["B2"]))
        self.verdicts = [self.passed]
        self.assertEqual(self.execute(max_model_calls=5), ("已完成", self.initial))
        self.assertEqual(self.audits[0]["goals"][1]["parent"], 1)
        self.assertEqual(self.state["delivery_view"]["paragraphs"]["B2"]["goals"], [1, 2])
        self.assertEqual(len(self.calls), 5)

    def test_added_question_can_be_explicitly_delivered_as_missing(self):
        self.new_questions = [dict(goal=1, question="如何回滚", effect="决定故障处理", status="不足")]
        self.verdicts = [dict(verdict="LIMITED", approved_blocks=["B1"], checks=[
            dict(goal=1, status="met", blocks=["B1"]), dict(goal=2, status="missing", blocks=[])])]
        self.assertEqual(self.execute(max_model_calls=5)[0], "部分完成")
        self.assertIn("如何回滚", self.state["gap"])
        self.assertEqual(len(self.calls), 5)

    def test_new_required_question_can_use_the_existing_repair_path(self):
        self.new_questions = [dict(goal=1, question="谁可以写入", effect="决定权限", status="不足")]
        self.rework["issues"][0]["goal"] = self.read["question"] = 2
        self.passed["checks"].append(dict(goal=2, status="met", blocks=["B2"]))
        self.assertEqual(self.execute(max_model_calls=7)[0], "已完成")
        self.assertIn("谁可以写入", str(self.patch["contract"]["goals"]))
        self.assertEqual(self.state["review_read"]["question"], 2)
        self.assertEqual(len(self.calls), 6)

    def test_horizontal_read_keeps_both_sides_under_a_tight_budget(self):
        rows = [dict(id=i, kind="paper", text="x"*90) for i in ("a", "b", "b")]
        tasks = [dict(collect_only=True, status="已完成", answer="", cited=[1]),
                 dict(collect_only=True, status="已完成", answer="", compare_with=1,
                      material_view=dict(ranked=[2, 3]))]
        _, view = evidence_view(dict(tasks=tasks, batch=[2]), rows, lambda *_: None, budget=240)
        self.assertEqual(view["visible"], [2, 1])
        self.assertEqual(view["skipped"], [3])

    def test_balanced_passages_keep_distinct_sources_and_exclude_abstracts(self):
        evidence = [dict(id=i, text="x"*90, kind="paper") for i in ("a", "a", "b", "c")]
        evidence[3]["level"] = "摘要"
        state = dict(requirements=[dict(id=1)], tasks=[dict(goals=[1], answer="【E1】【E2】【E3】【E4】")])
        groups = decision_materials(state, evidence)
        _, view = evidence_view(state, evidence, lambda *_: None, budget=240, first=first_passages(groups))
        self.assertEqual(view["visible"], [1, 3])
        self.assertEqual(visible_materials(groups, set(view["visible"]))[0]["sources"], [[1], [3]])

    def test_one_local_read_then_patch_without_recheck(self):
        result = self.execute(max_model_calls=7)
        self.assertEqual(result, ("已完成", "规则增量写入【E1】\n\n" + self.final))
        self.assertEqual(len(self.calls), 6)
        self.assertEqual(self.state["supplement_count"], 1)
        self.assertEqual(self.state["review_read"]["used"], [2])
        self.assertIn("Only the curator", self.patch["evidence"])
        self.assertNotIn("unused page", self.patch["evidence"])
        self.assertEqual(self.patch["editable"], ["B2"])
        self.assertEqual(self.patch["additional_read"]["refs"], [2])
        self.assertEqual(len(self.audits), 1)
        self.assertEqual(self.state["revision_history"][0]["blocks"], [2])
        self.assertEqual(self.state["publication"]["verdict"], "REVISED")
        self.assertEqual(self.state["publication"]["cited"], [1, 2])
        self.assertEqual(self.state["revision_history"][0]["new_refs"], [2])

    def test_out_of_scope_read_is_not_dispatched(self):
        self.read.update(ref="E2", mode="search", query="Replay")
        self.assertEqual(self.execute()[0], "未发布")
        self.assertNotIn("supplement_count", self.state)
        self.assertEqual(len(self.calls), 5)

    def test_local_repair_does_not_spend_a_read(self):
        self.rework.pop("read")
        self.final = "建议先试写，回放失败回滚。"
        self.assertEqual(self.execute(max_supplements=0)[0], "已完成")
        self.assertNotIn("review_read", self.state)
        self.assertIn("incremental rules", self.patch["evidence"])
        self.assertEqual(len(self.calls), 6)

    def test_changed_source_prevents_repair(self):
        self.limit.current_scope = Mock(side_effect=[True, False])
        self.assertEqual(self.execute()[0], "未发布")
        self.assertNotIn("publication", self.state)
        self.assertEqual(len(self.calls), 5)

    def test_scope_cannot_turn_solution_into_paper_audit(self):
        self.read["gap_kind"] = "paper_review"
        self.final = "建议由管理器追加，回放失败时回滚。"
        self.assertEqual(self.execute()[0], "已完成")
        self.assertNotIn("review_read", self.state)
        self.assertNotIn("supplement_count", self.state)
        self.assertIn("缺少写入权限", str(self.patch["issues"]))
        self.assertEqual(len(self.calls), 6)

    def test_irrelevant_audit_alone_needs_independent_approval_without_rewriting(self):
        self.rework["issues"][0]["reason"] = "论文缺少单项消融"
        self.read["criterion"] = "核查论文实验是否充分"
        self.assertEqual(self.execute(max_model_calls=6)[0], "未发布")
        self.assertNotIn("supplement_count", self.state)
        self.assertNotIn("revision_count", self.state)
        self.assertEqual(len(self.audits), 1)
        self.assertEqual(len(self.calls), 5)

    def test_omitting_paper_audit_does_not_authorize_publication(self):
        self.rework["issues"][0]["reason"] = "缺少单项消融"
        self.read["gap_kind"] = "paper_review"
        self.assertEqual(self.execute(max_model_calls=5)[0], "未发布")
        self.assertNotIn("publication", self.state)
        self.assertEqual(len(self.calls), 5)

    def test_missing_section_does_not_promote_rework_to_limited(self):
        self.read.update(mode="section", query="totally missing section")
        status, message = self.execute()
        self.assertEqual(status, "未发布")
        self.assertNotIn("规则增量写入", message)
        self.assertEqual(self.state["review_read"]["refs"], [])
        self.assertNotIn("publication", self.state)
        self.assertEqual(len(self.calls), 5)

    def test_no_second_read_after_recheck(self):
        self.verdicts[1] = dict(verdict="REWORK", issues=[dict(goal=1, block="B1", reason="遗漏版本限制")],
                                read=dict(self.read, mode="pages", start=3))
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(self.state["supplement_count"], 1)
        self.assertEqual(len(self.calls), 6)
        self.assertEqual(len(self.verdicts), 1)

    def test_last_call_is_available_for_the_only_edit(self):
        self.assertEqual(self.execute(max_model_calls=6)[0], "已完成")
        self.assertEqual(len(self.calls), 6)
        self.assertTrue(self.audits[0]["can_repair"])
        self.assertEqual(self.state["review_read"]["used"], [2])

    def test_cap_zero_forbids_supplement(self):
        self.assertEqual(self.execute(max_supplements=0)[0], "未发布")
        self.assertNotIn("review_read", self.state)

    def test_ignored_reread_cannot_be_approved(self):
        self.final = "无依据地改称允许覆盖【E1】。"
        self.assertEqual(self.execute()[0], "未发布")
        self.assertNotIn("publication", self.state)

    def test_block_number_fix_needs_no_model_call(self):
        self.passed["checks"][0]["blocks"] = [1, 2]
        self.verdicts = [self.passed]
        self.assertEqual(self.execute(max_model_calls=5)[0], "已完成")
        self.assertEqual(len(self.calls), 5)
        self.assertEqual(self.state["final_reviews"][0]["normalized"], "段落编号")
        for blocks in ([True], [0], [1, 1], ["E1"], ["B3"], ["0"], ["B1", "1"], ["3"], ["01"], ["1.0"]):
            reply = dict(checks=[dict(goal=1, blocks=blocks)])
            self.assertIs(normalize_check_blocks(reply, 2), reply)

    def test_mixed_block_strings_normalize_without_repair_or_evidence_conversion(self):
        self.passed["checks"][0]["blocks"] = ["B1", "2"]
        self.verdicts = [self.passed]
        self.assertEqual(self.execute(max_model_calls=5)[0], "已完成")
        self.assertEqual(len(self.calls), 5)
        audit = self.state["final_reviews"][0]
        self.assertEqual(audit["checks"][0]["blocks"], ["B1", "B2"])
        self.assertNotIn("correction", audit)
        reply = dict(checks=[dict(goal=1, blocks="16"), dict(goal=2, refs=["16"])])
        fixed = normalize_check_blocks(reply, 16)
        self.assertEqual(fixed["checks"][0]["blocks"], ["B16"])
        self.assertEqual(fixed["checks"][1], reply["checks"][1])
        self.assertEqual(reply["checks"][0]["blocks"], "16")
