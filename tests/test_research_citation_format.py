"""Citation boundaries from model text through local IDs, editing and delivery."""
import json
from unittest import TestCase
from unittest.mock import Mock, patch

from paperreader.research_agent.citation_format import (
    CITATION_RULE, UNVERIFIED, mask_unbound_markers, normalize_page_citations, supply_pdf_pages,
)
from paperreader.research_agent.nodes.review import review_node
from paperreader.research_agent.nodes.subtask import commit_result
from paperreader.research_agent.nodes.summarize import branch_originals, summarize_node
from paperreader.research_agent.operations import RunLimit, answer_question
from paperreader.research_agent.policy import resolve
from paperreader.research_agent.revisions import patch_draft
from paperreader.research_agent.workflow import deliver_node


def papers():
    return [dict(kind="paper", id="doc", title="MUSE-Autoskill: Training", page=5, text="first"),
            dict(kind="paper", id="doc", title="MUSE-Autoskill: Training", page=7, text="second")]


class CitationFormatTests(TestCase):
    def setUp(self):
        self.rows = papers()

    def normalize(self, text):
        return normalize_page_citations(text, self.rows, {1, 2})

    def test_variants_become_one_marker_per_reference_once(self):
        for raw, expected in [
            ("【Ｅ１；e2】", "【E1】【E2】"),
            ("[E1][E2]", "【E1】【E2】"),
            ("【E1，MUSE-Autoskill，p.6】", "p.6【E1】"),
            ("p.6【E1 p.6】", "p.6【E1】"),
            ("【E1 p.6】（p.6）", "【E1】（p.6）"),
            ("【E1，PDF p.6；E2，PDF p.8】", "p.6【E1】p.8【E2】"),
            ("【E1 p.6，依据任务3所核 Table 1，片段未展开具体数值】",
             "p.6【E1】（依据任务3所核 Table 1，片段未展开具体数值）"),
            ("【E1，p.6，脚注】", "p.6【E1】（脚注）"),
            ("【E1】(p.6)【E2】(p.8)", "p.6【E1】p.8【E2】"),
            ("（p.6）【E1】（p.8）【E2】", "p.6【E1】p.8【E2】"),
            ("p.6、p.8【E1】【E2】", "p.6、p.8【E1】【E2】"),
        ]:
            with self.subTest(raw=raw):
                self.assertEqual(self.normalize(raw), expected)
                self.assertEqual(self.normalize(expected), expected)
                with_pages = supply_pdf_pages(expected, self.rows, {1, 2})
                self.assertEqual(with_pages.count("p."), expected.count("【E"))
                self.assertEqual(self.normalize(with_pages), with_pages)

    def test_one_marker_per_page_for_ranges_and_mixed_groups(self):
        group = "（p.6–p.8）【E1】【E3】【E2】"
        self.rows.append(dict(self.rows[0], page=6))
        for raw, expected in [(group, group), ("【E1 p.6】【E3】【E2 p.8】", "p.6【E1】p.7【E3】p.8【E2】")]:
            normalized = normalize_page_citations(raw, self.rows, {1, 2, 3})
            self.assertEqual(supply_pdf_pages(normalized, self.rows, {1, 2, 3}), expected)
        for raw in ("（p.6–p.8）【E1】【E2】", "p.6-p.999999999【E1】", "p.8-p.6【E1】【E2】"):
            self.assertIn(UNVERIFIED, self.normalize(raw))

    def test_wrong_title_page_or_extra_number_is_never_dropped(self):
        for raw in ("【E1，Another Paper，p.6】", "【E1，p.5】", "【E1，p.6；E2，p.7】",
                    "【E1 p.6，参见 E2】", "【E1 p.6，依据 p.7】", "【E1，B2】",
                    "【E3】", "【E0】", "【E01】", "【E" + "9"*5000 + "】",
                    "第99页【E1】", "（PDF p.99）【E1】", "【E1】p.99", "【E1】（p.99）【E2】",
                    "p.99【E1 p.6】", "【E1 p.6】（p.99）",
                    "【E1】p.6-p.8", "【E1】p.6.5"):
            with self.subTest(raw=raw[:100]):
                self.assertIn(UNVERIFIED, self.normalize(raw))
        for change in (dict(kind="web"), dict(level="题录"), dict(text=" "), dict(page=True)):
            self.rows[0] = dict(papers()[0], **change)
            self.assertEqual(self.normalize("【E1 p.6】"), UNVERIFIED)

    def test_code_links_and_unbound_numbers_do_not_gain_citations(self):
        raw = ("E1 p.6、E2 p.8。dict[E1] `[E2]` [E1](link) ![E1](img)\n"
               "[E2]: target\n~~~python\n[E1]\n~~~\n")
        self.assertEqual(self.normalize(raw), raw)
        self.assertEqual(mask_unbound_markers("【E1 p.6】[E2]【E2】"), UNVERIFIED*2 + "【E2】")

    def test_ids_are_bound_before_merging_two_papers_with_the_same_page(self):
        global_rows = [dict(self.rows[0], id="other")]
        task = dict(material_view=dict(visible=[1], skipped=[2]))
        commit_result(task, "已完成", "第一篇【E1 p.6】。未读[E2]。", self.rows, global_rows)
        self.assertEqual(task["answer"], "第一篇p.6【E2】。未读" + UNVERIFIED + "。")
        self.assertEqual(task["cited"], [2])
        self.assertEqual(task["material_view"]["visible"], [2])
        self.assertEqual(task["material_view"]["skipped"], [3])
        self.assertEqual(global_rows[1]["id"], "doc")

    def test_direct_answer_and_subtask_use_the_same_rule_without_retrying(self):
        run = dict(evidence=self.rows, scanned=0, question="请标注页码", query="实现", plan="", history="")
        for branch, expected in [(None, "写入p.6【E1】p.8【E2】"), (Mock(), "写入p.6【E1】【E2】")]:
            model = Mock(return_value="写入【E1，PDF p.6】【E2】")
            result = answer_question(run, [], dict(model="mock"), "", "dark", RunLimit(), lambda *_: None,
                                     model=model, before_web=branch)
            self.assertEqual(result, ("已完成", expected))
            self.assertEqual(model.call_count, 1)
            self.assertIn(CITATION_RULE, str(model.call_args))

    def test_edits_use_same_formatter_and_wrong_page_preserves_original(self):
        state = dict(tasks=[], contract=dict(request="标注页码"), draft_blocks=["原设置【E1】"],
                     issue_ledger=[dict(id="I01", block=1, status="待修订")])
        def edit(reply):
            return patch_draft(state, "资料", {1, 2}, lambda *_: reply, evidence=self.rows)

        self.assertIsNone(edit("设置【E2，p.6】"))
        self.assertEqual(state["draft_blocks"], ["原设置【E1】"])
        self.assertEqual(edit("设置【E1，p.6】【E2】"), "设置p.6【E1】p.8【E2】")


class RereadTests(TestCase):
    def setUp(self):
        self.rows = papers()
        self.task = dict(answer="调查结果【E1】", refs=[1, 2], cited=[1], documents=["doc"],
                         status="已完成", material_view=dict(visible=[1, 2]))
        self.state = dict(goal_version=1, plan_version=1, tasks=[self.task], purpose="apply",
                          documents=["doc"], conflicts=[], requirements=[
                              dict(id=1, kind="implementation", text="实现", verify="流程", status="待完善")])
        self.run = dict(question="如何实现？标注 PDF 页码", sources=["doc"], policy=resolve({}))
        self.common = dict(state=self.state, run=self.run, evidence=self.rows,
                           publish=lambda *_: None, emit=lambda *_: None)
        self.assess = Mock(return_value='{"verdict":"PASS","covers_request":true,"coverage":[[1]]}')
        self.limit = RunLimit()

    def write(self, text):
        writer = Mock(return_value=text)
        with patch("paperreader.research_agent.nodes.summarize.evidence_view",
                   return_value=("first", dict(visible=[1], skipped=[2]))):
            draft = summarize_node(None, **self.common, call=writer)
        self.assertIn(CITATION_RULE, writer.call_args.args[0])
        self.assertNotIn("未展开：[2]", writer.call_args.args[1])
        self.assertEqual(writer.call_count, 1)
        return draft

    def test_branch_only_original_requires_full_review_before_publication(self):
        draft = self.write("先读【E1】，再写【E2，PDF p.8】。")
        view = self.state["delivery_view"]
        self.assertEqual(view["visible"], [1])
        self.assertEqual(view["reread"], [2])
        self.assertNotIn("approval", self.state)
        result = review_node(draft, **self.common, limit=self.limit, assess=self.assess)
        self.assertEqual(self.assess.call_count, 1)
        payload = json.loads(self.assess.call_args.args[1])
        self.assertEqual(payload["reread"], ["E2"])
        self.assertIn(self.rows[1]["text"], payload["evidence"])
        self.assertEqual(result["route"], "deliver")
        self.assertEqual(deliver_node(result, **self.common, limit=self.limit)["result"],
                         ("已完成", "先读p.6【E1】，再写p.8【E2】。"))

    def test_reread_list_is_sealed_with_review(self):
        draft = self.write("先读【E1】，再写【E2 p.8】。")
        result = review_node(draft, **self.common, limit=self.limit, assess=self.assess)
        self.state["delivery_view"]["reread"].clear()
        self.assertEqual(deliver_node(result, **self.common, limit=self.limit)["result"][0], "未发布")

    def test_full_reread_cannot_be_silently_skipped_for_space(self):
        self.rows[1]["text"] = "long source " * 20000
        draft = self.write("先读【E1】，再写【E2 p.8】。")
        result = review_node(draft, **self.common, limit=self.limit, assess=self.assess,
                             model_config=dict(max_input_tokens=6000))
        self.assertEqual(result["result"][0], "未发布")
        self.assess.assert_not_called()
        self.assertNotIn("approval", self.state)

    def test_reread_is_not_permission_to_use_an_unknown_marker(self):
        for raw in ("【E2】", "【E2 p.6】", "【E3 p.8】", "【E1】p.6、E2 p.8"):
            with self.subTest(raw=raw):
                draft = self.write("流程" + raw)
                self.assertIn(UNVERIFIED, draft["summary"])
                self.assertNotIn("reread", self.state["delivery_view"])
        result = review_node(draft, **self.common, limit=self.limit, assess=self.assess)
        self.assertEqual(result["result"][0], "未发布")
        self.assess.assert_not_called()

    def test_scope_and_real_branch_visibility_are_required(self):
        def eligible(**changes):
            state = dict(self.state, tasks=[dict(self.task, **changes)])
            return branch_originals(self.run, state, self.rows, {2})

        self.assertEqual(eligible(status="部分完成"), {2})
        for change in (dict(status="失败"), dict(reused_from="old"), dict(documents=["different"]),
                       dict(refs=[1]), dict(material_view=dict(visible=[1], ranked=[2]))):
            self.assertFalse(eligible(**change))
        self.run["sources"] = ["other"]
        self.assertFalse(eligible())
        self.run["sources"] = ["doc"]
        self.state["documents"] = ["other"]
        self.assertFalse(eligible())
