"""Offline article regressions using queue scheduling as an unrelated example."""
import json
from unittest import TestCase
from unittest.mock import Mock

from lumileaf.research_agent.article_review import needs_article_review, validate_article
from lumileaf.research_agent.nodes.evaluate import evaluate_node
from lumileaf.research_agent.nodes.review import review_node
from lumileaf.research_agent.nodes.summarize import summarize_node, writing_context
from lumileaf.research_agent.operations import RunLimit
from lumileaf.research_agent.policy import resolve
from lumileaf.research_agent.publication import ReviewFormatError
from lumileaf.research_agent.synthesis import solution_outline


class ArticleTests(TestCase):
    def setUp(self):
        self.source = [dict(id="a", title="Queue", text="先到先服务", kind="paper", page=0),
                       dict(id="b", title="Time", text="截止时间", kind="paper", page=1)]
        self.outline = dict(answer="按截止时间排序", route="计算剩余时间，再决定谁先走",
                            example="乙后到却在明天到期", contrast="同日到期则看入队顺序",
                            test="对照超期数", refs=[1, "E2"])
        task = dict(title="队列", goals=[1], refs=[1], status="已完成", answer="原文【E1】",
                    query="queue", question="优先级", documents=["a", "b"])
        self.state = dict(purpose="apply", goal="如何调度", goal_version=1, plan_version=1,
                          requirements=[dict(id=1, kind="implementation", text="优先级",
                                             verify="顺序可确定", status="待完善")],
                          tasks=[task], reviews=[dict(id="1", batch=[1])], decisions=[],
                          conflicts=[], delivery_view={})
        self.run = dict(question="如何安排处理顺序？", policy=resolve({}))
        self.blocks = ["甲后天到期，乙明天到期【E2】。", "按截止日升序排列。", "先处理乙。"]
        self.pass_row = dict(verdict="PASS", consistent=True, basis="乙明天到期",
                             action="按截止日升序排列", result="先处理乙", comparison="明天早于后天，乙先走")
        self.fact = dict(verdict="PASS", covers_request=True, coverage=[[1, 2, 3]])

    def test_flat_finish_without_action_reaches_actual_writer(self):
        call = Mock(return_value=json.dumps(dict(self.outline, updates=[])))
        evaluate_node({}, state=self.state, evidence=self.source, call=call, emit=Mock())
        writer = Mock(return_value="先处理乙【E2】")
        output = summarize_node({}, run=self.run, state=self.state, evidence=self.source, call=writer,
                                emit=Mock(), publish=Mock())
        receipt = self.state["reviews"][0]["synthesis"][0]
        self.assertEqual(receipt["source"], "flat")
        self.assertEqual(self.state["writing_view"]["synthesis"]["included"], [receipt["id"]])
        for k in ("answer", "route", "example", "test", "contrast"):
            self.assertIn(self.outline[k], writer.call_args.args[1])
        self.assertEqual(self.state["solutions"], [
            solution_outline(dict(solution=self.outline), {1, 2}, self.source)])

    def test_outline_is_bound_to_original_batch_and_visible_writer_sources(self):
        parse = lambda row: solution_outline(row, {1, 2}, self.source)
        for row in [dict(self.outline, refs=[True]), dict(self.outline, refs=[3]),
                    dict(solution=self.outline, answer="相反"), dict(self.outline, answer="甲【E3】")]:
            self.assertIsNone(parse(row))
        self.assertIsNone(solution_outline(self.outline, {1}, self.source))
        self.state["solutions"] = [parse(dict(self.outline, route=["先排序", "再分配"]))]
        self.assertEqual(self.state["solutions"][0]["route"], "先排序\n再分配")
        view = {}
        prompt = writing_context(self.state, self.run, {1}, view=view)
        self.assertNotIn(self.outline["answer"], prompt)
        self.assertEqual(view["synthesis"]["deferred"][0]["missing"], [2])
        self.assertTrue(view["synthesis"]["fallback"])
        self.source[1]["level"] = "题录"
        self.assertIsNone(parse(self.outline))

    def review(self, *rows):
        self.assess = Mock(side_effect=[json.dumps(x) for x in rows])
        self.state["writing_view"] = dict(synthesis={})
        return review_node(dict(summary="\n\n".join(self.blocks)), state=self.state, run=self.run,
                           evidence=self.source, limit=RunLimit(), assess=self.assess, publish=Mock(), emit=Mock())

    def test_article_logic_and_sources_share_the_only_audit(self):
        self.assertEqual(self.review(self.fact)["route"], "deliver")
        self.assertEqual(self.assess.call_count, 1)
        system, body = self.assess.call_args.args
        self.assertIn("全文推导和引用", system)
        request = json.loads(body)
        self.assertEqual(list(request["blocks"].values()), self.blocks)
        self.assertTrue(request["evidence"])
        self.assertNotIn("article_review", self.state["final_reviews"][0])
        with self.assertRaises(ReviewFormatError):
            validate_article(self.pass_row, {1: self.blocks[0], 2: self.blocks[1]})

    def test_unlocated_or_self_contradictory_approval_cannot_publish(self):
        bare = dict(verdict="PASS")
        for invalid in [bare, dict(self.pass_row, result="并行处理"), dict(self.pass_row, consistent=False),
                        dict(self.pass_row, action="先处理乙"), dict(self.pass_row, issues=[{}])]:
            with self.assertRaises(ReviewFormatError):
                validate_article(invalid, dict(enumerate(self.blocks, 1)))
        self.assertEqual(self.review(bare)["route"], "end")
        self.assertNotIn("approval", self.state)

    def test_contradiction_requests_one_whole_article_edit(self):
        corrected = list(self.blocks)
        self.blocks[2] = "因此甲先处理。"
        rejection = dict(verdict="REWORK", rewrite_article=True, issues=[
            dict(block=3, related_blocks=[2], reason="先后次序与规则冲突", suggestion="说明哪个日期在前")])
        self.assertEqual(self.review(rejection)["route"], "summarize")
        self.assertNotIn("approval", self.state)
        self.assertEqual({i["block"] for i in self.state["issue_ledger"]}, {2, 3})
        self.blocks = corrected
        writer = Mock(return_value="\n\n".join(corrected))
        output = summarize_node({}, run=self.run, state=self.state, evidence=self.source, call=writer,
                                emit=Mock(), publish=Mock())
        self.assertIn("说明哪个日期在前", writer.call_args.args[1])
        self.assertTrue(self.state["revision_history"][-1]["rewrite_article"])
        self.assertEqual(output["route"], "deliver")
        self.assertEqual(self.assess.call_count, 1)
        self.assertEqual(writer.call_count, 1)
        self.assertTrue(all(i["status"] == "已修改，未复审" for i in self.state["issue_ledger"]))

    def test_scope_of_article_review(self):
        self.state["writing_view"] = dict(synthesis={})
        self.assertFalse(needs_article_review(self.state, {1: "一句话【E1】"}))
        self.state.update(delivery=dict(kind="explanation"), purpose="general")
        self.assertTrue(needs_article_review(self.state, dict(enumerate(self.blocks, 1))))
        self.state["purpose"] = "paper_review"
        self.assertFalse(needs_article_review(self.state, dict(enumerate(self.blocks, 1))))

    def test_reasoning_must_trace_the_same_case_across_steps(self):
        paragraphs = {1: "任务乙明早到期，甲下周到期。", 2: "即使甲先到，也先排任务乙。",
                      3: "如果甲提前到今晚到期，则改选甲。", 4: "加入下月到期的丙，任务乙仍能在明早前完成。"}
        row = dict(self.pass_row, basis="任务乙明早到期", action="先排任务乙",
                   contrast="如果甲提前到今晚到期，则改选甲", subject="任务乙",
                   result="任务乙仍能在明早前完成")
        checked = validate_article(row, paragraphs, derive=True)
        self.assertEqual(checked["anchors"]["result"]["blocks"], [4])
        with self.assertRaises(ReviewFormatError):
            validate_article(row, {1: "".join(paragraphs.values()), 2: "其余是背景"}, derive=True)
        for invalid in (dict(row, subject="其他对象"), dict(row, contrast=""), dict(row, subject="。")):
            with self.assertRaises(ReviewFormatError):
                validate_article(invalid, paragraphs, derive=True)

    def test_rejected_logic_cannot_be_overturned_during_format_repair(self):
        bad = dict(verdict="REWORK", issues=[dict(block=20, reason="未说明")])
        self.assertEqual(self.review(bad, self.pass_row)["route"], "end")
        self.assertNotIn("approval", self.state)

    def test_explicit_format_constraint_must_come_from_user(self):
        from lumileaf.research_agent.delivery import delivery_for
        from lumileaf.research_agent.synthesis import narrative_task
        self.state["solutions"] = [self.outline]
        plan = dict(delivery=dict(kind="implementation", format_constraint="只要表格"))
        self.state["delivery"] = delivery_for(self.run, plan)
        self.assertTrue(narrative_task(self.state))
        self.state["delivery"] = delivery_for(dict(question="如何调度？只要表格"), plan)
        self.assertFalse(narrative_task(self.state))
        self.assertFalse(needs_article_review(self.state, dict(enumerate(self.blocks, 1))))

    def test_author_reminder_is_counted_against_model_capacity(self):
        from lumileaf.research_agent.context_capacity import request_with_evidence
        rooms = []

        def prepare(room):
            rooms.append(room)
            return "a", "b", "X" * (16 if room is None else room), dict(visible=[1])

        output, view = request_with_evidence({"max_input_tokens": 38}, prepare, lambda _, p: p, Mock(),
                                             suffix="12345")
        self.assertEqual(rooms, [None, 11])
        self.assertEqual(output, "b" + "X" * 11 + "12345")
        self.assertEqual(view["input_bytes"], 18)

    def test_shared_operation_name_cannot_link_unrelated_examples(self):
        paragraphs = {1: "某次路况预测有误。", 2: "对时限执行排序。",
                      3: "按日期排序比按到达顺序更适合。", 4: "排队顾客按会员等级排序。"}
        row = dict(self.pass_row, basis=paragraphs[1], action=paragraphs[2],
                   contrast=paragraphs[3], result=paragraphs[4], subject="排序")
        with self.assertRaises(ReviewFormatError):
            validate_article(row, paragraphs, derive=True)

    def test_bad_anchor_cannot_trigger_a_second_judgment(self):
        invalid = dict(self.pass_row, action="排队")
        self.assertEqual(self.review(invalid, self.pass_row)["route"], "end")
        self.assertEqual(self.assess.call_count, 1)
        self.assertNotIn("approval", self.state)

    def test_mixed_batch_never_uses_another_batch_as_support(self):
        from lumileaf.research_agent.synthesis import collect_solutions
        valid = dict(self.outline, refs=[1])
        review = {}
        batches = [(dict(solution=valid), dict(visible=[1])), (self.outline, dict(visible=[2]))]
        collect_solutions(self.state, batches, self.source, review, Mock())
        self.assertEqual(self.state["solutions"], [valid])
        self.assertIn("error", review["synthesis"][1])
        self.assertNotIn("id", review["synthesis"][1])

    def test_complete_implementation_requires_a_traceable_case_even_after_coverage_pass(self):
        self.state.update(delivery=dict(kind="implementation", outcome="能排定次序"),
                          solutions=[dict(self.outline, refs=[1, 2])])
        self.blocks = ["任务乙明早到期，甲下周到期【E2】。", "即使甲先到，也先排任务乙。",
                       "若甲提前至今晚到期，则改选甲。加入下月到期的丙，任务乙仍能按时完成。"]
        linked = dict(self.pass_row, basis="任务乙明早到期", action="先排任务乙",
                      contrast="若甲提前至今晚到期，则改选甲", result="任务乙仍能按时完成", subject="任务乙")
        incomplete = dict(linked)
        del incomplete["contrast"]
        paragraphs = dict(enumerate(self.blocks, 1))
        with self.assertRaises(ReviewFormatError):
            validate_article(incomplete, paragraphs, derive=True)
        self.assertEqual(validate_article(linked, paragraphs, derive=True)["subject"], "任务乙")
        self.assertEqual(self.review(self.fact)["route"], "deliver")
        self.assertEqual(self.assess.call_count, 1)
        self.assertIn("后续如何应用", self.assess.call_args.args[0])
