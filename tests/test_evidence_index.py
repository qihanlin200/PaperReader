import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from paperreader.services.evidence_index import evidence_tree, split_segment_index
from paperreader.ui.markdown import MarkdownBrowser


class EvidenceIndexTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_index_is_hidden_from_readable_segment(self):
        detail, index = split_segment_index(
            '## 方法\n正文\n\n# 证据索引\n主题：方法\n- 主张：有依据')
        self.assertEqual(detail, '## 方法\n正文')
        self.assertIn('主张：有依据', index)
        tree = evidence_tree([{'title': '第 1 段', 'pages': '第 1 页',
                               'text': '## 方法\n正文\n\n# 证据索引\n主题：方法\n- 主张：有依据'}])
        self.assertEqual(tree['groups'][0]['segments'][0]['topic'], '方法')
        self.assertEqual(tree['paper']['groups'], ['G1'])
        self.assertEqual(tree['groups'][0]['segments'][0]['entries'][0]['id'], 'S1-E1')
        page_tree = evidence_tree([{'title': '第 1 段', 'pages': '第 1—2 页',
                                    'text': '正文\n# 证据索引\n主题：方法\n- 主张：依据第 2 页'}])
        self.assertEqual(page_tree['groups'][0]['segments'][0]['entries'][0]['pages'], [2])

    def test_stream_updates_only_live_tail_and_status_footer(self):
        browser = MarkdownBrowser(reading_style=True)
        stable = '# 分段报告\n\n## 第一段\n\n已完成内容'
        browser.set_status_html('<p>运行中</p>')
        with patch.object(browser, '_replace_html', wraps=browser._replace_html) as replace:
            browser.set_streamed_markdown(stable, '\n\n## 第二段\n\n前半段')
            initial_rebuilds = replace.call_count
            browser.set_streamed_markdown(stable, '\n\n## 第二段\n\n前半段与后半段')
            browser.set_status_html('<p>已运行 10 秒</p>')
            self.assertEqual(replace.call_count, initial_rebuilds)
            self.assertEqual(browser.toPlainText().count('已完成内容'), 1)
            self.assertIn('前半段与后半段', browser.toPlainText())
            browser.set_streamed_markdown(stable + '\n\n## 第二段\n\n完整内容',
                                          '\n\n## 第三段\n\n开始')
            self.assertEqual(replace.call_count, initial_rebuilds)
            self.assertEqual(browser.toPlainText().count('完整内容'), 1)
            self.assertIn('已运行 10 秒', browser.toPlainText())
            self.assertLess(browser.toPlainText().index('完整内容'), browser.toPlainText().index('已运行 10 秒'))
            self.assertEqual(browser.document().lastBlock().text(), '已运行 10 秒')
            self.assertEqual(browser.document().begin().text(), '分段报告')
            self.assertEqual(browser.document().begin().blockFormat().headingLevel(), 1)
            browser.set_status_html('<p>完成</p>')
            browser.set_streamed_markdown(stable + '\n\n## 第二段\n\n完整内容',
                                          '\n\n## 第三段\n\n开始续写')
            self.assertEqual(browser.toPlainText().count('完整内容'), 1)
            self.assertIn('开始续写', browser.toPlainText())
        browser.deleteLater()

    def test_status_footer_can_clear_without_leaving_a_blank_block(self):
        browser = MarkdownBrowser(reading_style=True)
        browser.set_markdown('# 精读报告\n\n模型：deepseek-flash')
        browser.set_status_html('<p>精读已完成</p>')
        self.assertEqual(browser.document().lastBlock().text(), '精读已完成')
        self.assertEqual(browser.document().begin().text(), '精读报告')
        browser.set_status_html('')
        self.assertEqual(browser.document().lastBlock().text(), '模型：deepseek-flash')
        self.assertEqual(browser.document().begin().text(), '精读报告')
        self.assertEqual(browser.document().begin().blockFormat().headingLevel(), 1)
        browser.deleteLater()
