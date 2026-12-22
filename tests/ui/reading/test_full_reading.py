from unittest.mock import patch

from PySide6.QtGui import QTextTable, QTextLength

from tests.ui.base import WindowTestCase
from paperreader.ui.reading_report import ReadingReportBrowser


class FullReadingUITests(WindowTestCase):
    def test_full_report_is_saved_separately_and_restored_after_switching(self):
        self.window.analysis_mode.setCurrentIndex(1)
        calls = []
        def model(config, key, messages, on_chunk=None, **kwargs):
            calls.append(messages)
            text = '## 整体架构与数据流\n\n完整报告。\n\n## 关键证据\n\n第 1 页'
            on_chunk(text)
            return text
        with patch('paperreader.ui.window.complete', side_effect=model):
            self.window.analyze()
            self.wait()
        self.assertEqual(len(calls), 1)
        analyses = self.library.get(self.paper['id'])['analyses']
        self.assertTrue(analyses['full']['complete'])
        self.assertNotIn('deep', analyses)
        self.assertIn('完整报告', self.window.summary.toPlainText())
        self.assertIsInstance(self.window.summary, ReadingReportBrowser)
        self.assertIn('paperreader-page://', self.window.summary.toHtml())
        self.window.analysis_mode.setCurrentIndex(2)
        self.assertNotIn('完整报告', self.window.summary.toPlainText())
        self.window.analysis_mode.setCurrentIndex(1)
        self.assertIn('完整报告', self.window.summary.toPlainText())
        self.window.analysis_mode.setCurrentIndex(2)
        with patch('paperreader.ui.window.complete', side_effect=model):
            self.window.analyze()
            self.wait()
        saved = self.library.get(self.paper['id'])['analyses']
        self.assertTrue(saved['deep']['complete'])
        self.assertTrue(saved['deep']['based_on_full_report'])
        self.assertEqual(saved['full']['report'], analyses['full']['report'])
        self.assertIn('完整报告', calls[1][1]['content'])
        self.assertEqual(self.errors, [])

    def test_refinement_routes_with_full_report_and_user_instruction(self):
        self.window.paper['analyses'] = {'full': {'complete': True, 'report': '已有全文报告'}}
        self.window.quote = '[来源：AI 分析，需结合论文核对]\n旧机制解释'
        self.window.question.setPlainText('架构没讲清楚，请进一步分析')
        captured = []
        def router(config, key, messages, **kwargs):
            captured.append(messages)
            return '{"intent":"deep","target":"analysis"}'
        with patch('paperreader.ui.window_parts.followup.complete', side_effect=router), \
                patch.object(self.window, 'analyze') as analyze:
            self.window.submit_request()
            self.wait()
        self.assertIn('已有完整全文精读报告：是', captured[0][1]['content'])
        self.assertIn('PDF 选区：无', captured[0][1]['content'])
        analyze.assert_called_once_with(mode='deep', paper=self.window.paper,
                                       instruction='架构没讲清楚，请进一步分析',
                                       previous_report='已有全文报告')

    def test_section_cards_preserve_outline_and_full_width_evidence_tables(self):
        browser = self.window.analysis_browsers['full']
        browser.set_markdown('## 论文概览\n\n核心观点\n\n## 关键证据\n\n'
                             '| 方法 | 结果 |\n| --- | --- |\n| A | 82% |')
        self.assertIn('核心观点', browser.toPlainText())
        levels = []
        block = browser.document().begin()
        while block.isValid():
            if block.blockFormat().headingLevel() == 2:
                levels.append(block.text())
            block = block.next()
        self.assertEqual(levels, ['论文概览', '关键证据'])
        tables = []
        def visit(frame):
            for child in frame.childFrames():
                if isinstance(child, QTextTable):
                    tables.append(child)
                visit(child)
        visit(browser.document().rootFrame())
        self.assertEqual(len(tables), 3)  # Two section cards, one evidence table.
        for table in tables:
            self.assertEqual(table.format().width().type(), QTextLength.Type.PercentageLength)
            self.assertEqual(table.format().width().rawValue(), 100)
