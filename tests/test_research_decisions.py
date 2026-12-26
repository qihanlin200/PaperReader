"""Exercise real scheduling and publication with deterministic offline decision responses."""
from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import Mock

from lumileaf.research_agent.execution_path import execution_path
from lumileaf.research_agent.inquiry import apply_updates
from lumileaf.research_agent.interactions import receive
from lumileaf.research_agent.operations import RunLimit
from lumileaf.research_agent.service import prepare_run
from lumileaf.research_agent.workflow import execute


def sufficient(number=1, ref=1):
    return dict(id=number, status="足够", finding="可回放的局部写入", refs=[ref])


def supported(task=1, ref=1):
    return dict(task=task, claim="局部更新", refs=[ref], support="直接支持")


class ResearchDecisionTests(TestCase):
    def setUp(self):
        self.sources = [
            dict(id="a", title="Delta", kind="text", text="delta adds new entries.\n" + "\n"*5 +
                 "permission: no removal in this sample."),
            dict(id="b", title="Archive", kind="text", text="archive preserves full history."),
        ]
        self.config = dict(model="offline")
        self.limit = RunLimit()
        self.run = prepare_run(dict(id="project"), self.sources, "如何实现局部更新", self.config,
                               force_research=True)
        self.plan = dict(frame=dict(decision="判断如何写入", assumptions=["可以回放"]),
                         goals=[dict(text="更新机制", verify="能演示一次写入", kind="implementation")],
                         tasks=[dict(title="找机制", question="delta", query="delta", goals=[1],
                                     documents=[1], depends_on=[])])
        self.events, self.prompts, self.workers, self.decisions = [], [], [], []
        self.scope = []
        self.checks = [dict(goal=1, status="met", blocks=["B1"])]
        self.source = "library"
        self.purpose = None
        self.external = Mock(return_value=[])
        self.state = self.run["workflow"]
        self.on_decide = None
        self.on_worker = None
        self.on_event = None

    def add_child(self, title="cost"):
        self.plan["tasks"].append(dict(title=title, question=title, query=title, goals=[1],
                                       documents=[1], depends_on=[1]))

    def model(self, config, key, messages, **kwargs):
        system, prompt = messages[0]["content"], messages[-1]["content"]
        if system.startswith("你是 Answer Layout"):
            # Track research calls separately from the new presentation pass.
            return json.dumps(dict(engine="native", groups=[]))
        self.prompts.append((system, prompt))
        if "仅定位用户" in system:
            return json.dumps(dict(source=self.source, documents=self.scope, purpose=self.purpose))
        if "制定研究计划" in system:
            return json.dumps(self.plan)
        if "研究与通用对话助手" in system:
            self.workers.append(prompt)
            if self.on_worker:
                self.on_worker()
            return "发现【E1】"
        if "评估关键主张" in system:
            if self.on_decide:
                self.on_decide()
            return json.dumps(self.decisions.pop(0))
        if "针对补查缺口" in system:
            return "查到限制【E2】"
        if "综合子任务结果" in system:
            return "建议【E1】"
        if "独立审查最终草稿" in system:
            return json.dumps(dict(verdict="PASS", covers_request=True,
                                   checks=self.checks))
        raise AssertionError(system[:80])

    def execute(self):
        def emit(kind, value):
            self.events.append((kind, value))
            if self.on_event:
                self.on_event(kind, value)
        return execute(self.run, self.sources, self.config, "", "dark", self.limit, emit, model=self.model,
                       academic=self.external)

    def test_withdrawal_invalidates_completed_findings_and_dependent_answers(self):
        self.purpose = "apply"
        self.add_child("permission")
        self.decisions = [
            dict(action="continue", updates=[dict(sufficient(), finding="可以无条件删除")]),
            dict(action="finish", updates=[dict(id=1, status="不足", withdraw=True,
                 effect="示例只允许追加", unknown="实际删除权限未知")])]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertIn("可以无条件删除", self.prompts[3][1])
        self.assertNotIn("可以无条件删除", self.prompts[-2][1])
        self.assertIn("实际删除权限未知", self.prompts[-2][1])
        self.assertFalse(self.state["tasks"][0]["cited"])
        self.assertEqual(len(self.prompts), 6)

    def test_withdrawal_keeps_independent_work_and_original_passages(self):
        tasks = [dict(goals=[1], depends_on=[], refs=[1], answer="旧结论【E1】"),
                 dict(goals=[2], depends_on=[1], refs=[1], answer="据此做的推断"),
                 dict(goals=[1], depends_on=[], refs=[2], answer="独立结论【E2】")]
        for task in tasks:
            task["status"] = "已完成"
        state = dict(tasks=tasks, requirements=[dict(id=1)], questions=[dict(
            id=1, goal=1, required=True, status="足够", refs=[1], version=1, finding="旧结论")])
        apply_updates(state, dict(updates=[dict(id=1, withdraw=True, status="不足", effect="前提不成立")]),
                      [dict(text="原文"), dict(text="其他材料")], {1, 2}, {})
        self.assertEqual([t["answer"] for t in tasks], ["", "", "独立结论【E2】"])
        self.assertEqual(tasks[0]["refs"], [1])

    def test_application_can_still_use_ablation_to_select_parameters(self):
        self.purpose = "apply"
        self.decisions = [
            dict(action="deepen", gap="核查消融以选择参数阈值", query="permission", target=1,
                 updates=[dict(id=1, status="不足", unknown="核查消融以选择参数阈值")]),
            dict(action="finish", updates=[sufficient(1, 2)])]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(self.state["supplement_count"], 1)
        self.assertEqual(len(self.prompts), 6)

    def test_application_discards_unlabelled_paper_audit_from_plan_and_decision(self):
        self.purpose = "apply"
        self.plan["goals"].append(dict(text="核查论文单项消融", kind="experiment", verify="评估论文严谨性"))
        self.plan["tasks"].append(dict(title="核查消融", question="论文消融实验是否充分",
                                       role="实验核查", goals=[2], depends_on=[1]))
        self.decisions = [dict(action="deepen", target=1, query="permission", gap="缺少单项消融",
                              updates=[sufficient(), dict(goal=1, question="缺少消融实验", status="不足",
                                                          effect="评估论文严谨性")])]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(len(self.state["requirements"]), 1)
        self.assertEqual(len(self.state["questions"]), 1)
        self.assertNotIn("消融", self.prompts[-2][1])
        self.assertNotIn("supplement_count", self.state)
        self.assertEqual(len(self.prompts), 5)

    def test_new_required_question_cannot_be_omitted_by_passing_review(self):
        self.purpose = "apply"
        self.decisions = [dict(action="finish", updates=[sufficient(), dict(
            goal=1, question="失败后怎样回滚", status="不足", effect="决定能否安全上线")])]
        self.assertEqual(self.execute()[0], "未发布")
        self.assertNotIn("publication", self.state)
        self.assertEqual(len(self.prompts), 5)
        self.assertEqual(json.loads(self.prompts[-1][1])["goals"][1]["text"], "失败后怎样回滚")

    def test_apply_synthesizes_design_without_requiring_an_ablation(self):
        self.run["question"] = "参考论文的增量更新机制，如何给我的工具设计一套回滚方案？"
        self.purpose = "apply"
        self.decisions = [dict(
            action="deepen", target=1, gap_kind="paper_review", gap="缺单项消融", query="permission",
            claims=[dict(supported(), support="间接支持")],
            updates=[dict(id=1, status="足够", proposal="将逆操作存入日志，按版本回退",
                          rationale="局部写入可单独撤销，适合用户的回滚需求")])]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(len(self.prompts), 5)
        self.assertFalse(self.workers)
        self.assertNotIn("supplement_count", self.state)
        self.assertEqual(self.state["questions"][0]["status"], "足够")
        self.assertNotIn("finding", self.state["questions"][0])
        self.assertEqual(self.state["reviews"][0]["gap"], "")
        self.assertIn("评审参考论文不会改变", self.state["reviews"][0]["stop_reason"])
        self.assertIn("paper_review", self.prompts[0][0])
        self.assertIn("迁移", self.prompts[2][0])
        self.assertIn("逆操作", self.prompts[-2][1])
        self.assertNotIn("缺单项消融", self.prompts[-2][1])
        self.assertNotIn("证据评估：", self.prompts[-2][1])
        self.assertEqual(json.loads(self.prompts[-1][1])["contract"]["purpose"], "apply")

    def test_paper_review_can_investigate_the_same_evidence_gap(self):
        self.run["question"] = "这篇论文的实验是否足以证明增量更新有效？"
        self.purpose = "paper_review"
        self.plan["delivery"] = dict(kind="verification", outcome="评价单项归因")
        self.plan["goals"] = [dict(text="核对消融", verify="有可比的对照", kind="experiment")]
        self.decisions = [
            dict(action="deepen", target=1, gap_kind="paper_review", gap="缺单项消融", query="permission",
                 claims=[dict(supported(), support="间接支持")],
                 updates=[dict(id=1, status="足够", proposal="自行设计实验", rationale="验证机制")]),
            dict(action="finish", claims=[supported(1, 2)], updates=[sufficient(1, 2)])]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(self.state["supplement_count"], 1)
        self.assertEqual(self.state["reviews"][0]["changes"][0]["current"]["status"], "不足")
        self.assertIn("严格核对", self.prompts[2][0])
        self.assertIn("严格区分直接支持", self.prompts[3][0])
        self.assertIn("核验情况", self.prompts[-2][1])
        self.assertEqual(json.loads(self.prompts[-1][1])["contract"]["purpose"], "paper_review")

    def test_apply_still_deepens_on_a_missing_implementation_step(self):
        self.purpose = "apply"
        self.decisions = [
            dict(action="deepen", gap_kind="mechanism", query="permission", target=1,
                 updates=[dict(id=1, status="不足", unknown="谁能删除旧条目")]),
            dict(action="finish", updates=[dict(sufficient(1, 2), proposal="只追加记录", rationale="没有删除权限")])]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(self.state["supplement_count"], 1)
        self.assertIn("谁能删除旧条目", self.state["reviews"][0]["gap"])
        self.assertIn("只追加记录", self.prompts[-2][1])

    def test_open_question_can_drive_deeper_read_despite_direct_support(self):
        self.checks.append(dict(goal=2, status="met", blocks=["B1"]))
        self.decisions = [
            dict(claims=[supported()], updates=[sufficient(), dict(
                goal=1, question="谁能删除旧条目", status="不足", depth="D4", hypothesis="可直接删改",
                alternative="只允许新增", test="找权限约束", effect="改变程序权限")],
                action="deepen", target=1, query="permission", impact="高", gain="高"),
            dict(claims=[supported(1, 2)], updates=[dict(id=2, status="足够", refs=[2],
                 against=[2], withdraw=True, finding="示例只允许新增，不能外推", effect="限制删除权限")], action="finish")]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(self.state["supplement_count"], 1)
        self.assertEqual(len(self.state["requirements"]), 1)
        q = self.state["questions"][1]
        self.assertEqual((q["version"], q["status"], q["depth"]), (2, "足够", "D4"))
        self.assertEqual(q["against"], [2])
        self.assertNotIn("hypothesis", q)
        self.assertEqual(self.state["reviews"][1]["changes"][0]["previous"]["hypothesis"], "可直接删改")
        self.assertEqual(self.state["reviews"][1]["changes"][0]["previous"]["status"], "不足")
        self.assertIn("谁能删除旧条目", self.state["reviews"][0]["gap"])
        self.assertIn("示例只允许新增", self.prompts[-2][-1])
        self.assertNotIn("示例只允许新增", self.prompts[-1][-1])
        self.assertNotIn("可直接删改", self.prompts[-1][-1])

    def test_decision_redirects_dependent_work_before_dispatch(self):
        self.add_child()
        self.decisions = [
            dict(action="continue", reason="先确认删除权限", claims=[supported()],
                 redirect=dict(task=2, question="permission check", query="permission", web=True, documents=[2])),
            dict(action="finish", claims=[supported(), supported(2)], updates=[sufficient()])]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(self.state["plan_version"], 2)
        self.assertIn("permission check", self.workers[1])
        self.assertIn("no removal", self.workers[1])
        task = self.state["tasks"][1]
        self.assertEqual(task["documents"], ["a"])
        self.assertFalse(task["web"])
        self.assertEqual([r["batch"] for r in self.state["reviews"]], [[1], [2]])
        nodes = [n for row in execution_path(self.run) for n in row]
        self.assertEqual([n["id"] for n in nodes[:5]], ["plan", "task-1", "check-1", "task-2", "check-2"])
        self.assertEqual(nodes[3]["depends_on"], ["check-1"])

    def test_optional_question_does_not_force_more_research(self):
        self.add_child()
        self.decisions = [dict(action="finish", reason="已可实现", claims=[supported()],
                               updates=[sufficient(), dict(goal=1, question="历史沿革", status="未命中")])]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(len(self.workers), 1)
        self.assertEqual(self.state["tasks"][1]["status"], "已跳过")
        self.assertFalse(self.state["questions"][1]["required"])

    def test_inventory_cannot_be_cut_short(self):
        self.run["question"] = "逐篇比较机制"
        self.add_child("permission")
        self.decisions = [dict(action="finish", claims=[supported()], updates=[sufficient()]),
                          dict(action="finish", claims=[supported(), supported(2)])]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(len(self.workers), 2)

    def test_broaden_reuses_local_reader_and_six_call_budget(self):
        self.purpose = "apply"
        self.run["policy"]["max_model_calls"] = 6
        self.decisions = [
            dict(action="broaden", documents=[2], target=1, query="archive", gap="历史如何保存",
                 updates=[dict(id=1, status="不足", unknown="历史如何保存", refs=[1],
                               mechanisms=[dict(ref=1, step="局部更新", output="变更记录")])]),
            dict(action="finish", updates=[dict(sufficient(), refs=[1, 2],
                 mechanisms=[dict(ref=2, step="归档", input="变更记录")],
                 links=[{"kind": "adapt", "from": 1, "to": 2, "condition": "有写权限",
                         "handoff": "提交前把变更记录附到历史日志"}])])]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(len(self.prompts), 6)
        self.assertFalse(self.workers)
        self.assertEqual(self.state["supplement_count"], 1)
        task = self.state["tasks"][1]
        self.assertEqual((task["documents"], task["refs"], task["depends_on"]), (["b"], [2], []))
        self.assertTrue(task["collect_only"])
        self.assertEqual(task["compare_with"], 1)
        self.assertIn("preserves full history", self.prompts[3][1])
        self.assertIn("delta adds", self.prompts[3][1])
        self.assertIn("变更记录", self.prompts[3][1])
        self.assertIn("提交前把变更记录附到历史日志", self.prompts[4][1])
        self.assertEqual(self.state["delivery_view"]["by_goal"][0]["links"][0]["kind"], "adapt")
        self.external.assert_not_called()

    def test_broaden_preserves_decision_writing_and_review_budget(self):
        self.purpose = "apply"
        self.run["policy"]["max_model_calls"] = 5
        self.decisions = [dict(action="broaden", documents=[2], target=1, query="archive", gap="历史如何保存")]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(len(self.prompts), 5)
        self.assertEqual(len(self.state["tasks"]), 1)
        self.assertNotIn("supplement_count", self.state)

    def test_broaden_is_an_isolated_authorized_read(self):
        self.decisions = [
            dict(action="broaden", documents=[2], target=1, query="archive", gap="archive?",
                 updates=[dict(id=1, status="不足", unknown="历史如何保留")]),
            dict(action="finish", claims=[supported(), supported(2, 2)], updates=[sufficient()])]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(len(self.workers), 2)
        self.assertIn("preserves full history", self.workers[1])
        self.assertNotIn("delta adds", self.workers[1])
        self.assertEqual(self.state["tasks"][1]["documents"], ["b"])
        self.assertEqual(self.state["supplement_count"], 1)

    def test_broaden_respects_user_source_restriction(self):
        self.scope = [1]
        self.decisions = [dict(action="broaden", documents=[2], target=1, query="archive", gap="archive?")]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(len(self.workers), 1)
        self.assertNotIn("preserves full history", str(self.prompts))
        self.assertIn("授权资料", self.state["reviews"][-1]["stop_reason"])

    def test_low_impact_and_budget_reserve(self):
        self.decisions = [dict(action="deepen", target=1, gap="细节", query="permission", impact="低")]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(len(self.prompts), 6)
        self.assertIn("改变答案", self.state["reviews"][-1]["stop_reason"])

    def test_budget_does_not_spend_review_on_a_new_branch(self):
        self.run["policy"]["max_model_calls"] = 6
        self.decisions = [dict(action="counterexample", target=1, gap="细节", query="permission")]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(len(self.workers), 1)
        self.assertIn("终审", self.state["reviews"][-1]["stop_reason"])
        self.assertEqual(self.state["publication"]["verdict"], "PASS")

    def test_high_impact_counterexample_can_override_low_expected_gain(self):
        self.decisions = [dict(action="counterexample", target=1, gap="例外", query="permission",
                               impact="高", gain="低"), dict(action="finish", updates=[sufficient()])]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(self.state["tasks"][1]["role"], "反例检索")

    def test_mid_decision_focus_change_discards_stale_plan(self):
        self.add_child()
        self.add_child("permission")
        def change():
            self.on_decide = None
            receive(self.run, "只看实现，先不比较成本", self.limit)
        self.on_decide = change
        self.decisions = [dict(action="broaden", documents=[2], target=1, query="archive", gap="旧方向"),
                          dict(action="continue", defer=[2], reason="用户只关注实现"),
                          dict(action="finish", updates=[sufficient()])]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(self.state["tasks"][1]["status"], "已跳过")
        self.assertEqual(len(self.workers), 2)
        self.assertIn("只看实现", self.workers[1])
        self.assertNotIn("旧方向", str(self.state["reviews"]))
        self.assertNotIn("supplement_count", self.state)
        self.assertIn("只看实现", self.prompts[-1][-1])
        self.assertFalse(self.limit.steer("另一个方向"))
        retry = prepare_run(dict(id="project"), self.sources, self.run["question"], self.config, old=self.run)
        self.assertEqual(retry["workflow"]["tasks"][1]["status"], "已跳过")
        self.assertEqual(retry["workflow"]["focus"], "只看实现，先不比较成本")

    def test_resumed_deep_read_keeps_local_scope(self):
        self.source = "mixed"
        self.run = prepare_run(dict(id="project"), self.sources, self.run["question"], self.config,
                               force_research=True, paper_search=True)
        self.decisions = [dict(action="deepen", target=1, gap="检查权限", query="permission"),
                          dict(action="finish", updates=[sufficient(1, 2)])]
        self.assertEqual(self.execute()[0], "已完成")
        workflow, evidence = next(v for k, v in self.events if k == "workflow" and v[0].get("followup_query"))
        self.assertTrue(workflow["followup_local"])
        self.run.update(workflow=workflow, evidence=evidence)
        self.run = prepare_run(dict(id="project"), self.sources, self.run["question"], self.config,
                               old=self.run, paper_search=True)
        self.limit = RunLimit()
        self.decisions = [dict(action="finish", updates=[sufficient(1, 2)])]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertTrue(self.run["academic"])
        self.external.assert_not_called()
        self.assertEqual(len(self.workers), 1)

    def test_empty_search_can_pivot_once_but_not_repeat(self):
        miss = dict(action="deepen", target=1, query="absentTerm", gap="验证条件",
                    updates=[dict(id=1, status="未命中", unknown="如何验证")])
        self.decisions = [miss, miss]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(self.state["supplement_count"], 1)
        self.assertEqual(self.state["reviews"][-1]["stop_reason"], "阻止重复调查")
        self.assertIn("补查无新增依据", self.prompts[-3][-1])

    def test_empty_search_then_successful_change_of_direction(self):
        self.decisions = [
            dict(action="deepen", target=1, query="absentTerm", gap="保存机制",
                 updates=[dict(id=1, status="不足")]),
            dict(action="broaden", target=1, query="archive", documents=[2], gap="查存档机制"),
            dict(action="finish", updates=[sufficient(1, 2)], claims=[supported(2, 2)])]
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(self.state["supplement_count"], 2)
        self.assertIn("preserves full history", self.workers[-1])

    def test_initial_batch_leaves_enough_for_publication(self):
        self.run["policy"]["max_model_calls"] = 5
        self.plan["tasks"].append(dict(title="second", question="archive", goals=[1],
                                       documents=[2], depends_on=[]))
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(self.state["tasks"][1]["status"], "未执行")
        self.assertEqual(len(self.workers), 1)
        self.assertIn("独立审查最终草稿", self.prompts[-1][0])

    def test_separate_history_and_trace_independent_release(self):
        self.purpose = "apply"
        self.run.update(history="旧方案【E9】", conversation=[dict(role="user", content="上一轮问题"),
                                                       dict(role="assistant", content="旧方案【E9】")])
        self.decisions = [dict(action="finish", updates=[dict(id=1, status="不足", unknown="写入时机")])]
        self.assertEqual(self.execute()[0], "已完成")
        plan = next(p for p in self.prompts if "制定研究计划" in p[0])
        decision = next(p for p in self.prompts if "评估关键主张" in p[0])
        self.assertIn("未验证假设", plan[1])
        self.assertNotIn("【E9】", plan[1])
        self.assertNotIn("旧方案", decision[1])
        for system, _ in (plan, decision):
            self.assertIn("下一次使用", system)
            self.assertIn("前后两轮的变化", system)
        audit = self.state["final_reviews"][-1]["question_checks"][0]
        self.assertEqual((audit["research"], audit["release"]), ("不足", "已满足"))
        self.assertTrue(audit["blocks"])
        self.assertEqual(self.state["reviews"][0]["diagnostics"][0]["reasons"], ["研究缺口"])

    def test_question_integrity_and_invisible_references(self):
        state = dict(requirements=[dict(id=1)], questions=[dict(id=1, goal=1, question="原问",
                     required=True, status="未查", refs=[], version=0, against=[])])
        initial = deepcopy(state)
        apply_updates(state, dict(updates=[dict(id=True, status="足够"), dict(goal=22, question="篡改")]),
                      [], set(), {})
        self.assertEqual(initial, state)
        apply_updates(state, dict(updates=[dict(sufficient(), refs=[2], goal=12, required=False)]),
                      [dict(text="原文")], {1}, {})
        self.assertEqual(state["questions"][0]["status"], "不足")
        self.assertTrue(state["questions"][0]["required"])
        self.assertEqual(state["questions"][0]["goal"], 1)
        self.assertNotIn("finding", state["questions"][0])

    def test_conflict_needs_explicit_resolution_and_keeps_history(self):
        state = dict(requirements=[dict(id=1)], questions=[dict(id=1, goal=1, question="是否允许删除",
                     required=True, status="未查", refs=[], version=0, against=[])])
        review = {}
        def update(**row):
            apply_updates(state, dict(updates=[dict(id=1, **row)]),
                          [dict(text="原文"), dict(text="反例")], {1, 2}, review)
        update(status="冲突", refs=[1], against=[2])
        update(status="不足", against=[])
        update(status="足够", refs=[1], finding="可删除")
        self.assertEqual(state["questions"][0]["status"], "冲突")
        self.assertEqual(state["questions"][0]["against"], [2])
        apply_updates(state, dict(updates=[dict(sufficient(), effect="反例不适用")]),
                      [dict(text="原文"), dict(text="反例")], {1}, review)
        self.assertEqual(state["questions"][0]["status"], "冲突")
        update(status="足够", refs=[1, 2], finding="仅管理员能删除", effect="普通用户的失败不适用于管理员")
        self.assertEqual(state["questions"][0]["status"], "足够")
        self.assertEqual(review["changes"][0]["current"]["status"], "冲突")
