"""The report toolchain is local, optional and scoped to the delivered answer."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QThreadPool
from PySide6.QtTest import QTest

from paperreader.research_agent.report_tools import (
    comparisons, executable, report_plan, sources_chart,
)
from paperreader.ui.report_charts import chart_svg, chart_widget
from paperreader.ui.research_html import visual_report

TABLE = "| 方法 | 平均时延 |\n|---|---|\n| 系统甲 | 24 ms【E1】 |\n| 系统乙 | 36 ms【E2】 |"
DOC = ("概述【E1】\n\n## 一、时延\n\n" + TABLE +
       "\n\n## 调用\n\n```mermaid\nsequenceDiagram\n A->>B: 请求\n```\n\n## 限制\n\n条件【E3】")


def sample():
    return dict(question="验证方案", status="已完成", answer=DOC,
                evidence=[dict(title=t, kind="paper", text="依据", page=i)
                          for i, t in enumerate(("Paper A", "Paper B", "Paper C", "Uncited"))])


class ReportToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_auto_selection_does_not_chart_incompatible_values_or_code(self):
        self.assertFalse(report_plan("简短解释", []))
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
        with patch("paperreader.ui.report_charts._script", side_effect=FileNotFoundError), \
                patch("paperreader.ui.research_html.executable", return_value=None):
            html = visual_report(sample())
            self.assertIn("系统甲", html)
            self.assertNotIn('class="ve-bars"', html)

    def test_disabled_tools_keep_source_and_skip_rendering_and_export_commands(self):
        run = dict(sample(), policy={"local_tools": []})
        self.assertFalse(report_plan(DOC, run["evidence"], []))
        tools = []
        with patch("paperreader.ui.research_html.executable") as cli, \
                patch("paperreader.ui.research_html.chart_html") as chart:
            html = visual_report(run, tools)
        cli.assert_not_called()
        chart.assert_not_called()
        self.assertFalse(tools)
        self.assertNotIn('class="figure"', html)
        self.assertIn("sequenceDiagram", html)
        self.assertIn("系统甲", html)
        self.assertIn('href="#sec3"', html)

    def test_missing_quarto_fall_back_without_losing_report(self):
        with patch("paperreader.research_agent.report_tools.executable", return_value=None), \
                patch("paperreader.ui.research_html.executable", return_value=None):
            tools = []
            html = visual_report(sample(), tools)
            self.assertIn("Quarto 不可用，已用内置目录", tools)
            self.assertIn('href="#sec2"', html)
            self.assertIn('href="#e2"', html)
            self.assertIn("Visual Explainer", tools)

    @unittest.skipUnless(executable("quarto"), "Quarto missing")
    def test_quarto_export_in_worker_preserves_links_and_never_executes_content(self):
        from paperreader.ui.research import ReportExportJob
        run = sample()
        run["answer"] += "\n\n```{python}\nraise Exception('must not execute')\n```"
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
