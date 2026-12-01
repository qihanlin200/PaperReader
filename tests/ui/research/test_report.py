"""Research table width, alignment and responsive sizing."""
import os
import unittest
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextLength, QTextTable
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from paperreader.ui.research_report import ResearchReportBrowser


class ResearchReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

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
            self.assertLessEqual(browser.height(), 640)
            self.assertIn("双卡实验条件", browser.toPlainText())
            self.assertGreater(browser.document().documentLayout().frameBoundingRect(table).width(),
                               browser.viewport().width() * .9)
        finally:
            browser.close()
            browser.deleteLater()
