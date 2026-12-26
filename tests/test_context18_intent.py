"""Offline intent enforcement on Context18. This does not measure LLM classification accuracy."""
from collections import Counter
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from lumileaf.research_agent.delivery import expands_scope
from lumileaf.research_agent.nodes.intent import intent_node
from lumileaf.research_agent.nodes.plan import plan_node
from lumileaf.research_agent.nodes.review import scoped_review


CASES = Path(__file__).resolve().parents[1] / "scripts" / "research_eval" / "context18" / "cases"


class Context18IntentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lines = (CASES / "questions.jsonl").read_text(encoding="utf-8").splitlines()
        questions = [json.loads(line) for line in lines if line.strip()]
        grading = json.loads((CASES / "grader.json").read_text(encoding="utf-8"))["cases"]
        purposes = {row["case_id"]: row["purpose"] for row in grading}
        ids = {row["case_id"] for row in questions}
        if len(questions) != 11 or len(ids) != 11 or ids != set(purposes) or len(grading) != 11:
            raise ValueError("Expected 11 unique, paired Context18 questions and rubrics")
        cls.cases = [(q["case_id"], q["question"], purposes[q["case_id"]]) for q in questions]

    def test_questions_do_not_request_a_full_corpus_audit(self):
        self.assertEqual(Counter(p for _, _, p in self.cases), dict(apply=7, paper_review=3, general=1))
        for cid, question, purpose in self.cases:
            if purpose != "paper_review":
                with self.subTest(case=cid):
                    self.assertTrue(expands_scope(dict(question=question), dict(tasks=[dict(title="逐篇核查论文")])))

    def route(self, question, first, scope=None, conversation=None):
        state = {}
        run = dict(question=question, force_research=False, conversation=conversation or [])
        sources = [dict(id="a", title="Agentic Context Engineering: Evolving Contexts", kind="paper"),
                   dict(id="b", title="Unrelated", kind="paper")]
        calls = []

        def model(system, request, stream=None):
            calls.append((system, request))
            if stream is not None:
                stream(first[:3])
                stream(first[3:])
                return first
            self.assertIsNotNone(scope)
            return json.dumps(scope)

        with patch("lumileaf.research_agent.nodes.intent.discover_domain_skills", return_value={}):
            intent_node({}, run=run, state=state, sources=sources, call=model, publish=Mock(), emit=Mock())
        self.assertEqual(len(calls), 1 if scope is None else 2)
        return state, calls

    def test_short_request_uses_titles_as_context_without_forcing_the_route(self):
        question = "如何实现上下文自进化"
        history = [dict(role="user", content=question), dict(role="assistant", content="初步想法")]
        state, calls = self.route(question, "@ACT research", dict(source="mixed", purpose="apply"), history)
        self.assertEqual((state["initial_action"], state["mode"], state["purpose"]), ("research", "research", "apply"))
        first = calls[0][1][-1]["content"]
        self.assertIn("Agentic Context Engineering", first)
        self.assertNotIn("Unrelated", first)
        self.assertTrue(first.endswith(question))
        self.assertEqual(state["subject"], question)
        state, _ = self.route("把上下文自进化这个标题翻译成英文", "Context self-evolution")
        self.assertEqual(state["mode"], "chat")
        state, _ = self.route("Agentic Context Engineering 的作者是谁", "@ACT lookup",
                              dict(source="library", purpose="general"))
        self.assertEqual(state["mode"], "lookup")

    def test_scope_can_correct_a_lookup_without_a_third_call(self):
        for purpose in ("general", "apply", "paper_review"):
            with self.subTest(purpose=purpose):
                scope = dict(source="library", purpose=purpose, research=purpose == "general")
                state, _ = self.route("请结合材料分析", "@ACT lookup", scope)
                self.assertEqual((state["initial_action"], state["mode"], state["purpose"]),
                                 ("lookup", "research", purpose))

    def test_scope_restatement_does_not_request_clarification(self):
        state, _ = self.route("设计协作流程", "@ACT research", dict(
            source="library", purpose="apply", question="如何为团队设计协作流程？"))
        self.assertEqual(state["mode"], "research")
        for scope in (dict(clarification="请指定文章"), dict(question="请指定文章")):
            state, _ = self.route("分析那篇文章", "@ACT research", scope)
            self.assertEqual(state["mode"], "clarify")
            self.assertEqual(state["ask_user"]["question"], "请指定文章")
        state, _ = self.route("分析一下", "@ACT research trailing")
        self.assertNotIn("mode", state)

    def test_scope_survives_a_conflicting_plan_and_review(self):
        for cid, question, purpose in self.cases:
            with self.subTest(case=cid, purpose=purpose):
                state = self.plan(question, purpose)
                contract = state["contract"]
                self.assertEqual(contract["request"], question)
                self.assertEqual(contract["purpose"], purpose)
                review = purpose == "paper_review"
                self.assertEqual(contract["delivery"]["kind"] == "verification", review)
                if purpose == "apply":
                    self.assertEqual(contract["delivery"]["kind"], "implementation")
                    self.assertEqual([g["text"] for g in contract["goals"]], [question])
                    self.assertEqual([(t["question"], t["goals"]) for t in state["tasks"]], [(question, [1])])

                audit = dict(gap_kind="paper_review", reason="作者未提供消融实验")
                error = dict(reason="草稿误引了参考论文的结果")
                result = scoped_review(state, dict(verdict="REWORK", issues=[audit, error]))
                self.assertEqual(result["verdict"], "REWORK")
                self.assertEqual(result["issues"], [audit, error] if review else [error])

    def plan(self, question, purpose):
        # Supply only the scope label, then deliberately contradict it in the planner reply.
        # The production intent, planning and review nodes must enforce the scope themselves.
        run = dict(question=question, force_research=True, library_only=True)
        state = {}
        sources = [dict(id=str(n), title=f"Paper {n}", kind="paper") for n in range(1, 19)]
        args = dict(run=run, state=state, sources=sources, publish=Mock(), emit=Mock())
        scope = Mock(return_value=json.dumps(dict(source="library", purpose=purpose)))
        with patch("lumileaf.research_agent.nodes.intent.discover_domain_skills", return_value={}):
            intent_node({}, call=scope, **args)
        scope.assert_called_once()
        self.assertEqual(state["mode"], "research")
        self.assertEqual(state["purpose"], purpose)

        kind = "implementation" if purpose == "paper_review" else "verification"
        goals = [dict(text=question, verify="回应原问题", kind="mechanism")]
        if purpose == "apply":
            # Force goal renumbering when the unrelated investigation is removed.
            goals.insert(0, dict(text="核查论文证据是否充分", verify="核对消融实验", kind="experiment"))
        tasks = [dict(title="查阅原文", question=g["text"], goals=[i], depends_on=[])
                 for i, g in enumerate(goals, 1)]
        planner = Mock(return_value=json.dumps(dict(delivery=dict(kind=kind), goals=goals, tasks=tasks)))
        self.assertEqual(plan_node({}, call=planner, **args)["route"], "next_task")
        planner.assert_called_once()
        return state
