"""One review and one bounded edit, with no second model judgment."""
import json
from unittest import TestCase

from lumileaf.research_agent.nodes.review import review_node
from lumileaf.research_agent.operations import RunLimit
from lumileaf.research_agent.policy import resolve
from lumileaf.research_agent.nodes.summarize import summarize_node
from lumileaf.research_agent.evidence_context import quality_text
from lumileaf.services.analysis import ModelContextLimitError
from lumileaf.research_agent.workflow import deliver_node


class IncrementalReviewTests(TestCase):
    def setUp(self):
        self.calls = []
        self.blocks = ["前提【E1】", "默认值是九【E2】", "步骤【E3】", "独立案例【E4】",
                       "表格同步【E2】", "无关的部署配置【E5】", "另一系统【E6】"]
        self.rows = [dict(kind="paper", id=str(n), page=n, text=f"原文编号{n} " * 250)
                     for n in range(1, 9)]
        self.state = dict(purpose="apply", draft_blocks=list(self.blocks), contract={}, tasks=[dict(answer="依据", goals=[1])],
                          requirements=[dict(id=i, text=f"问题{i}", kind="implementation", verify="验收",
                                             status="待完善") for i in range(1, 5)],
                          conflicts=[], delivery_view={}, goal_version=1, plan_version=1)
        self.run = dict(id="test", epoch=1, question="该怎样部署？", policy=resolve({}))
        self.limit = RunLimit()
        self.common = dict(run=self.run, state=self.state, evidence=self.rows, limit=self.limit,
                           publish=lambda phase: None, emit=lambda *args: None)
        self.issue = dict(goal=1, block=2, reason="参数有误")
        self.coverage = [[1, 2], [3], [4, 6], [5, 7]]
        self.reject = dict(verdict="REWORK", remaining_checked=True, coverage=self.coverage,
                           issues=[self.issue])
        self.approve = dict(verdict="PASS", covers_request=True, coverage=self.coverage, cleared=[True])

    def review(self, *replies):
        stream = iter(replies)

        def assess(system, body):
            self.calls.append((system, json.loads(body)))
            row = next(stream)
            return json.dumps(row() if callable(row) else row)
        return review_node(dict(summary="\n\n".join(self.state["draft_blocks"])), assess=assess, **self.common)

    def edit(self, texts=None, mutate=None):
        def editor(system, body, stream):
            self.edit_calls += 1
            self.edit_request = json.loads(body)
            if mutate:
                mutate()
            return json.dumps(dict(replacements=texts or ["更正为五【E2】"]))

        self.edit_calls = 0
        return summarize_node({}, state=self.state, run=self.run, evidence=self.rows, call=editor,
                              emit=self.common["emit"], publish=self.common["publish"])

    def test_complete_first_review_then_local_check_and_publication(self):
        self.assertEqual(self.review(self.reject)["route"], "summarize")
        self.assertEqual(len(self.calls[0][1]["blocks"]), 7)
        self.assertNotIn("incremental", self.calls[0][1])
        result = self.edit()
        self.assertEqual((len(self.calls), self.edit_calls), (1, 1))
        self.assertEqual(self.edit_request["editable"], ["B2"])
        self.assertEqual(result["route"], "deliver")
        status, text = deliver_node(result, **self.common)["result"]
        self.assertEqual(status, "已完成")
        self.assertEqual(text, "\n\n".join([self.blocks[0], "更正为五【E2】", *self.blocks[2:]]))
        self.assertEqual(self.state["publication"]["cited"], [1, 2, 3, 4, 5, 6])
        self.assertEqual(self.state["publication"]["verdict"], "REVISED")
        self.assertEqual(self.state["final_reviews"][0]["verdict"], "REWORK")
        self.assertIn("未复审", quality_text(self.state))
        self.assertNotIn("终审通过", quality_text(self.state))

    def test_all_related_targets_and_new_evidence_in_one_edit(self):
        self.issue.update(related_blocks=[1])
        self.state["new_refs"] = [8]
        self.state["claims"] = [dict(support="冲突", refs=[7])]
        self.review(self.reject)
        self.assertIn("原文编号7", self.calls[0][1]["evidence"])
        self.assertIn("原文编号8", self.calls[0][1]["evidence"])
        result = self.edit(["新前提【E1】", "新表述【E2】【E8】"])
        self.assertEqual(self.edit_request["editable"], ["B1", "B2"])
        self.assertEqual(result["route"], "deliver")
        self.assertEqual(self.edit_calls, 1)
        self.assertEqual(self.state["delivery_view"]["cited"], [1, 2, 8, 3, 4, 5, 6])

    def test_unresolved_conflicts_are_not_signed_off_by_an_edit(self):
        self.state["conflicts"] = [dict(task=1, claim="有冲突", refs=[1])]
        self.review(self.reject)
        self.assertEqual(self.edit()["route"], "end")
        self.assertNotIn("approval", self.state)

    def test_changed_dependencies_stop_before_edit(self):
        for case in ("evidence", "goal", "scope", "epoch", "issue", "draft", "visible", "coverage",
                     "plan", "history", "status"):
            with self.subTest(case=case):
                self.setUp()
                self.review(self.reject)
                audit = self.state["final_reviews"][0]
                if case == "evidence":
                    self.rows[3]["text"] = "另一篇"
                elif case == "goal":
                    self.state["requirements"][-1]["verify"] = "验收条件变了"
                elif case == "scope":
                    self.run["scope"] = dict(sources=[])
                elif case == "epoch":
                    self.run["epoch"] += 1
                elif case == "issue":
                    self.state["issue_ledger"][0]["reason"] = "新问题"
                elif case == "draft":
                    self.state["draft_blocks"][3] = "越界修改【E4】"
                elif case == "visible":
                    audit["visible"].remove(5)
                elif case == "coverage":
                    audit["coverage"][2] = [1, 2]
                elif case == "plan":
                    self.state["plan_version"] += 1
                elif case == "history":
                    self.state["revision_history"] = [dict(before="")]
                else:
                    self.state["issue_ledger"][0]["status"] = "已解决"
                self.assertEqual(self.edit()["route"], "end")
                self.assertEqual(self.edit_calls, 0)
                self.assertNotIn("approval", self.state)

    def test_missing_invalid_and_invisible_citations_are_not_approved(self):
        for replacement in ["【E0】", "【E99】", "【E8】", "【B2】", "", self.blocks[1]]:
            with self.subTest(replacement=replacement):
                self.setUp()
                self.review(self.reject)
                self.assertEqual(self.edit([replacement])["route"], "end")
                self.assertNotIn("approval", self.state)
                self.assertEqual(self.edit_calls, 1)

    def test_second_review_and_second_edit_are_blocked(self):
        self.review(self.reject)
        self.assertEqual(self.edit()["route"], "deliver")
        self.assertEqual(self.edit()["route"], "end")
        self.assertEqual(self.edit_calls, 0)
        self.assertEqual(self.review(self.approve)["route"], "end")
        self.assertEqual(len(self.calls), 1)

    def test_invalid_edit_consumes_the_only_authorization(self):
        self.review(self.reject)
        self.assertEqual(self.edit(["错误引用【E99】"])["route"], "end")
        self.assertEqual(self.edit()["route"], "end")
        self.assertEqual(self.edit_calls, 0)
        self.assertNotIn("approval", self.state)

    def test_no_retry_on_editor_context_limit(self):
        def overflow():
            raise ModelContextLimitError("over")
        self.review(self.reject)
        self.assertEqual(self.edit(mutate=overflow)["route"], "end")
        self.assertEqual(self.edit_calls, 1)
        self.assertNotIn("approval", self.state)

    def test_mutation_during_edit_rejects_changed_scope(self):
        self.review(self.reject)
        result = self.edit(mutate=lambda: self.rows[3].update(text="新原文"))
        self.assertEqual(result["route"], "end")
        self.assertNotIn("approval", self.state)

    def test_hidden_evidence_is_still_part_of_the_release_snapshot(self):
        self.review(self.reject)
        result = self.edit()
        self.rows[3]["text"] = "发布中被改动的旧原文"
        self.assertEqual(deliver_node(result, **self.common)["result"][0], "未发布")
        self.assertNotIn("publication", self.state)
