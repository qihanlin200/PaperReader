from tests.ui.base import WindowTestCase
import json
import time
from unittest.mock import patch
import fitz


class WorkbenchColumnTests(WindowTestCase):
    def test_note_edit_and_preview_buttons_share_the_report_layout(self):
        from PySide6.QtWidgets import QTabWidget
        notes = self.window.notes
        notes.setPlainText('# 我的笔记\n\n正文')
        self.window.show()
        self.window.findChild(QTabWidget, 'AnalysisTabs').setCurrentWidget(notes)
        self.app.processEvents()
        preview, edit = notes.view_buttons
        self.assertEqual(edit.height(), self.window.deep_view_buttons['report'].height())
        self.assertLessEqual(abs(edit.width() - preview.width()), 1)
        self.assertEqual(preview.geometry().right() + 1, edit.geometry().left())
        preview.click()
        self.assertIs(notes.tabs.currentWidget(), notes.preview)
        self.assertIn('正文', notes.preview.toPlainText())
        edit.click()
        self.assertIs(notes.tabs.currentWidget(), notes.source)
        self.assertEqual(notes.toPlainText(), '# 我的笔记\n\n正文')

    def test_note_preview_reads_latest_text_each_time_it_is_opened(self):
        from PySide6.QtCore import QSignalBlocker
        editor = self.window.notes
        editor.setPlainText("# 第一次修改")
        editor.tabs.setCurrentWidget(editor.preview)
        self.assertEqual(editor.preview.toPlainText(), "第一次修改")
        editor.tabs.setCurrentWidget(editor.source)
        with QSignalBlocker(editor.source):
            editor.setPlainText("## 第二次修改\n\n**最新内容**")
        editor.tabs.setCurrentWidget(editor.preview)
        self.assertEqual(editor.preview.toPlainText(), "第二次修改\n最新内容")
        self.assertIn("<h2", editor.preview.browsers[0].document().toHtml())

    def test_analysis_status_isolated_by_paper_and_mode(self):
        with patch('paperreader.ui.window.complete', side_effect=self.model):
            self.window.analyze(); self.wait()
        self.assertIn('已完成', self.window.summary.toPlainText())
        self.window.analysis_mode.setCurrentIndex(2)
        self.assertEqual(self.window.summary._status_html, '')
        self.window.analysis_mode.setCurrentIndex(0)
        self.assertIn('已完成', self.window.summary.toPlainText())
        doc = fitz.open(); doc.new_page().insert_text((72, 72), 'Another analysis paper')
        other = self.library.import_pdf(doc.tobytes(), 'Other'); doc.close()
        first_id = self.window.paper['id']
        self.window.reload(other['id'])
        self.assertEqual(self.window.summary._status_html, '')
        self.window.reload(first_id)
        self.assertIn('已完成', self.window.summary.toPlainText())

    def test_analysis_can_restart_and_continue_preserves_partial(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QTextCursor
        from PySide6.QtTest import QTest
        from paperreader.services.analysis import AnalysisStopped

        window = self.window
        requests = []
        def model(config, key, messages, on_chunk=None, *, cancel=None):
            requests.append(messages)
            if len(requests) <= 2:
                on_chunk(f"第{len(requests)}次的部分内容。")
                if cancel.wait(2):
                    raise AnalysisStopped()
            on_chunk("续读完成。")
            return "续读完成。"

        with patch('paperreader.ui.window.complete', side_effect=model):
            for index in (1, 2):
                self.assertEqual(window.send_button.text(), "发送 ↑")
                window.read_button.click()
                self.assertEqual(window.send_button.text(), "停止")
                self.assertEqual(window.read_button.text(), "停止")
                deadline = time.monotonic() + 1.5
                while f"第{index}次的部分内容" not in window.summary.toPlainText() and time.monotonic() < deadline:
                    QTest.qWait(10)
                self.assertIn(f"第{index}次的部分内容", window.summary.toPlainText())
                (window.read_button if index == 1 else window.send_button).click()
                self.wait()
                self.assertEqual(window.read_button.text(), "阅读")
                self.assertEqual(window.send_button.text(), "发送 ↑")
                self.assertIn("继续阅读", window.summary.toPlainText())
                self.assertTrue(self.library.get(window.paper['id'])['analyses']['quick']['stopped'])
            self.assertEqual(len(requests[1]), 2)  # A fresh run excludes the partial answer.
            window.reload(window.paper["id"])
            link = window.summary.document().find("继续阅读")
            self.assertFalse(link.isNull())
            link.setPosition(link.selectionStart())
            link.movePosition(QTextCursor.MoveOperation.NextCharacter)
            href = link.charFormat().anchorHref()
            self.assertEqual(href, "paperreader-analysis:continue")
            window.summary.anchorClicked.emit(QUrl(href))
            self.wait()
        self.assertEqual(requests[2][-2]["content"], "第2次的部分内容。")
        self.assertIn("第2次的部分内容。续读完成。", window.summary.toPlainText())
        self.assertNotIn("继续阅读", window.summary.toPlainText())
        self.assertEqual(self.errors, [])

    def test_deep_progress_waits_for_synthesis_and_final_save(self):
        import threading
        from PySide6.QtTest import QTest
        release = threading.Event()
        def staged(_pages, _config, _key, _mode, _complete, emit, **_kwargs):
            def event(kind, **fields):
                emit(json.dumps({'kind': kind, **fields}, ensure_ascii=False))
            event('plan', plan='v6', total=23, segment_total=22)
            for index in range(22):
                event('checkpoint', title=f'全文精读 · 第 {index+1}/22 段', text='分段内容')
            event('phase', phase='synthesis', round=1, total=8)
            for index in range(5):
                event('checkpoint', title=f'精读证据整理 · 第 1 轮 {index+1}/8 组', text='证据内容')
            release.wait(3)
            event('phase', phase='final')
            event('checkpoint', title='生成全文精读总报告', text='最终内容')
            return dict(scope='全部原文', text='最终内容', report='最终内容',
                        segments_text='分段内容', segments=22)
        self.window.analysis_mode.setCurrentIndex(2)
        with patch('paperreader.ui.window.run_analysis', side_effect=staged):
            try:
                self.window.analyze()
                deadline = time.monotonic() + 2
                while len(self.window.paper.get('analyses', {}).get('deep', {}).get('resume', {}).get('completed', [])) < 27 \
                        and time.monotonic() < deadline:
                    QTest.qWait(10)
                self.assertTrue(self.window.busy)
                self.assertGreaterEqual(self.window.analysis_progress_bar.value(), 75)
                self.assertLess(self.window.analysis_progress_bar.value(), 100)
                self.assertNotIn('100%', self.window.analysis_progress_label.text())
                self.window.persist()
                self.assertNotEqual(self.window.statusBar().currentMessage(), '已保存到本地')
            finally:
                release.set()
                self.wait()
        self.assertEqual(self.window.analysis_progress_bar.value(), 100)
        self.assertEqual(self.window.analysis_progress_label.text(), '100%')
        self.assertEqual(self.errors, [])

    def test_deep_stream_updates_do_not_rebuild_completed_segments(self):
        from paperreader.ui.markdown import MarkdownBrowser
        self.window.analysis_mode.setCurrentIndex(2)
        self.window.select_deep_view('segments')
        browser = self.window.analysis_browsers['deep_segments']
        self.assertIsInstance(browser, MarkdownBrowser)
        draft_key = self.paper['id'] + ':deep'
        stable = '# 分段报告\n\n## 第 1 段\n\n已完成证据 [第 1 页]'
        with patch.object(browser, '_replace_html', wraps=browser._replace_html) as replace:
            for count in range(1, 40):
                live = '\n\n## 第 2 段\n\n' + '正在生成。' * count
                self.window.summary_drafts[draft_key] = dict(
                    report='精读报告等待中', segments=stable + live,
                    segments_stable=stable, segments_live=live)
                self.window.refresh_analysis()
            self.assertLessEqual(replace.call_count, 2)
            self.assertEqual(browser.toPlainText().count('已完成证据'), 1)
            self.assertIn('正在生成。' * 39, browser.toPlainText())
            self.assertIn('paperreader-page://open', browser.document().toHtml())

    def test_deep_index_is_saved_but_not_shown_in_segment_view(self):
        calls = 0
        def model(config, key, messages, on_chunk=None, *, cancel=None, on_usage=None):
            nonlocal calls
            calls += 1
            if calls == 1:
                answer = ('分段内容与证据 [第 1 页]\n\n# 证据索引\n'
                          '主题：方法\n- 主张：方法有效；依据：第 1 页')
            else:
                answer = '最终精读报告'
            on_chunk(answer)
            return answer
        self.window.analysis_mode.setCurrentIndex(2)
        with patch('paperreader.ui.window.complete', side_effect=model):
            self.window.analyze()
            self.wait()
        saved = self.library.get(self.paper['id'])['analyses']['deep']
        self.assertTrue(saved['complete'])
        self.assertEqual(saved['evidence_index']['segment_count'], 1)
        self.window.select_deep_view('segments')
        self.assertIn('分段内容与证据', self.window.summary.toPlainText())
        self.assertNotIn('证据索引', self.window.summary.toPlainText())

    def test_quick_annotation_highlights_selected_text_across_pages(self):
        payload = [(0, '第一页选区', [[10, 20, 80, 35]]),
                   (1, '第二页选区', [[10, 30, 90, 45]])]
        with patch.object(self.window.view, 'cross_selection_payload', return_value=payload):
            self.window.pdf_action(0, '快速批注', '第一页选区', payload[0][2])
        marks = self.window.paper['marks'][-2:]
        self.assertEqual([mark['text'] for mark in marks], ['第一页选区', '第二页选区'])
        self.assertEqual([mark['rects'] for mark in marks], [part[2] for part in payload])
        self.assertTrue(all(mark['highlight'] for mark in marks))
        saved = self.library.get(self.window.paper['id'])['marks'][-2:]
        self.assertTrue(all(mark['highlight'] for mark in saved))

    def test_annotation_list_reversed_and_details_can_close(self):
        self.window.paper['marks'] = [
            dict(id='older', page=0, text='较早原文', comment='较早批注', rects=[], highlight=True),
            dict(id='newer', page=0, text='最新原文', comment='最新批注', rects=[], highlight=True),
        ]
        self.window.refresh()
        self.assertTrue(self.window.mark_details.isHidden())
        self.assertIn('最新原文', self.window.marks.item(0).text())
        self.window.marks.setCurrentRow(0)
        self.assertFalse(self.window.mark_details.isHidden())
        self.assertIn('最新批注', self.window.mark_preview.toPlainText())
        self.window.notes.setPlainText('已有笔记')
        self.window.add_mark_to_notes()
        saved_notes = self.library.get(self.window.paper['id'])['notes']
        self.assertIn('已有笔记', saved_notes)
        self.assertIn('最新原文', saved_notes)
        self.assertIn('最新批注', saved_notes)
        self.assertIn('第 1 页', saved_notes)
        self.window.close_mark_details()
        self.assertTrue(self.window.mark_details.isHidden())
        self.window.marks.itemClicked.emit(self.window.marks.item(0))
        self.assertFalse(self.window.mark_details.isHidden())
        self.window.delete_mark()
        self.assertEqual([mark['id'] for mark in self.window.paper['marks']], ['older'])
        self.assertTrue(self.window.mark_details.isHidden())

    def test_annotation_delete_shortcut_enabled_without_comment(self):
        self.window.paper['marks'] = [dict(
            id='highlight-only', page=0, text='高亮原文', comment='', rects=[], highlight=True)]
        self.window.refresh()
        self.window.marks.setCurrentRow(0)
        self.assertTrue(self.window.delete_mark_button.isEnabled())

    def test_remove_highlight_and_comment_independently(self):
        p = self.window.paper
        rect = [[72, 60, 120, 80]]
        p['marks'] = [dict(id='first', page=0, text='text', rects=rect, comment='note', highlight=True),
                      dict(id='other', page=0, text='other', rects=[[200, 60, 240, 80]], comment='', highlight=True)]
        self.window.selection_action('取消高亮', '', rect, page=0)
        self.assertFalse(p['marks'][0]['highlight'])
        self.assertEqual(p['marks'][0]['comment'], 'note')
        self.window.selection_action('删除批注', '', rect, page=0)
        self.assertEqual([m['id'] for m in p['marks']], ['other'])
        self.assertEqual(len(self.library.all()[0]['marks']), 1)


    def test_analysis_report_keeps_vertical_scroll_without_horizontal_bar(self):
        from PySide6.QtCore import Qt
        browser = self.window.analysis_browsers['deep']
        self.window.paper.setdefault('analyses', {})['deep'] = {
            'report': '# 精读报告\n\n' + ('这一段用于检查窄栏中的连续文字换行与滚动。\n\n' * 80),
            'complete': True,
        }
        self.window.analysis_mode.setCurrentIndex(2)
        self.window.show()
        self.window.refresh_analysis()
        self.app.processEvents()
        self.assertGreater(browser.verticalScrollBar().maximum(), 0)
        self.assertEqual(browser.horizontalScrollBarPolicy(), Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.assertFalse(browser.horizontalScrollBar().isVisible())
        self.assertLessEqual(browser.document().size().width(), browser.viewport().width())

    def test_read_button_matches_mode_selector_height_in_every_theme(self):
        self.assertEqual(self.window.read_button.objectName(), self.window.send_button.objectName())
        self.window.show()
        for theme in ('dark', 'cat', 'naruto'):
            self.assertTrue(self.window.change_theme(theme))
            self.app.processEvents()
            self.assertEqual(self.window.analysis_mode.height(), 36)
            self.assertEqual(self.window.read_button.height(), 36)
            self.assertEqual(self.window.analysis_mode.y(), self.window.read_button.y())

    def test_add_qa_to_notes_keeps_markdown_and_unsaved_notes(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtWidgets import QTabWidget
        from paperreader.services.sessions import ensure_sessions
        session = ensure_sessions(self.window.paper)
        prompt = '引用选区：原文\n\n**为什么？**'
        answer = '## 解释\n\n- 要点\n\n```python\nprint(1)\n```\n\n\\(x_i^2\\)'
        session['messages'] += [{'role':'user','content':prompt}, {'role':'assistant','content':answer}]
        notes = self.window.notes
        notes.setPlainText('还未自动保存的笔记\n\n' + '已有内容\n\n' * 100)
        self.window.show()
        self.window.reading_splitter.widget(1).findChild(QTabWidget, 'AnalysisTabs').setCurrentWidget(notes)
        notes.tabs.setCurrentWidget(notes.preview)
        self.app.processEvents()
        from PySide6.QtTest import QTest
        QTest.qWait(50)
        bar = notes.preview.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(0)
        self.window.render_chat()
        url = QUrl(f"paperreader-note://add?paper={self.window.paper['id']}&session={session['id']}&message=1")
        button = self.window.chat.document().find('添加到笔记')
        self.assertEqual(QUrl(button.charFormat().anchorHref()), url)
        self.window.chat.anchorClicked.emit(url)
        self.assertIs(notes.tabs.currentWidget(), notes.preview)
        self.assertIn('解释', notes.preview.toPlainText())
        QTest.qWait(50)
        self.assertEqual(bar.value(), bar.maximum())
        saved = self.library.all()[0]['notes']
        self.assertTrue(saved.startswith('还未自动保存的笔记'))
        self.assertIn(prompt, saved); self.assertIn(answer, saved)
        self.assertEqual(self.window.notes.toPlainText(), saved)
        bar.setValue(0)
        self.window.chat.anchorClicked.emit(url)
        self.assertEqual(notes.preview.toPlainText().count('解释'), 2)
        QTest.qWait(50)
        self.assertEqual(bar.value(), bar.maximum())
        self.assertTrue(self.window.notes.toPlainText().startswith(saved))
        self.assertEqual(self.window.notes.toPlainText().count(answer), 2)
        self.assertNotIn("noted_answers", session)

    def test_top_note_action_uses_selected_question_and_separator(self):
        from paperreader.services.sessions import ensure_sessions
        session = ensure_sessions(self.window.paper)
        session['messages'] += [
            {'role': 'user', 'content': 'question one'}, {'role': 'assistant', 'content': '**answer one**'},
            {'role': 'user', 'content': 'question two'}, {'role': 'assistant', 'content': 'answer two'}]
        self.window.notes.setPlainText('existing notes')
        self.window.render_chat()
        self.window.question_navigation.choose(0)
        from PySide6.QtWidgets import QMenu
        from PySide6.QtCore import QPoint
        from unittest.mock import MagicMock
        from PySide6.QtGui import QAction
        menu = MagicMock(); action = QAction('添加到笔记', self.window)
        menu.addAction.return_value = action
        menu.exec.side_effect = lambda position: action.trigger()
        with patch('paperreader.ui.window_parts.sessions_notes.QMenu', return_value=menu):
            self.window.question_context_menu(0, QPoint(10,10))
        notes = self.window.notes.toPlainText()
        self.assertIn('existing notes\n\n<!-- paperreader-note ', notes)
        self.assertIn('question one', notes); self.assertIn('**answer one**', notes)
        self.assertNotIn('question two', notes)
        self.assertNotIn("noted_answers", session)
        self.assertNotIn('加入笔记', self.window.chat.toPlainText())
        self.window.question_navigation.choose(1)
        self.assertNotIn("noted_answers", session)

    def test_report_tabs_double_click_returns_to_top(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        text = '\n\n'.join(f'第 {i} 段报告内容' for i in range(100))
        self.window.paper['analyses'] = {'deep': {
            'text': text, 'report': text, 'segments_text': text, 'complete': True}}
        self.window.show()
        self.window.analysis_mode.setCurrentIndex(2)
        for view in ('segments', 'report'):
            self.window.deep_view_buttons[view].click()
            self.app.processEvents()
            bar = self.window.summary.verticalScrollBar()
            self.assertGreater(bar.maximum(), 0)
            bar.setValue(bar.maximum())
            QTest.mouseDClick(self.window.deep_view_buttons[view], Qt.MouseButton.LeftButton)
            self.app.processEvents()
            self.assertEqual(self.window.deep_view, view)
            self.assertEqual(bar.value(), 0)

    def test_streamed_report_status_stays_after_body(self):
        from paperreader.ui.markdown import MarkdownBrowser
        browser = MarkdownBrowser()
        browser.set_markdown('## 已完成分段\n\n稳定正文')
        browser.set_status_html('<p>执行状态一</p>')
        browser.set_streamed_markdown('## 已完成分段\n\n稳定正文', '\n当前片段')
        browser.set_status_html('<p>执行状态二</p>')
        browser.set_streamed_markdown('## 已完成分段\n\n稳定正文', '\n当前片段继续')
        text = browser.toPlainText()
        self.assertLess(text.index('稳定正文'), text.index('当前片段继续'))
        self.assertLess(text.index('当前片段继续'), text.index('执行状态二'))
        self.assertNotIn('执行状态一', text)
        self.assertEqual(text.count('稳定正文'), 1)
        browser.set_status_html('')
        self.assertIn('当前片段继续', browser.toPlainText())
        self.assertNotIn('执行状态二', browser.toPlainText())
        browser.deleteLater()

    def test_quick_and_deep_reports_are_separate_and_streamed(self):
        with patch('paperreader.ui.window.complete', side_effect=self.model):
            self.window.analyze(); self.wait()
            self.assertTrue(self.window.paper['analyses']['quick']['complete'])
            quick = self.window.paper['analyses']['quick']['text']
            quick_display = self.window.summary.toPlainText()
            self.assertLess(quick_display.index('Markdown result'), quick_display.index('已完成'))
            self.window.analysis_mode.setCurrentIndex(2)
            self.window.analyze(); self.wait()
        self.assertEqual(self.window.deep_view, 'segments')
        self.assertTrue(self.window.deep_view_buttons['segments'].isChecked())
        analyses = self.library.all()[0]['analyses']
        self.assertEqual(analyses['quick']['text'], quick)
        self.assertTrue(analyses['deep']['complete'])
        self.assertIn('分段精读记录', analyses['deep']['text'])
        self.assertIn('分段报告', self.window.summary.toPlainText())
        self.assertIn('report', analyses['deep'])
        self.assertIn('segments_text', analyses['deep'])
        segment_display = self.window.summary.toPlainText()
        self.assertLess(segment_display.index('Markdown result'), segment_display.index('已完成'))
        self.window.deep_view_buttons['report'].click()
        self.assertIn('精读报告', self.window.summary.toPlainText())
        report_display = self.window.summary.toPlainText()
        self.assertLess(report_display.index('Markdown result'), report_display.index('已完成'))

    def test_analysis_tabs_and_deep_view_controls(self):
        from PySide6.QtWidgets import QTabWidget
        self.window.show(); self.app.processEvents()
        tabs = self.window.findChild(QTabWidget, 'AnalysisTabs')
        self.assertEqual([tabs.tabText(i) for i in range(3)], ['AI 分析', '笔记', '批注'])
        self.assertEqual([self.window.analysis_mode.itemText(i) for i in range(3)],
                         ['快速阅读', '全文精读', '分段精读'])
        self.assertEqual(self.window.analysis_mode.currentData(), 'quick')
        self.assertFalse(self.window.deep_view_bar.isVisible())
        height = self.window.pdf_calibrate_button.height()
        self.assertEqual(tabs.tabBar().height(), height)
        self.assertEqual(self.window.outline_button.height(), height)
        for index in range(3):
            self.assertEqual(tabs.tabBar().tabRect(index).height(), height)
        self.window.analysis_mode.setCurrentIndex(2)
        self.app.processEvents()
        self.assertTrue(self.window.deep_view_bar.isVisible())
        buttons = self.window.deep_view_buttons
        self.assertEqual(buttons['segments'].height(), height)
        self.assertEqual(buttons['report'].height(), height)
        self.assertLessEqual(abs(buttons['segments'].width()-buttons['report'].width()), 1)
        margins = self.window.deep_view_bar.layout().contentsMargins()
        self.assertEqual((margins.left(), margins.top(), margins.right(), margins.bottom()),
                         (0, 0, 0, 0))
        self.assertEqual(self.window.deep_view_bar.layout().spacing(), 0)
        self.assertEqual(buttons['segments'].geometry().right()+1,
                         buttons['report'].geometry().left())
        self.assertEqual(self.window.analysis_frame.layout().contentsMargins().left(), 1)
        from PySide6.QtWidgets import QFrame
        self.assertEqual(self.window.summary.frameShape(), QFrame.Shape.NoFrame)
        for index in range(2):
            self.assertEqual(tabs.tabBar().tabRect(index).right()+1,
                             tabs.tabBar().tabRect(index+1).left())
        for theme in ('dark', 'cat', 'naruto'):
            self.assertTrue(self.window.change_theme(theme))
            self.app.processEvents()
            self.assertEqual(buttons['segments'].height(), tabs.tabBar().height())
            self.assertEqual(buttons['report'].height(), tabs.tabBar().height())
            self.assertLessEqual(abs(buttons['segments'].width()-buttons['report'].width()), 1)
        self.window.analysis_mode.setCurrentIndex(0)
        self.app.processEvents()
        self.assertFalse(self.window.deep_view_bar.isVisible())

    def test_existing_deep_result_splits_into_two_views(self):
        old = '旧精读报告\n\n---\n\n# 分段精读记录\n\n旧分段内容'
        self.window.paper.setdefault('analyses', {})['deep'] = {'text': old}
        self.window.analysis_mode.setCurrentIndex(2)
        self.assertIn('旧精读报告', self.window.summary.toPlainText())
        self.assertNotIn('旧分段内容', self.window.summary.toPlainText())
        self.window.select_deep_view('segments')
        self.assertIn('旧分段内容', self.window.summary.toPlainText())
        self.assertNotIn('旧精读报告', self.window.summary.toPlainText())
