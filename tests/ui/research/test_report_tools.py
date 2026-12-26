"""The report toolchain is local, optional and scoped to the delivered answer."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QThreadPool
from PySide6.QtTest import QTest

from lumileaf.research_agent.report_tools import (
    comparisons, executable, sources_chart, selected_chart,
)
from lumileaf.research_agent.storage import content_id
from lumileaf.research_agent.report_design import design_report, sections
from lumileaf.research_agent.operations import RunLimit, traced_model
from lumileaf.research_agent.policy import Allowance
from lumileaf.ui.report_charts import chart_svg, chart_widget
from lumileaf.ui.research_html import visual_report

TABLE = "| 方法 | 平均时延 |\n|---|---|\n| 系统甲 | 24 ms【E1】 |\n| 系统乙 | 36 ms【E2】 |"
DOC = ("概述【E1】\n\n## 一、时延\n\n" + TABLE +
       "\n\n## 调用\n\n```mermaid\nsequenceDiagram\n A->>B: 请求\n```\n\n## 限制\n\n条件【E3】")


def sample():
    design = dict(version=1, answer_id=content_id(DOC),
                  plan=dict(engine="quarto", register="paper", toc="side", numbered=True,
                            figures=[dict(block=2, kind="bars")], sources="bars", mermaid=True))
    return dict(question="验证方案", status="已完成", answer=DOC, answer_layout={"report_design": design},
                evidence=[dict(title=t, kind="paper", text="依据", page=i)
                          for i, t in enumerate(("Paper A", "Paper B", "Paper C", "Uncited"))])


class ReportToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def design(self, doc, plan, policy=None, config=None):
        requests, trace = [], []
        def model(system, text):
            requests.append(json.loads(text))
            return json.dumps(plan) if isinstance(plan, dict) else plan
        run = dict(sample(), answer=doc, policy=policy or {})
        design = design_report(doc, run, run["evidence"], RunLimit(), lambda _, msg: trace.append(msg),
                               model, config)
        run["answer_layout"] = {"report_design": design}
        tools = []
        html = visual_report(run, tools)
        return html, tools, requests, trace

    def test_agent_adds_diagrams_after_review_without_visual_explainer(self):
        doc = "甲方向乙方提交申请。【E1】\n\n乙方向甲方回复结果。【E2】"
        edges = [{"block": 1, "from": "甲方", "to": "乙方", "label": "申请"},
                 {"block": 2, "from": "乙方", "to": "甲方", "label": "结果"}]
        plan = dict(diagrams=[dict(kind="sequence", block=2, edges=edges)],
                    reasons=dict(engine="短文适合单栏", mermaid="双方收发顺序需要对照"))
        html, used, calls, trace = self.design(doc, plan, policy=dict(local_tools=["local.mer"]))
        self.assertEqual(used, ["Mermaid"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["tools"], ["Mermaid"])
        self.assertIn("N0-&gt;&gt;N1: 申请", html)
        self.assertIn("N1-&gt;&gt;N0: 结果", html)
        for n in (1, 2):
            self.assertIn(f'href="#pr-b{n}"', html)
            self.assertEqual(html.count(f'href="#e{n}"'), 1)
        self.assertEqual(html.count("甲方向乙方提交申请。"), 1)
        self.assertNotIn("双方收发顺序需要对照", html)
        self.assertTrue(any("Mermaid · 选用 · 双方收发顺序需要对照" in s for s in trace))
        self.assertTrue(any("Visual Explainer · 未选用 · 本次未授权" in s for s in trace))
        read_text = Path.read_text
        def without_bundle(path, *args, **kwargs):
            if path.name == "mermaid.bundle.js":
                raise FileNotFoundError
            return read_text(path, *args, **kwargs)
        with patch.object(Path, "read_text", without_bundle):
            fallback, used, _, _ = self.design(doc, plan, policy=dict(local_tools=["local.mer"]))
            self.assertIn("Mermaid 不可用", used[0])
            self.assertNotIn('class="figure"', fallback)
            self.assertIn('href="#e2"', fallback)
        html, used, _, _ = self.design(doc, plan, policy=dict(local_tools=[]))
        self.assertNotIn('class="figure"', html)
        self.assertNotIn("N0-&gt;&gt;N1", html)
        self.assertFalse(used)

    @unittest.skipUnless(executable("quarto"), "Quarto missing")
    def test_all_three_tools_compose_without_changing_body(self):
        doc = "## 条件\n\n审核通过后发布。审核失败则退修。【E1】\n\n## 指标\n\n" + TABLE
        edges = [{"from": "审核", "to": "发布", "label": "通过"},
                 {"from": "审核", "to": "退修", "label": "失败"}]
        diagram = dict(kind="flowchart", block=1, edges=edges)
        html, used, _, trace = self.design(doc, dict(engine="quarto", toc="side",
            diagrams=[diagram, diagram], figures=[dict(kind="bars", block=2)]))
        self.assertEqual(used, ["Quarto", "Visual Explainer", "Mermaid"])
        self.assertEqual(html.count('data-kind="flowchart"'), 1)
        self.assertIn('N0 --&gt;|"通过"| N1', html)
        self.assertIn("审核通过后发布。审核失败则退修。", html)
        self.assertIn("2 幅插图", trace[-1])

    def test_unavailable_engine_and_malformed_reasons_are_traced(self):
        with patch("lumileaf.research_agent.report_design.executable", return_value=None):
            html, used, calls, trace = self.design("简短结论。", dict(
                engine="quarto", reasons=dict(engine="模型误选", mermaid="<b>bad</b>")))
        self.assertFalse(used)
        self.assertNotIn("Quarto", calls[0]["tools"])
        self.assertTrue(any("本机未找到" in line for line in trace))
        self.assertNotIn("模型误选", str(trace))
        self.assertNotIn("<b>bad", str(trace))
        self.assertIn("简短结论。", html)

    def test_identical_condition_and_outcome_do_not_repeat_the_sentence(self):
        doc = "校验通过后提交。校验失败则返回。"
        items = [dict(label=s, detail=s+"。") for s in ("校验通过后提交", "校验失败则返回")]
        html, _, _, _ = self.design(doc, dict(figures=[dict(
            kind="decision", block=1, caption=items[0]["label"], items=items)]))
        figure = html.split("<figure", 1)[1].split("</figure>", 1)[0]
        self.assertEqual(figure.count("校验通过后提交"), 1)
        self.assertNotIn("pr-arrow", figure)
        self.assertIn(doc, html)

    def test_unverified_edges_are_rejected_individually_and_on_reopen(self):
        doc = "作者向编辑提交。编辑向作者退回。【E1】"
        a = {"from": "作者", "to": "编辑", "label": "提交"}
        b = {"from": "编辑", "to": "作者", "label": "退回"}
        good = dict(kind="sequence", block=1, edges=[a,b], code="click N0 evil")
        invalid = [dict(good, edges=[b,a]), dict(good, edges=[a,dict(b, label="提交")]),
                   dict(good, edges=[a,dict(b, block=True)]), dict(good, edges=[a,dict(b, label="退回\nend")]),
                   dict(good, edges=[a,dict(b, to="未知")]), dict(good, edges=[a,{}])]
        html, used, _, trace = self.design(doc, dict(diagrams=invalid+[good]))
        self.assertEqual(used, ["Mermaid"])
        self.assertEqual(sum("跳过一幅 Mermaid" in line for line in trace), len(invalid))
        self.assertNotIn("click N0 evil", html)
        run = dict(sample(), answer=doc, answer_layout={"report_design": dict(
            version=1, answer_id=content_id(doc), plan=dict(diagrams=invalid))})
        self.assertNotIn('class="figure"', visual_report(run))
        self.assertIn("作者向编辑提交。", visual_report(run))

    @unittest.skipUnless(executable("quarto"), "Quarto missing")
    def test_agent_can_choose_either_engine_for_identical_short_report(self):
        doc = "## 试验\n\n先收集再验证，最后发布。\n\n样本有限【E1】"
        plain, used, _, _ = self.design(doc, dict(engine="native", toc="none"))
        self.assertFalse(used)
        self.assertNotIn("<nav", plain)
        rich, used, calls, _ = self.design(doc, dict(
            engine="quarto", register="editorial", toc="top", numbered=True,
            groups=[dict(start=1, end=2, style="columns", ratio=35)],
            figures=[dict(block=1, kind="replay", nodes=["收集", "验证", "发布"])]))
        self.assertEqual(used, ["Quarto", "Visual Explainer"])
        self.assertEqual(calls[0]["sections"], sections(doc))
        self.assertIn("Quarto", calls[0]["tools"])
        self.assertIn('class="columns"', rich)
        self.assertIn('class="ve-chart ve-steps"', rich)
        self.assertIn('href="#sec1"', rich)
        self.assertIn('data-register="editorial"', rich)
        for html in (plain, rich):
            self.assertIn('href="#e1"', html)
            self.assertEqual(html.count("先收集再验证"), 1)
            self.assertEqual(html.count("样本有限"), 1)

    def test_sourced_charts_and_rejected_figures(self):
        doc = "记录 8 条成功、12 条失败。\n\n|方法|次数|比例|\n|---|---|---|\n|甲|8|40%|\n|乙|12|60%|"
        plan = dict(groups=[dict(start=1, style="lead")], figures=[
            dict(block=1, kind="stack", quotes=["8 条成功", "12 条失败"]),
            dict(block=1, kind="bars", quotes=["8 条成功", "13 条失败"]),
            dict(block=1, kind="flow", nodes=["失败", "成功"]),
            dict(block=2, kind="waffle", column=3, row=2)])
        html, tools, _, trace = self.design(doc, plan)
        self.assertEqual(tools, ["Visual Explainer"])
        for item in ('class="pr-lead"', 'class="ve-svg ve-stack"', 'class="ve-waffle"', '乙 60%', '<table'):
            self.assertTrue(item in html, item)
        self.assertEqual(sum("跳过" in line for line in trace), 2)
        self.assertNotIn("13 条失败", html)
        self.assertIsNone(selected_chart("108 条成功、12 条失败", plan["figures"][0]))
        self.assertIsNone(selected_chart("成功 8%、失败 12%", dict(kind="bars", quotes=["成功 8", "失败 12"])))
        self.assertIsNone(selected_chart("甲 -8，乙 12", dict(kind="bars", quotes=["甲 -8", "乙 12"])))
        self.assertIsNone(selected_chart("8 条成功、12 次失败", dict(
            kind="stack", quotes=["8 条成功", "12 次失败"])))
        self.assertIsNone(selected_chart(doc.replace("40%", "12%"), dict(kind="stack", column=3)))

    def test_denied_or_stale_layout_does_not_invoke_tools(self):
        plan = dict(engine="quarto", register="paper", sources="stack", mermaid=True,
                    groups=[dict(start=1, style="lead")])
        with patch("lumileaf.ui.research_html.executable") as cli:
            html, tools, calls, _ = self.design(DOC, plan, policy=dict(local_tools=[]))
            self.assertEqual(calls[0]["tools"], [])
            self.assertFalse(tools)
            self.assertNotIn("sources", calls[0])
            self.assertIn("sequenceDiagram", html)
            tools = []
            html = visual_report(dict(sample(), answer=DOC+"改动"), tools)
            self.assertIn("改动", html)
            self.assertIn("不符", tools[0])
            cli.assert_not_called()

    def test_excerpt_captions_tabs_and_wrapped_flow(self):
        doc = "发布规则要求独立审计通过，且留出选择集严格改善。\n\n回退规则保留原版本。"
        plan = dict(groups=[dict(start=1, end=2, style="tabs", labels=["发布规则", "回退规则"])],
                    figures=[dict(block=1, kind="flow", nodes=["独立审计通过", "留出选择集严格改善"],
                                  caption="发布规则", position="right")])
        html, tools, _, _ = self.design(doc, plan)
        self.assertEqual(tools, ["Visual Explainer"])
        for item in ('class="pr-aside"', 'data-label="回退规则"', '<figcaption>发布规则</figcaption>',
                     'class="sub"', 'class="ve-svg ve-flow"'):
            self.assertTrue(item in html, item)
        plan["figures"][0]["caption"] = "不存在的推论"
        plan["groups"][0]["labels"][1] = "不存在的推论"
        html, _, _, _ = self.design(doc, plan)
        self.assertNotIn("不存在的推论", html)

    def test_invalid_layout_and_capacity_fallback(self):
        for plan in ("<script>bad()</script>", dict(groups=[dict(start=1, end=2)]),
                     dict(groups=[dict(start=1), dict(start=1)])):
            html, tools, _, trace = self.design(DOC, plan)
            self.assertFalse(tools)
            self.assertIn("排版回退", trace[-1])
            self.assertIn("系统乙", html)
            self.assertNotIn("bad()", html)
        _, _, calls, trace = self.design(DOC, {}, config={"max_input_tokens": 40})
        self.assertFalse(calls)
        self.assertIn("容量", trace[-1])

    def test_optional_design_respects_budget_and_reserves_publication_time(self):
        call = Mock()
        for budget, seconds in ((0, 300), (3, 1)):
            limit = RunLimit(seconds)
            limit.allowance = Allowance(dict(max_model_calls=budget), {})
            def dispatch(system, text):
                return traced_model(call, {}, "", [], None, limit, None, optional=True)
            record = design_report(DOC, dict(sample(), policy={}), [], limit, Mock(), dispatch, {})
            self.assertEqual(record["answer_id"], content_id(DOC))
            self.assertEqual(record["plan"]["engine"], "native")
            self.assertEqual(limit.allowance.snapshot()["model_calls"], 0)
            call.assert_not_called()

    def test_auto_selection_does_not_chart_incompatible_values_or_code(self):
        run = sample()
        run.pop("answer_layout")
        tools = []
        visual_report(run, tools)
        self.assertNotIn("Quarto", tools)
        self.assertNotIn("Visual Explainer", tools)
        self.assertEqual(list(comparisons(TABLE))[0]["rows"], [("系统甲", "24"), ("系统乙", "36")])
        for body in (TABLE.replace("36 ms", "36 s"), TABLE.replace("36", "-36"),
                     TABLE.replace("24 ms", "未测"), "```text\n" + TABLE + "\n```"):
            self.assertFalse(list(comparisons(body)))
        self.assertIsNone(sources_chart("【E1】【E1】【E2】", sample()["evidence"]))
        self.assertIsNone(sources_chart(DOC, sample()["evidence"], [1, 2]))
        chart = sources_chart(DOC, sample()["evidence"])
        self.assertEqual(chart["rows"], [("Paper A", "1"), ("Paper B", "1"), ("Paper C", "1")])

    def test_visual_explainer_renders_actual_scaled_bars(self):
        chart = next(comparisons(TABLE))
        svg = chart_svg(chart)
        self.assertIn('class="ve-bars"', svg)
        self.assertEqual(svg.count("<rect "), 2)
        self.assertIn("系统甲", svg)
        self.assertIn("36", svg)
        widget = chart_widget(chart)
        self.addCleanup(widget.close)
        self.assertTrue(widget.layout().itemAt(1).widget().renderer().isValid())
        chart["rows"][0] = ("<script>bad</script>", "24")
        self.assertNotIn("<script>", chart_svg(chart))

    def test_missing_chart_asset_preserves_original_table(self):
        with patch("lumileaf.ui.report_charts._script", side_effect=FileNotFoundError), \
                patch("lumileaf.ui.research_html.executable", return_value=None):
            html = visual_report(sample())
            self.assertIn("系统甲", html)
            self.assertNotIn('class="ve-bars"', html)

    def test_disabled_tools_keep_source_and_skip_rendering_and_export_commands(self):
        run = dict(sample(), policy={"local_tools": []})
        tools = []
        with patch("lumileaf.ui.research_html.executable") as cli, \
                patch("lumileaf.ui.research_html.chart_html") as chart:
            html = visual_report(run, tools)
        cli.assert_not_called()
        chart.assert_not_called()
        self.assertFalse(tools)
        self.assertNotIn('class="figure"', html)
        self.assertIn("sequenceDiagram", html)
        self.assertIn("系统甲", html)
        self.assertIn('href="#sec3"', html)

    def test_missing_quarto_fall_back_without_losing_report(self):
        with patch("lumileaf.research_agent.report_tools.executable", return_value=None), \
                patch("lumileaf.ui.research_html.executable", return_value=None):
            tools = []
            html = visual_report(sample(), tools)
            self.assertIn("Quarto 不可用，已用内置目录", tools)
            self.assertIn('href="#sec2"', html)
            self.assertIn('href="#e2"', html)
            self.assertIn("Visual Explainer", tools)

    @unittest.skipUnless(executable("quarto"), "Quarto missing")
    def test_quarto_export_in_worker_preserves_links_and_never_executes_content(self):
        from lumileaf.ui.research import ReportExportJob
        run = sample()
        run["answer"] += "\n\n```{python}\nraise Exception('must not execute')\n```"
        run["answer_layout"]["report_design"]["answer_id"] = content_id(run["answer"])
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "result.html"
            job = ReportExportJob(run, path)
            result = []
            job.events.update.connect(lambda kind, value: result.append((kind, value)))
            pool = QThreadPool()
            pool.start(job)
            self.assertTrue(pool.waitForDone(40000))
            QTest.qWait(20)
            self.assertEqual(result[0][0], "done", result)
            html = path.read_text()
            self.assertIn('class="header-section-number"', html)
            self.assertNotIn("PRHeading", html)
            self.assertIn("must not execute", html)
            self.assertIn('href="#e3"', html)
            self.assertNotIn("Uncited", html)
            self.assertIn("Mermaid", result[0][1])
            self.assertIn("Visual Explainer", result[0][1])
            self.assertIn("Quarto", result[0][1])
