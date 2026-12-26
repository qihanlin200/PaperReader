"""Research table width, alignment and responsive sizing."""
import os
import unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextLength, QTextTable
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from lumileaf.ui.research_cards import ResearchConclusions, text_chunks
from lumileaf.ui.research_report import ResearchReportBrowser


class ResearchReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_report_visuals_use_explicit_steps_and_verified_locations(self):
        from lumileaf.research_agent.report_format import section_title, source_labels, visual_markdown
        steps = "**执行任务 → 生成候选 → 通过验证 → 注入下一轮。**"
        code = "```text\n" + steps + "\n```"
        self.assertEqual(visual_markdown(code), code)
        result = visual_markdown(steps)
        self.assertIn("flowchart TD", result)
        self.assertEqual(result.count("-->"), 3)
        self.assertEqual(visual_markdown(result), result)
        self.assertEqual(section_title(2, "三、如何验证"), "02  如何验证")
        labels = source_labels([dict(kind="paper", title="Alpha: Details", text="依据", page=2),
                                dict(kind="paper", title="Beta", level="题名", page=0)])
        self.assertIn("Alpha p.3", labels[1])
        self.assertNotIn("p.1", labels[2])

    def test_code_fences_keep_one_frame_per_block_and_literal_whitespace(self):
        from html import escape
        from lumileaf.ui.research_html import visual_report
        tree = ("skills/ticket_export/\n  SKILL.md\n  scripts/query.py\n"
                "  resources/schema.json\n  tests/test_query.py\n  .memory.md")
        code = '\nif a < b and c > 0:\n\tprint("</code><script>")\n\n    # 【E1】 & **原样**'
        answer = f"目录【E1】\n```text\n{tree}\n```\n~~~python\n{code}\n~~~~\n后文"
        run = dict(question="示例", status="已完成", answer=answer,
                   evidence=[dict(kind="paper", title="Study", page=2, text="依据")])
        report = visual_report(run)
        self.assertEqual(report.count("<pre>"), 2)
        for block in (tree, code):
            self.assertIn(f"<pre><code>{escape(block)}</code></pre>", report)
        self.assertEqual(report.count('href="#e1"'), 1)
        self.assertIn("后文", report)

    def test_nested_example_and_disabled_mermaid_stay_literal(self):
        from lumileaf.ui.research_html import _block
        diagram = "```mermaid\nflowchart TD\n  A --> B\n```"
        literal = _block("````markdown\n" + diagram + "\n````", {}, True)
        self.assertEqual(literal, "<pre><code>" + diagram.replace(">", "&gt;") + "</code></pre>")
        self.assertEqual(_block(diagram, {}, False), "<pre><code>flowchart TD\n  A --&gt; B</code></pre>")
        self.assertEqual(_block("~~~text\n  unfinished\n\n  end", {}, False),
                         "<pre><code>  unfinished\n\n  end</code></pre>")

    def test_html_embeds_diagram_and_only_published_evidence(self):
        from lumileaf.ui.research_html import visual_report
        run = dict(question="<script>question</script>", status="部分完成",
                   answer="结论【E1】\n\n## 时序\n\n```mermaid\nsequenceDiagram\n  A->>B: 更新\n```",
                   evidence=[dict(kind="paper", title="Study", page=2, text="<script>unsafe</script>"),
                             dict(kind="paper", title="excluded", text="hidden")],
                   workflow=dict(requirements=[], publication=dict(cited=[1]), draft="private draft"))
        report = visual_report(run)
        for part in ('href="#e1"', 'id="e1"', 'class="figure"', 'lumileafMermaid.render',
                     'Study p.3', 'A-&gt;&gt;B', '&lt;script&gt;unsafe'):
            self.assertIn(part, report)
        for part in ("private draft", "excluded</summary>", "<script>unsafe", "<script>question"):
            self.assertNotIn(part, report)
        run.update(status="未发布")
        run["workflow"].update(requirements=[dict(text="目标")])
        with self.assertRaises(ValueError):
            visual_report(run)

    def test_long_report_keeps_both_tables_and_links_across_batches(self):
        browser = ResearchConclusions(line_height=170)
        self.addCleanup(browser.close)
        browser.resize(774, 520)
        browser.show()
        rows = [f"| 方法 {i} | {'工程实践与证据边界' * 14} | [【E{i}】](research-content:20-{i}) |"
                for i in range(1, 19)]
        table = "| 文献 | 方法 | 依据 |\n|---|---|---|\n" + "\n".join(rows)
        self.assertGreater(len(table), browser.batch_chars)
        second = table.replace(" | 依据 |", " | 依据 | 备注 |").replace(
            "|---|---|---|", "|---|---|---|---|").replace(") |", ") | 已核对 |")
        body = f"## 角色图谱\n\n{table}\n\n核查结果\n\n{second}\n\n后续说明"
        browser.show_cards([("已核实结论", body, True, "", "", False)])
        for _ in browser.batches[1:]:
            browser.append_batch()
        doc = browser.document()
        tables = [f for f in doc.rootFrame().childFrames() if isinstance(f, QTextTable) and f.columns() > 1]
        self.assertEqual([(f.rows(), f.columns()) for f in tables], [(19, 3), (19, 4)])
        for frame in tables:
            block = frame.cellAt(18, 2).firstCursorPosition().block()
            self.assertIn("research-content:20-18", [it.fragment().charFormat().anchorHref() for it in block])
        self.assertEqual(browser.toPlainText().count("已核实结论"), 1)
        self.assertIn("后续说明", browser.toPlainText())
        self.assertNotIn("|", browser.toPlainText())

    def test_oversize_table_repeats_header_and_never_splits_a_row(self):
        header = "方法 | 结果\n:--- | ---:\n"
        rows = [f"方法 {n} | 结果 {n}\n" for n in range(25)]
        rows[3] = "长行 | " + "证据" * 80 + " [【E1】](research-content:0-1)\n"
        parts = list(text_chunks(header + "".join(rows), markdown=True, batch_chars=90))
        self.assertGreater(len(parts), 2)
        self.assertTrue(all(p.startswith(header) and p != header for p in parts))
        self.assertEqual([row for p in parts for row in p[len(header):].splitlines(keepends=True)], rows)

    def test_table_like_code_and_plain_text_do_not_gain_headers(self):
        table = "| Key | Value |\n|---|---|\n" + "| row | value |\n" * 24
        code = "~~~md\n" + table + "~~~\n"
        chunks = list(text_chunks(code, markdown=True, batch_chars=90))
        self.assertEqual(sum(p.count("| Key |") for p in chunks), 1)
        self.assertTrue(all(p.startswith("~~~md\n") and p.rstrip().endswith("~~~") for p in chunks))
        self.assertEqual("".join(text_chunks(table, markdown=False, batch_chars=90)), table)

    def test_table_fills_viewport_and_numeric_column_aligns_right(self):
        browser = ResearchReportBrowser()
        try:
            browser.resize(900, 300)
            browser.set_markdown("| 方法 | 运行条件 | 结果 |\n| --- | --- | --- |\n"
                                 "| 方法 A | 相同数据集和单卡实验条件 | 82% |\n"
                                 "| 方法 B | 相同数据集和双卡实验条件 | 85% |")
            browser.show()
            QTest.qWait(60)
            table = next(frame for frame in browser.document().rootFrame().childFrames()
                         if isinstance(frame, QTextTable))
            self.assertEqual(table.format().width().type(), QTextLength.Type.PercentageLength)
            self.assertEqual(table.format().width().rawValue(), 100)
            self.assertGreater(browser.document().documentLayout().frameBoundingRect(table).width(),
                               browser.viewport().width() * .9)
            self.assertEqual(table.cellAt(1, 2).firstCursorPosition().blockFormat().alignment(),
                             Qt.AlignmentFlag.AlignRight)
            widths = table.format().columnWidthConstraints()
            self.assertGreater(widths[1].rawValue(), widths[2].rawValue())
            browser.resize(360, browser.height())
            QTest.qWait(60)
            self.assertGreaterEqual(browser.viewport().height(), browser.document().size().height())
            self.assertIn("双卡实验条件", browser.toPlainText())
            self.assertGreater(browser.document().documentLayout().frameBoundingRect(table).width(),
                               browser.viewport().width() * .9)
        finally:
            browser.close()
            browser.deleteLater()

    def test_long_table_reflows_without_inner_scrollbars(self):
        browser = ResearchReportBrowser()
        self.addCleanup(browser.close)
        browser.resize(430, 250)
        browser.show()
        browser.set_markdown("| 名称 | 核对方法 |\n|---|---|\n" +
                             "".join(f"| 方案 {n} | {'上下文对比验证' * 10} |\n" for n in range(16)))
        QTest.qWait(60)
        narrow = browser.height()
        self.assertGreater(narrow, 640)
        for width in (430, 940, 430):
            browser.resize(width, browser.height())
            QTest.qWait(60)
            self.assertGreaterEqual(browser.viewport().height(), browser.document().size().height())
            self.assertFalse(browser.verticalScrollBar().isVisible())
            self.assertFalse(browser.horizontalScrollBar().isVisible())
            self.assertEqual(browser.verticalScrollBar().maximum(), 0)
            if width == 940:
                self.assertLess(browser.height(), narrow)
