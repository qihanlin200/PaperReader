"""Principal-agent prompts and bounded routing, without a provider or network."""
import json
from unittest import TestCase
from unittest.mock import Mock

from paperreader.research_agent.inquiry import initialize
from paperreader.research_agent.nodes.evaluate import evaluate_node


class DecisionCostTests(TestCase):
    def setUp(self):
        question = "如何在短任务中选择超时策略？"
        self.run = dict(question=question, library_only=True, policy=dict(max_supplements=1))
        self.sources = [dict(id="a", title="Main", kind="paper"),
                        dict(id="b", title="Related study", kind="paper")]
        self.evidence = [
            dict(self.sources[0], text="At 400 ms, retry once after a transient error.", page=0),
            dict(self.sources[0], text="Exception: never retry a non-idempotent operation.", page=1)]
        self.task = dict(status="已完成", title="短任务", goals=[1], question="重试条件", query="retry",
                         documents=["a"], refs=[1, 2], collect_only=True, answer="", depends_on=[],
                         material_view=dict(visible=[1, 2], ranked=[1, 2]))
        self.state = dict(purpose="apply", request=question, goal=question, contract={}, requirements=[
            dict(id=1, text="如何选择触发条件", kind="implementation", verify="包含例外", refs=[], status="待核对")],
            tasks=[self.task], delivery=dict(outcome=question), reviews=[], documents=["private-hash"])
        initialize(self.state, self.run, dict(frame=dict(decision=question, assumptions=["固定网络"])))
        self.call = Mock()

    def decide(self, **response):
        self.state["reviews"].append(dict(id="check-" + str(len(self.state["reviews"])+1), batch=[1]))
        self.call.return_value = json.dumps(response, ensure_ascii=False)
        return evaluate_node({}, state=self.state, run=self.run, evidence=self.evidence,
                             sources=self.sources, call=self.call, emit=Mock())["route"]

    def test_no_budget_keeps_materials_but_not_irrelevant_controls(self):
        self.state["supplement_count"] = 1
        self.state["source_checks"] = [
            dict(ref=2, page=2, goals=[1], kind="exception", label="例外条款"),
            dict(ref=99, page=19, goals=[1], kind="table", label="不可见表格")]
        self.assertEqual(self.decide(action="finish", updates=[dict(
            id=1, status="足够", finding="短任务重试一次", refs=[1,2],
            mechanisms=[dict(ref=1, step="重试一次", parameter="400 ms", basis_ref=2,
                             basis="有副作用时例外")])]), "summarize")
        system, prompt = self.call.call_args.args
        for term in ("assessment", "claims", "broaden", "redirect", "deepen", "impact"):
            self.assertNotIn(term, system)
        for term in ("Related study", "private-hash", "不可见表格", "本轮变化"):
            self.assertNotIn(term, prompt)
        for term in (self.run["question"], "如何选择触发条件", "固定网络", "例外条款",
                     self.evidence[0]["text"], self.evidence[1]["text"]):
            self.assertEqual(prompt.count(term), 1)
        self.assertEqual(self.state["questions"][0]["mechanisms"][0]["parameter"], "400 ms")
        self.assertEqual(self.call.call_count, 1)
        self.assertNotIn("approval", self.state)

    def test_only_task_infers_target_but_still_rejects_other_sources(self):
        self.evidence.append(dict(self.sources[1], page=0, text="Out of scope for task one."))
        self.assertEqual(self.decide(action="deepen", read=dict(ref=3, mode="pages", start=2),
                                    updates=[dict(id=1, status="不足", unknown="超时窗口")]), "summarize")
        self.assertNotIn("followup_read", self.state)
        self.assertIn("Related study", self.call.call_args.args[1])
        self.state["focus"] = "重看超时试验"
        self.assertEqual(self.decide(action="deepen", read=dict(ref=1, mode="pages", start=2),
                                    updates=[dict(id=1, status="不足", unknown="超时窗口")]), "supplement")
        self.assertEqual(self.state["followup_target"], 1)
        self.assertEqual(self.state["followup_read"]["id"], "a")
        self.assertEqual(self.state["gap"], "超时窗口")

    def test_multiple_tasks_do_not_guess_owner_or_add_unauthorized_branch(self):
        self.run["workflow_profile"] = dict(max_tasks=2)
        self.state["tasks"].append(dict(self.task, documents=["b"], title="核对工具限制",
                                        material_view={}, status="待执行", depends_on=[1]))
        self.assertEqual(self.decide(action="deepen", query="retry", updates=[
            dict(id=1, status="不足", unknown="触发条件")]), "subtask")
        system, prompt = self.call.call_args.args
        self.assertIn("target", system)
        self.assertIn("redirect", system)
        self.assertIn("核对工具限制", prompt)
        self.assertNotIn("broaden", system)
        self.assertNotIn("followup_target", self.state)

    def test_audit_retains_counterevidence_when_next_reply_only_updates_questions(self):
        self.state["purpose"] = "paper_review"
        claim = dict(task=1, claim="所有超时都可以重试", support="冲突", refs=[1, 2])
        self.decide(action="finish", claims=[claim], updates=[])
        self.state["source_checks"] = [dict(ref=2, goals=[1], kind="exception", label="幂等限制")]
        self.decide(action="finish", updates=[])
        system, prompt = self.call.call_args.args
        self.assertIn("claims", system)
        self.assertIn("严格区分直接支持", system)
        self.assertIn("所有超时都可以重试", prompt)
        self.assertIn("幂等限制", prompt)
        self.assertEqual(self.state["conflicts"][0]["refs"], [1, 2])
        self.assertEqual(self.call.call_count, 2)
