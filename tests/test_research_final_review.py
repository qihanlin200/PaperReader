"""Final review replays on immutable drafts. All model replies are local fixtures."""
from copy import deepcopy
import json
from unittest import TestCase

from lumileaf.services.analysis import ModelContextLimitError
from lumileaf.research_agent.materials import segment
from lumileaf.research_agent.nodes.review import review_node
from lumileaf.research_agent.nodes.summarize import summarize_node
from lumileaf.research_agent.operations import RunLimit
from lumileaf.research_agent.policy import Allowance, resolve
from lumileaf.research_agent.review_materials import review_plan, review_sources
from lumileaf.research_agent.workflow import deliver_node


def paper(text, **fields):
    return dict(id="doc", kind="paper", page=2, text=text, **fields)


class FinalReviewTests(TestCase):
    def setUp(self):
        self.calls = []
        self.blocks = ["先收集轨迹【E1】，再写入【E2】。"]
        self.rows = [paper("alpha " * 1600), paper("beta " * 1900)]
        self.state = dict(goal_version=1, plan_version=1, tasks=[], purpose="apply",
                          requirements=[dict(id=1, kind="implementation", text="实现", verify="流程完整",
                                             status="待完善")], delivery_view={}, conflicts=[])
        self.run = dict(question="如何实现？", policy=resolve({}))
        self.limit = RunLimit()
        self.config = {}
        self.common = dict(state=self.state, run=self.run, limit=self.limit, evidence=self.rows,
                           publish=lambda phase: None, emit=lambda *a: None)

    def assess(self, system, text):
        data = json.loads(text)
        self.calls.append((system, data))
        if "batch" in data:
            return json.dumps(dict(verdict="PASS", checked=data["batch"]))
        return json.dumps(dict(verdict="PASS", covers_request=True, coverage=[[1]]))

    def review(self, assess=None):
        result = review_node(dict(summary="\n\n".join(self.blocks)), **self.common,
                             model_config=self.config, assess=assess or self.assess)
        self.audit = self.state["final_reviews"][-1]
        return result

    def test_all_citations_past_legacy_cutoff_reach_one_request_and_publish(self):
        self.rows.extend([paper("gamma " * 1600), paper("delta " * 1600)])
        self.blocks.extend(["实现条件【E3】。", "失败后回退【E4】。"])
        self.state["delivery_view"]["excerpts"] = [dict(ref=1, spans=[[0, 100]])]
        before = deepcopy(self.rows)
        result = self.review()
        self.assertEqual(result["route"], "deliver")
        self.assertEqual(len(self.calls), 1)
        actual = self.calls[0][1]["evidence"]
        self.assertGreater(len(actual), 24000)
        self.assertEqual(actual, "".join(segment(i, row, "原文") for i, row in enumerate(self.rows, 1)))
        self.assertEqual(self.audit["skipped"], [])
        self.assertEqual(self.audit["coverage"], [[1]])
        self.assertEqual(self.rows, before)
        status, text = deliver_node(result, **self.common)["result"]
        self.assertEqual((status, text), ("已完成", "\n\n".join(self.blocks)))

    def test_fragmented_article_is_rewritten_once_then_delivered(self):
        self.state.update(tasks=[dict(answer="已有发现", goals=[1])], contract={})
        self.blocks = ["材料清单【E1】。", "篇目二【E2】。"]
        def reject(system, text):
            self.assertIn("rewrite_article", system)
            return json.dumps(dict(verdict="REWORK", rewrite_article=True, remaining_checked=True,
                                   reason="没有解题主线", issues=[dict(block=2, goal=1, reason="没有说明衔接",
                                                                     suggestion="解释前一步的结果如何使用")]))
        self.assertEqual(self.review(reject)["route"], "summarize")
        self.assertNotIn("baseline_id", self.audit)
        def write(system, text, progress):
            self.assertIn("解释前一步的结果如何使用", text)
            self.assertIn(self.blocks[0], text)
            return "先收集轨迹【E1】，再按轨迹中的位置写入【E2】。"
        result = summarize_node({}, state=self.state, run=self.run, evidence=self.rows, publish=lambda *_: None,
                                emit=lambda *_: None, call=write)
        self.assertEqual(result["route"], "deliver")
        self.blocks = self.state["draft_blocks"]
        self.assertEqual(len(self.blocks), 1)
        self.assertEqual(len(self.state["final_reviews"]), 1)
        self.assertEqual(self.state["approval"]["verdict"], "REVISED")
        self.assertEqual(self.state["issue_ledger"][0]["status"], "已修改，未复审")

    def test_scope_uses_existing_purpose_and_keeps_counterevidence(self):
        self.rows.extend([paper("negative"), paper("baseline")])
        self.state["claims"] = [dict(refs=[3], support="冲突"), dict(refs=[4], support="直接支持")]
        for mode, expected, guide in (("apply", [1, 2, 3], "工程推演"),
                                      ("paper_review", [1, 2, 3, 4], "基线可比性"),
                                      ("general", [1, 2, 3], "解释是否清楚")):
            with self.subTest(mode=mode):
                self.state.pop("final_reviews", None)
                self.state["purpose"] = mode
                self.assertEqual(self.review()["route"], "deliver")
                self.assertEqual(self.audit["visible"], expected)
                system, data = self.calls[-1]
                self.assertIn(guide, system)
                self.assertEqual(data["purpose"], mode)
                self.assertIn("negative", data["evidence"])
        self.assertEqual(len(self.calls), 3)

    def test_purpose_change_invalidates_approval(self):
        result = self.review()
        self.state["purpose"] = "paper_review"
        self.assertEqual(deliver_node(result, **self.common)["result"][0], "未发布")
        self.assertNotIn("publication", self.state)

    def test_no_original_or_missing_id_stops_before_model(self):
        self.rows[0]["kind"] = "academic"
        self.rows[1]["text"] = " "
        self.blocks.append("缺失【E33】")
        self.assertEqual(self.review()["route"], "end")
        self.assertEqual(self.audit["invalid_blocks"], [1, 2])
        self.assertEqual(self.calls, [])

    def test_smaller_window_preserves_all_uses_of_a_single_source(self):
        first = "The scheduler uses an alpha gate for writes."
        last = "The controller uses a beta gate to restore."
        self.rows[:] = [paper(first + "\n\n" + "filler " * 5000 + ".\n\n" + last)]
        self.blocks = ["alpha【E1】", "beta【E1】"]
        self.config.update(context_window=4800, max_output_tokens=800)
        self.assertEqual(self.review()["route"], "deliver")
        self.assertEqual(len(self.calls), 1)
        body = self.calls[0][1]["evidence"]
        self.assertIn(first, body)
        self.assertIn(last, body)
        self.assertNotIn("filler", body)
        self.assertEqual(len(self.audit["excerpts"][0]["spans"]), 2)

    def test_overflow_does_not_dispatch_more_reviews(self):
        def reject_once(system, text):
            self.assess(system, text)
            raise ModelContextLimitError("overflow")
        self.assertEqual(self.review(reject_once)["route"], "end")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.audit["visible"], [])
        self.assertEqual(self.audit["skipped"], [1, 2])

    def test_section_title_cannot_displace_cited_numbers(self):
        intro = "Limitations\nThe alpha procedure prevents repeated updates to prior knowledge."
        body = "AppWorld fell from 18,282 tokens at 66.7 to 122 tokens at 57.1."
        self.rows[:] = [paper(intro + "\n\n" + body + "\n\n" + "filler " * 5000 + ".",
                              heading="Limitations")]
        self.blocks = ["alpha 由 18282、66.7 降至 122、57.1【E1】"]
        self.state["delivery_view"]["excerpts"] = [dict(ref=1, spans=[[0, len(intro)]])]
        self.config.update(context_window=4600)
        self.assertEqual(self.review()["route"], "deliver")
        actual = self.calls[0][1]["evidence"]
        self.assertIn(body, actual)
        self.assertIn(intro, actual)
        self.assertNotIn("filler", actual)

    def test_known_overflow_stops_before_dispatch(self):
        self.config.update(max_input_tokens=5800)
        self.assertEqual(self.review()["route"], "end")
        self.assertEqual(len(self.calls), 0)
        self.assertEqual(self.audit["visible"], [])
        self.assertEqual(self.audit["skipped"], [1, 2])

    def test_rejection_covers_all_originals_in_one_call(self):
        def rework(system, text):
            self.assess(system, text)
            return json.dumps(dict(verdict="REWORK", issues=[
                dict(block=1, goal=1, reason="草稿中的参数值与原文不符。")]))
        self.assertEqual(self.review(rework)["route"], "summarize")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.audit["batches"][0]["verdict"], "REWORK")
        self.assertEqual(self.audit["skipped"], [])
        self.assertNotIn("approval", self.state)

    def test_all_blocks_contain_invalid_references(self):
        self.blocks = ["alpha【E1】【E999】"]
        self.assertEqual(self.review()["route"], "end")
        self.assertEqual(self.calls, [])
        self.assertEqual(self.audit["invalid_blocks"], [1])

    def test_invalid_record_does_not_request_repair(self):
        def incomplete(system, text):
            self.assess(system, text)
            return '{"verdict":"PASS","checked":[]}'
        self.assertEqual(self.review(incomplete)["route"], "end")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.audit["failure"], "记录校验")
        self.assertNotIn("approval", self.state)

    def test_unaffordable_batches_fail_before_any_model_call(self):
        self.config.update(max_input_tokens=5800)
        self.limit.allowance = Allowance(dict(max_model_calls=1), {})
        self.assertEqual(self.review()["route"], "end")
        self.assertEqual(self.calls, [])
        self.assertEqual(self.audit["skipped"], [1, 2])
        self.assertIn("一次审核", self.audit["error"])

    def test_context_uses_serialized_payload_and_preserves_indivisible_evidence(self):
        self.config.update(context_window=4096)
        self.rows[:] = [paper('value "x" \n' * 1400, reading="algorithm")]
        self.blocks = ["value【E1】"]
        self.assertEqual(self.review()["route"], "end")
        self.assertIn("E1", self.audit["error"])
        self.assertEqual(self.calls, [])

    def test_counterexample_and_supplement_stay_in_final_batch(self):
        self.state.update(draft_blocks=self.blocks, review_read=dict(refs=[3]),
                          questions=[dict(against=[2])])
        self.rows.append(paper("counterexample"))
        order, protected = review_sources(self.state, self.rows, [1, 2])
        batches, estimate = review_plan(self.state, self.rows, order, protected, "audit",
                                        dict(blocks=self.blocks), dict(max_input_tokens=5000))
        self.assertEqual([b[0] for b in batches], [[1], [2, 3]])
        self.assertLess(estimate["available"], estimate["capacity"])
