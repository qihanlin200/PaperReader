"""Agent-selected figures are optional annotations on the approved report."""
import json
import os
import re
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

from lumileaf.research_agent.operations import RunLimit
from lumileaf.research_agent.report_design import checked_plan, design_report, sections
from lumileaf.research_agent.report_tools import metric_options, selected_chart
from lumileaf.ui.research_html import visual_report

TOOLS = ("local.visual_explainer",)
STUDY = "先确定目标。【E1】\n\n## 入口\n\n甲采用本地访问。【E1】\n\n## 出口\n\n乙采用远程访问。【E2】"
ROWS = [dict(block=2, label="甲", detail="本地访问"), dict(block=3, label="乙", detail="远程访问")]
DATA = "|周期|读耗时|写耗时|\n|---|---|---|\n|春|18 ms|20 ms|\n|夏|15 ms|21 ms|\n|秋|16 ms|19 ms|"


class ReportVisuals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def render(self, answer, response):
        run = dict(answer=answer, status="已完成", question="评估", policy=dict(local_tools=list(TOOLS)),
                   evidence=[dict(kind="paper", title=t, text=t) for t in ["A", "B", "C"]])
        prompts, trace = [], []

        def call(system, body):
            prompts.append(json.loads(body))
            return json.dumps(response, ensure_ascii=False)

        saved = design_report(answer, run, run["evidence"], RunLimit(), lambda _, msg: trace.append(msg),
                              call, {}, cited=[1, 2])
        run["answer_layout"] = dict(report_design=json.loads(json.dumps(saved)))
        return run, visual_report(run), prompts[0], trace

    def test_steps_keep_one_number_per_list_item_and_preserve_continuations(self):
        answer = "按以下步骤操作。\n\n1. 查询。\n2. 核对。【E1】\n\n3. 发布。【E2】\n\n以上为示例。"
        run, html, _, _ = self.render(answer, dict(groups=[dict(start=1, end=4, style="steps")]))
        self.assertIn('class="pr-list-steps"', html)
        self.assertNotIn('class="pr-item"', html)
        self.assertEqual(html.count("<li>"), 3)
        self.assertIn('<ol start="3">', html)
        self.assertIn('<p>按以下步骤操作。</p>', html)
        self.assertIn('<p>以上为示例。</p>', html)
        self.assertEqual(html.count('class="cite"'), 2)
        self.assertEqual(run["answer"], answer)

    def test_step_numbering_ignores_illustrations_and_literal_code(self):
        from lumileaf.research_agent.report_composition import group_content
        items = ['<p>导语</p>', '<ol start="4"><li>继续</li></ol>']
        qmd = group_content("steps", items, 50, quarto=True)
        self.assertIn("{.pr-list-steps}", qmd)
        self.assertNotIn("{.pr-item}", qmd)
        items = ['<ol class="pr-timeline"><li>节点</li></ol><p>读取</p>', '<p>写入 <code>&lt;ol&gt;</code></p>']
        html = group_content("steps", items, 50, quarto=False)
        self.assertIn('class="pr-steps"', html)
        self.assertEqual(html.count('class="pr-item"'), 2)

    def test_cross_section_excerpts_link_to_complete_cited_blocks(self):
        for kind in ("overview", "timeline", "compare", "decision"):
            with self.subTest(kind=kind):
                run, html, _, _ = self.render(STUDY, dict(figures=[dict(block=1, kind=kind, items=ROWS)]))
                self.assertIn(f'data-kind="{kind}"', html)
                for i in (2,3):
                    self.assertIn(f'href="#pr-b{i}"', html)
                    self.assertIn(f'id="pr-b{i}"', html)
                self.assertEqual(re.findall('data-pr-block="([0-9]+)"', html), ["1", "2", "3"])
                self.assertEqual(html.count('href="#e1"'), 2)
                self.assertEqual(html.count('href="#e2"'), 1)
                self.assertNotIn('id="e3"', html)
                self.assertEqual(run["answer"], STUDY)
                self.assertNotIn('class="pr-original"', visual_report(dict(run, policy=dict(local_tools=[]))))
                self.assertNotIn('class="pr-original"', visual_report(dict(run, answer=STUDY+"变更")))
                changed = run["answer_layout"]["report_design"]["plan"]
                changed["figures"][0]["items"][0]["detail"] = "未审数据"
                self.assertNotIn("未审数据", visual_report(run))

    def test_revised_report_keeps_visuals_and_does_not_claim_approval(self):
        run, _, _, _ = self.render(STUDY, dict(figures=[dict(block=1, kind="compare", items=ROWS)]))
        from unittest.mock import Mock
        from lumileaf.ui.research import ResearchWorkspace
        run["workflow"] = dict(publication=dict(verdict="REVISED", cited=[1, 2]), quality="修订稿",
                               requirements=[dict(text="测试", status="未复审", refs=[])])
        for row in run["evidence"]:
            row.update(page=0)
        markdown = ResearchWorkspace.markdown_report(dict(name="报告"), run)
        self.assertIn("修改稿未复审", markdown)
        self.assertNotIn("已核实结论", markdown)
        self.assertIn(STUDY, markdown)
        workspace, reply = Mock(active=None), Mock(answer_snapshot=None)
        workspace.render_answer_layout.return_value = True
        ResearchWorkspace.render_research_reply(workspace, run, 0, reply, Mock())
        self.assertIn("未复审", reply.setText.call_args.args[0])
        html = visual_report(run)
        self.assertIn("修改稿未复审", html)
        self.assertNotIn("终审通过", html)
        self.assertIn('data-kind="compare"', html)
        self.assertEqual(html.count('href="#e1"'), 2)
        self.assertEqual(html.count('href="#e2"'), 1)

    def test_untrusted_items_isolated_without_rewriting_original(self):
        figs = [dict(block=1, kind="timeline", items=ROWS[::-1]),
                dict(block=1, kind="compare", items=[dict(ROWS[0], detail="远程访问"), ROWS[1]]),
                dict(block=1, kind="compare", items=[dict(ROWS[0], block=True), ROWS[1]]),
                dict(block=1, kind="compare", items=[dict(ROWS[0], detail="<script>bad"), ROWS[1]]),
                dict(block=1, kind="overview", items=ROWS, basis="proposal")]
        _, html, _, trace = self.render(STUDY, dict(figures=figs))
        self.assertEqual(sum("跳过" in msg for msg in trace), 4)
        self.assertIn("方案建议", html)
        self.assertNotIn("bad", html.split("<main>")[1].split("</main>")[0])
        self.assertEqual(html.count("甲采用本地访问。"), 1)

    def test_timeline_uses_dates_from_the_matching_line_only(self):
        doc = "2021年，**甲**【E1】采用本地访问。\n2022年，乙采用`远程访问`。【E2】"
        items = [dict(row, block=1, date="2099年") for row in ROWS]
        _, html, _, _ = self.render(doc, dict(figures=[dict(block=1, kind="timeline", items=items)]))
        self.assertEqual(re.findall(r'<span class="pr-date">([^<]+)', html), ["2021年", "2022年"])
        self.assertNotIn("2099年", html)
        for invalid in (items[::-1], [dict(items[0], label="甲\uFFFC"), items[1]]):
            plan = checked_plan(dict(figures=[dict(block=1, kind="timeline", items=invalid)]), sections(doc), TOOLS)
            self.assertFalse(plan["figures"])

    def test_model_chooses_from_checked_columns(self):
        for kind in ("dots", "trend", "bars"):
            run, html, prompt, _ = self.render(DATA, dict(figures=[
                dict(block=1, kind=kind, column=3, caption="周期", basis="example", values=[999])]))
            self.assertEqual([m["column"] for m in prompt["metrics"]], [2,3])
            self.assertEqual(run["answer_layout"]["report_design"]["plan"]["figures"][0]["kind"], kind)
            figure = html.split("<figure")[1].split("</figure>")[0]
            self.assertIn("写耗时", figure)
            self.assertIn("21", figure)
            self.assertNotIn("999", figure)
            self.assertIn("教学示例", figure)
            self.assertIn("<table", html)
        _, plain, _, _ = self.render(DATA, dict(engine="native", figures=[]))
        self.assertNotIn("<figure", plain)

    def test_reject_code_mixed_units_and_wrong_rows(self):
        doc = "甲 12 ms【E1】\n乙 14 ms【E2】"
        items = [dict(label="甲", detail="14 ms"), dict(label="乙", detail="14 ms")]
        plan = checked_plan(dict(figures=[dict(block=1, kind="compare", items=items)]), sections(doc), TOOLS)
        self.assertFalse(plan["figures"])
        self.assertFalse(list(metric_options(sections("```text\n"+DATA+"\n```"))))
        self.assertIsNone(selected_chart(DATA.replace("18 ms", "18 s"), dict(kind="dots", column=2)))
        self.assertIsNone(selected_chart(DATA.rsplit("\n",1)[0], dict(kind="trend", column=2)))
        self.assertIsNone(selected_chart("甲 2 次、乙 3 次、丙 4 次", dict(kind="trend", quotes=["乙 3 次", "甲 2 次", "丙 4 次"])))
        self.assertIsNone(selected_chart("高 - 12 ms、低 3 ms", dict(kind="dots",quotes=["12 ms、低","低 3 ms"])))
        self.assertIsNone(selected_chart(DATA.replace("写耗时", "比率（%）"), dict(kind="dots",column=3)))
