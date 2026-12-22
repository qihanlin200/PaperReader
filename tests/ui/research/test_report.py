"""Research table width, alignment and responsive sizing."""
import os
import unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextLength, QTextTable
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from paperreader.ui.research_cards import ResearchConclusions, text_chunks
from paperreader.ui.research_report import ResearchReportBrowser


class ResearchReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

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
