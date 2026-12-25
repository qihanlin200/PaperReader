"""Replay first review, patch, recheck and release using only local responses."""
import json
from unittest import TestCase

from paperreader.research_agent.nodes.review import review_node
from paperreader.research_agent.operations import RunLimit
from paperreader.research_agent.policy import Allowance, resolve
from paperreader.research_agent.revisions import patch_draft
from paperreader.research_agent.storage import content_id
from paperreader.research_agent.workflow import deliver_node


class IncrementalReviewTests(TestCase):
    def setUp(self):
        self.calls = []
        self.blocks = ["前提【E1】", "默认值是九【E2】", "步骤【E3】", "独立案例【E4】",
                       "表格同步【E2】", "无关的部署配置【E5】", "另一系统【E6】"]
        self.rows = [dict(kind="paper", id=str(n), page=n, text=f"原文编号{n} " * 250)
                     for n in range(1, 9)]
        self.state = dict(purpose="apply", draft_blocks=list(self.blocks), contract={}, tasks=[],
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

    def revise(self, texts=None):
        self.assertEqual(self.review(self.reject)["route"], "summarize")
        edit = json.dumps(dict(replacements=texts or ["更正为五【E2】"]))
        self.assertTrue(patch_draft(self.state, "", set(range(1, 9)), lambda *a: edit, evidence=self.rows))

    def test_complete_first_review_then_local_check_and_full_publication(self):
        self.revise()
        result = self.review(self.approve)
        first, local = (r[1] for r in self.calls)
        self.assertEqual(len(first["blocks"]), 7)
        self.assertNotIn("incremental", first)
        self.assertIn("remaining_checked", self.calls[0][0])
        self.assertEqual(set(local["blocks"]), {"B1", "B2", "B3", "B5", "B7"})
        self.assertEqual(local["form"]["coverage"], [[], [], [4, 6], []])
        self.assertEqual(local["form"]["cleared"], [False])
        self.assertEqual(local["incremental"]["reused_refs"], [4, 5])
        self.assertNotIn("原文编号4", local["evidence"])
        self.assertLess(len(json.dumps(local)), len(json.dumps(first)))
        audit = self.state["final_reviews"][-1]
        self.assertEqual(audit["visible"], [1, 2, 3, 6])
        self.assertEqual(audit["skipped"], [])
        self.assertEqual(audit["checks"][2]["refs"], [4, 5])
        self.assertEqual(self.state["issue_ledger"][0]["status"], "已解决")
        self.assertEqual(result["route"], "deliver")
        status, text = deliver_node(result, **self.common)["result"]
        self.assertEqual(status, "已完成")
        self.assertEqual(text, "\n\n".join(self.state["draft_blocks"]))
        self.assertEqual(self.state["publication"]["cited"], [1, 2, 3, 4, 5, 6])

    def test_related_and_unchanged_targets_new_citation_and_counterevidence(self):
        self.issue.update(related_blocks=[1])
        self.state["new_refs"] = [8]
        self.state["claims"] = [dict(support="冲突", refs=[7])]
        self.revise([self.blocks[0], "新表述【E2】【E7】"])
        result = self.review(dict(self.approve, cleared=[True, True]))
        local = self.calls[-1][1]
        self.assertEqual(result["route"], "deliver")
        self.assertEqual(local["changed_blocks"], [2])
        self.assertEqual([i["block"] for i in local["ledger"]], [2, 1])
        self.assertIn("原文编号7", local["evidence"])
        self.assertIn("原文编号8", local["evidence"])
        self.assertEqual(self.state["delivery_view"]["cited"], [1, 2, 7, 3, 4, 5, 6])

    def test_unusable_prior_review_always_sends_full_draft(self):
        for case in ["legacy", "incomplete", "missing_row", "bad_related", "strict", "conflicts"]:
            with self.subTest(case=case):
                self.setUp()
                if case == "legacy":
                    self.reject.pop("remaining_checked")
                elif case == "incomplete":
                    self.reject["remaining_checked"] = 1
                elif case == "missing_row":
                    self.reject["coverage"] = [[1, 2], [3], [], [5, 7]]
                elif case == "bad_related":
                    self.issue["related_blocks"] = [999]
                elif case == "strict":
                    self.state["purpose"] = "paper_review"
                else:
                    self.state["conflicts"] = [dict(task=1, claim="有冲突", refs=[1])]
                    self.approve["conflict_checks"] = [dict(blocks=[1], reason="已核对")]
                self.revise()
                self.assertEqual(self.review(self.approve)["route"], "deliver")
                self.assertNotIn("incremental", self.calls[-1][1])
                self.assertEqual(len(self.calls[-1][1]["blocks"]), 7)
                self.assertIn("原文编号5", self.calls[-1][1]["evidence"])

    def test_expired_dependencies_and_undeclared_edits_force_fresh_review(self):
        for case in ["evidence", "goal", "scope", "epoch", "issue", "draft", "visible", "coverage",
                     "plan", "before", "status"]:
            with self.subTest(case=case):
                self.setUp()
                self.revise()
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
                    self.state["revision_history"][-1]["after"] = content_id(self.state["draft_blocks"])
                elif case == "visible":
                    audit["visible"].remove(5)
                elif case == "coverage":
                    audit["coverage"][2] = [1, 2]
                elif case == "plan":
                    self.state["plan_version"] += 1
                elif case == "before":
                    self.state["revision_history"][-1]["before"] = ""
                else:
                    self.state["issue_ledger"][0]["status"] = "已解决"
                self.assertEqual(self.review(self.approve)["route"], "deliver")
                self.assertNotIn("incremental", self.calls[-1][1])
                self.assertEqual(len(self.calls[-1][1]["blocks"]), 7)

    def test_inconclusive_review_can_request_full_context_once(self):
        self.revise()
        result = self.review(dict(verdict="FULL_REVIEW"), self.approve)
        self.assertEqual(result["route"], "deliver")
        self.assertEqual([len(c["blocks"]) for _, c in self.calls], [7, 5, 7])
        self.assertIn("原文编号4", self.calls[-1][1]["evidence"])
        audit = self.state["final_reviews"][-1]
        self.assertIn("local_attempt", audit)
        self.assertNotIn("incremental", audit)
        self.assertEqual(audit["visible"], [1, 2, 3, 4, 5, 6])

    def test_no_budget_for_necessary_full_review_never_approves(self):
        self.revise()
        def reply():
            self.limit.allowance = Allowance(dict(max_model_calls=1), dict(model_calls=1))
            return dict(verdict="FULL_REVIEW")
        self.assertEqual(self.review(reply)["route"], "end")
        self.assertNotIn("approval", self.state)
        self.assertEqual(len(self.calls), 2)
        self.assertIn("余量不足", self.state["withheld"])

    def test_local_approval_is_not_authority_over_hidden_text(self):
        for change in [dict(cleared=[]), dict(cleared=[1]), dict(cleared=[False]),
                       dict(coverage=[[4], [3], [4, 6], [5, 7]]),
                       dict(coverage=[[1, 2], [3], [1], [5, 7]]),
                       dict(verdict="LIMITED", approved_blocks=[4]),
                       dict(verdict="REWORK", issues=[dict(goal=3, block=4, reason="无关建议")])]:
            with self.subTest(change=change):
                self.setUp()
                self.revise()
                self.assertEqual(self.review(dict(self.approve, **change))["route"], "end")
                self.assertNotIn("approval", self.state)
                self.assertEqual(len(self.calls), 2)

    def test_repeated_rejection_and_mutation_never_publish(self):
        for tamper in (False, True):
            with self.subTest(tamper=tamper):
                self.setUp()
                self.revise()
                def answer():
                    if tamper:
                        self.rows[3]["text"] += "内容变了"
                        return self.approve
                    return self.reject
                self.assertEqual(self.review(answer)["route"], "end")
                self.assertNotIn("approval", self.state)
                self.assertIn("发生变化" if tamper else "再次出现", self.state["withheld"])

    def test_hidden_evidence_is_still_part_of_the_release_snapshot(self):
        self.revise()
        result = self.review(self.approve)
        self.rows[3]["text"] = "发布中被改动的旧原文"
        self.assertEqual(deliver_node(result, **self.common)["result"][0], "未发布")
        self.assertNotIn("publication", self.state)
