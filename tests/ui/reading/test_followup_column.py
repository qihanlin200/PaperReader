from tests.ui.base import WindowTestCase
import time
from unittest.mock import patch
import fitz
from PySide6.QtWidgets import QPushButton


class FollowupColumnTests(WindowTestCase):
    def test_chat_translation_notes_markdown(self):
        with patch('paperreader.ui.window.complete', side_effect=self.model):
            self.window.question.setPlainText('**Question**\n\n- detail')
            self.window.ask(); self.wait()
            self.assertIn('<h2', self.window.chat.document().toHtml())
            self.assertEqual(len(self.library.all()[0]['messages']), 2)
            self.window.show_translation('Original'); self.wait()
            from paperreader.ui.markdown import MarkdownBrowser
            browsers = self.window.translation_dialog.findChildren(MarkdownBrowser)
            self.assertIn('Markdown result', browsers[-1].toPlainText())
            self.window.translation_dialog.close()
        self.window.notes.setPlainText('# Note\n\n**Saved**'); self.window.save_notes()
        self.assertIn('<h1', self.window.notes.preview.browsers[0].document().toHtml())
        self.assertEqual(self.library.all()[0]['notes'], '# Note\n\n**Saved**')
        self.assertFalse(self.errors)

    def test_new_answer_is_visible_without_resizing_chat(self):
        from PySide6.QtCore import QEvent, QObject

        class PaintEvents(QObject):
            count = 0

            def eventFilter(self, watched, event):
                if event.type() == QEvent.Type.Paint:
                    self.count += 1
                return False

        self.assertTrue(self.window.change_theme("naruto"))
        chat = self.window.chat
        self.window.paper["messages"] += [
            {"role": "user", "content": "旧问题"},
            {"role": "assistant", "content": "旧回答内容\n\n" * 100},
        ]
        self.window.show()
        self.window.render_chat()
        self.app.processEvents()
        size = chat.size()
        bar = chat.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(0)
        paints = PaintEvents(chat)
        chat.viewport().installEventFilter(paints)

        self.window.question.setPlainText("新问题")
        with patch('paperreader.ui.window.complete', return_value="新回答已显示"):
            self.window.ask()
            self.wait()

        answer = chat.document().find("新回答已显示")
        self.assertFalse(answer.isNull())
        self.assertEqual(chat.size(), size)
        self.assertEqual(bar.value(), bar.maximum())
        self.assertTrue(chat.viewport().rect().intersects(chat.cursorRect(answer)))
        self.assertGreater(paints.count, 0)
        self.assertFalse(self.window.chat_reflow_timer.isActive())

    def test_streaming_text_waits_for_scrollbar_drag_in_both_panes(self):
        from threading import Event
        from PySide6.QtTest import QTest

        self.window.show()
        first = "第一批流式内容，用于测试长文滚动。\n\n" * 100
        tail = "下一批内容"

        def wait_for_text(browser, text):
            deadline = time.monotonic() + 2
            while text not in browser.toPlainText() and time.monotonic() < deadline:
                QTest.qWait(10)
            self.assertIn(text, browser.toPlainText())

        for name, browser, start in (
            ("analysis", self.window.summary, self.window.analyze),
            ("chat", self.window.chat, self.window.ask),
        ):
            with self.subTest(pane=name):
                send_tail, finish = Event(), Event()

                def model(config, key, messages, on_chunk=None, *, cancel=None):
                    on_chunk(first)
                    send_tail.wait(3)
                    for chunk in tail:
                        on_chunk(chunk)
                    finish.wait(3)
                    return first + tail

                with patch('paperreader.ui.window.complete', side_effect=model):
                    self.window.question.setPlainText("测试滚动")
                    start()
                    bar = browser.verticalScrollBar()
                    try:
                        wait_for_text(browser, "第一批流式内容")
                        self.assertGreater(bar.maximum(), 20)
                        bar.setSliderDown(True)
                        bar.setValue(bar.maximum() // 2)
                        position = bar.value()
                        send_tail.set()
                        QTest.qWait(350)
                        self.assertTrue(self.window.busy)
                        self.assertNotIn(tail, browser.toPlainText())
                        self.assertEqual(bar.value(), position)
                        bar.setSliderDown(False)
                        wait_for_text(browser, tail)
                        self.assertEqual(bar.value(), position)
                    finally:
                        bar.setSliderDown(False)
                        send_tail.set()
                        finish.set()
                        self.wait()

    def test_interrupted_chat_preserves_partial(self):
        def broken(config, key, messages, on_chunk=None):
            on_chunk('partial answer')
            raise ValueError('disconnected')
        with patch('paperreader.ui.window.complete', side_effect=broken):
            self.window.question.setPlainText('question')
            self.window.ask(); self.wait()
        answer = self.library.all()[0]['messages'][-1]['content']
        self.assertIn('partial answer', answer)
        self.assertIn('生成中断', answer)
        self.assertTrue(self.errors)
        self.assertEqual(self.window.question.toPlainText(), '')
        self.assertEqual(self.library.all()[0]['messages'][-1]['resume']['partial'], 'partial answer')
        self.assertTrue(self.window.chat_status.toggle.isChecked())
        self.assertFalse(self.window.chat_status.timer.isActive())

    def test_submitted_question_clears_immediately_and_status_collapses(self):
        import threading
        release = threading.Event()
        def delayed(config, key, messages, on_chunk=None):
            release.wait(3)
            on_chunk('Answer')
            return 'Answer'
        try:
            with patch('paperreader.ui.window.complete', side_effect=delayed):
                self.window.question.setPlainText('First question')
                self.window.ask()
                self.assertEqual(self.window.question.toPlainText(), '')
                status = self.window.chat_status
                self.assertTrue(status.toggle.isChecked())
                self.assertTrue(status.timer.isActive())
                self.assertIn('等待模型响应', status.toggle.text())
                self.assertIn('正在调用模型，等待首段内容', self.window.chat.toPlainText())
                self.assertNotIn('添加到笔记', self.window.chat.toPlainText())
                self.assertTrue(status.isHidden())
                self.window.question.setPlainText('Next question draft')
                release.set(); self.wait()
                self.assertEqual(self.window.question.toPlainText(), 'Next question draft')
                self.assertFalse(status.toggle.isChecked())
                self.assertFalse(status.timer.isActive())
                self.assertIn('已完成', status.toggle.text())
                rendered = self.window.chat.toPlainText()
                self.assertLess(rendered.index('First question'), rendered.index('Answer'))
                self.assertLess(rendered.index('Answer'), rendered.index('已完成'))
                self.assertNotIn('正在调用模型，等待首段内容', rendered)
                self.assertIn('已收到模型内容', status.log.toPlainText())
                from PySide6.QtCore import QUrl
                self.window.chat.anchorClicked.emit(QUrl('paperreader-status:toggle?message=0'))
                self.assertTrue(status.toggle.isChecked())
                self.assertIn('正在调用模型，等待首段内容', self.window.chat.toPlainText())
                self.window.ask(); self.wait()
                rendered = self.window.chat.toPlainText()
                self.assertEqual(rendered.count('已完成'), 2)
                self.assertLess(rendered.index('Next question draft'), rendered.rindex('已完成'))
                self.window.chat.anchorClicked.emit(QUrl('paperreader-status:toggle?message=0'))
                self.assertNotIn('正在调用模型，等待首段内容', self.window.chat.toPlainText())
        finally: release.set()

    def test_request_status_isolated_while_switching_papers_and_sessions(self):
        import threading
        release = threading.Event()
        def delayed(config, key, messages, on_chunk=None):
            release.wait(3)
            on_chunk('Only first paper answer')
            return 'Only first paper answer'
        doc = fitz.open(); doc.new_page().insert_text((72, 72), 'Different paper')
        other = self.library.import_pdf(doc.tobytes(), 'Other'); doc.close()
        first_id = self.window.paper['id']
        first_session = self.window.paper['active_session']
        try:
            with patch('paperreader.ui.window.complete', side_effect=delayed):
                self.window.question.setPlainText('First paper question')
                self.window.ask()
                self.assertIn('等待模型响应', self.window.chat.toPlainText())
                self.window.reload(other['id'])
                self.assertEqual(self.window.chat._status_html, '')
                self.window.chat_status.tick()
                self.assertEqual(self.window.chat._status_html, '')
                release.set(); self.wait()
                self.assertEqual(self.window.chat._status_html, '')
                self.assertNotIn('Only first paper answer', self.window.chat.toPlainText())
                self.window.reload(first_id)
                self.assertIn('已完成', self.window.chat.toPlainText())
                self.assertIn('Only first paper answer', self.window.chat.toPlainText())
                self.window.new_session()
                self.assertEqual(self.window.chat._status_html, '')
                self.window.switch_session(first_session)
                self.assertIn('已完成', self.window.chat.toPlainText())
        finally: release.set()

    def test_inline_quote_close_preserves_question_and_history(self):
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QPushButton
        self.window.show()
        self.window.ask_about_analysis('引用分析段落')
        self.window.question.setPlainText('保留我的问题')
        history = list(self.window.paper['messages'])
        self.assertFalse(self.window.quote_box.isHidden())
        self.assertEqual(self.window.clear_quote_button.width(), 24)
        QTest.mouseClick(self.window.clear_quote_button, Qt.MouseButton.LeftButton)
        self.assertEqual(self.window.quote, '')
        self.assertTrue(self.window.quote_box.isHidden())
        self.assertEqual(self.window.question.toPlainText(), '保留我的问题')
        self.assertEqual(self.window.paper['messages'], history)
        self.assertFalse(any(b.text() == '清除选区引用' for b in self.window.findChildren(QPushButton)))

    def test_question_is_plain_multiline_input(self):
        from PySide6.QtWidgets import QTextEdit, QTabWidget
        self.assertIsInstance(self.window.question, QTextEdit)
        self.assertFalse(self.window.question.acceptRichText())
        self.assertFalse(self.window.question.findChildren(QTabWidget))
        self.window.question.setPlainText('第一行\n第二行')
        self.assertEqual(self.window.question.toPlainText(), '第一行\n第二行')

    def test_question_enter_sends_and_platform_shortcuts_insert_newline(self):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QTextCursor
        from PySide6.QtTest import QTest
        from paperreader.ui.composer import QuestionEdit

        for macos, modifier in ((False, Qt.KeyboardModifier.ControlModifier),
                                (True, Qt.KeyboardModifier.AltModifier)):
            with self.subTest(macos=macos), patch('paperreader.ui.composer.MACOS', macos):
                editor = QuestionEdit()
                submitted = []
                editor.submitRequested.connect(lambda: submitted.append(True))
                editor.show()
                editor.setPlainText('第一行')
                cursor = editor.textCursor()
                cursor.movePosition(QTextCursor.MoveOperation.End)
                editor.setTextCursor(cursor)
                QTest.keyClick(editor, Qt.Key.Key_Return, modifier)
                self.assertEqual(editor.toPlainText(), '第一行\n')
                self.assertEqual(submitted, [])
                QTest.keyClick(editor, Qt.Key.Key_Enter)
                self.assertEqual(submitted, [True])
                self.assertEqual(editor.toPlainText(), '第一行\n')
                editor.close()

        self.window.show(); self.app.processEvents()
        self.window.question.setPlainText('键盘提交的问题')
        def routed_model(config, key, messages, on_chunk=None, *, cancel=None):
            if '你只负责判断' in messages[0]['content']:
                return '{"intent":"followup","target":"auto"}'
            return self.model(config, key, messages, on_chunk, cancel=cancel)
        with patch('paperreader.ui.window_parts.followup.complete', side_effect=routed_model), \
             patch('paperreader.ui.window.complete', side_effect=routed_model):
            QTest.keyClick(self.window.question, Qt.Key.Key_Return)
            self.wait()
        self.assertEqual(self.window.question.toPlainText(), '')
        self.assertEqual(self.library.all()[0]['messages'][0]['question'], '键盘提交的问题')

    def test_send_clears_before_intent_response_and_preserves_next_draft(self):
        from threading import Event
        release = Event()

        def delayed_intent(config, key, messages, on_chunk=None, *, cancel=None):
            release.wait(3)
            return '{"intent":"followup","target":"auto"}'

        try:
            with patch('paperreader.ui.window_parts.followup.complete', side_effect=delayed_intent), \
                 patch('paperreader.ui.window.complete', side_effect=self.model):
                self.window.question.setPlainText('First submitted question')
                self.window.submit_request()
                self.assertEqual(self.window.question.toPlainText(), '')
                self.assertTrue(self.window.busy)
                self.assertIn('First submitted question', self.window.chat.toPlainText())
                self.assertIn('正在识别意图', self.window.chat.toPlainText())
                self.window.question.setPlainText('Next question draft')
                release.set()
                self.wait()
                self.assertEqual(self.window.question.toPlainText(), 'Next question draft')
                self.assertEqual(self.window.paper['messages'][-2]['question'],
                                 'First submitted question')
        finally:
            release.set()

    def test_analysis_submission_displays_intent_and_waiting_status(self):
        from threading import Event
        from PySide6.QtTest import QTest
        release = Event()
        launched = Event()

        def analyze(**kwargs):
            launched.set()
            self.window.task(lambda: release.wait(3), lambda _: None,
                             request_label='快速概要', paper=kwargs['paper'])

        try:
            with patch('paperreader.ui.window_parts.followup.complete',
                       return_value='{"intent":"quick","target":"analysis"}'), \
                 patch.object(self.window, 'analyze', side_effect=analyze):
                self.window.question.setPlainText('简要分析这篇论文')
                self.window.submit_request()
                for _ in range(50):
                    QTest.qWait(10)
                    if launched.is_set():
                        break
                self.assertTrue(launched.is_set())
                rendered = self.window.chat.toPlainText()
                self.assertIn('AI 快读分析', rendered)
                self.assertIn('正在等待模型响应', rendered)
                release.set()
                self.wait()
                self.assertIn('AI 快读分析已完成', self.window.chat.toPlainText())
        finally:
            release.set()

    def test_read_button_analysis_does_not_create_submission_message(self):
        before = list(self.window.paper['messages'])
        with patch('paperreader.ui.window.complete', side_effect=self.model):
            self.window.analyze(mode='quick')
            self.wait()
        self.assertNotIn('submission_feedback', self.window.paper_runtime())
        self.assertEqual(self.window.paper['messages'], before)

    def test_rejected_send_preserves_input(self):
        self.window.question.setPlainText('Keep unsent input')
        with patch.object(self.window, 'task', return_value=False):
            self.window.submit_request()
        self.assertEqual(self.window.question.toPlainText(), 'Keep unsent input')

    def test_intent_recognition_can_be_stopped(self):
        from paperreader.services.analysis import AnalysisStopped
        def waiting_model(config, key, messages, on_chunk=None, *, cancel=None):
            if cancel.wait(2):
                raise AnalysisStopped()
            return '{"intent":"quick","target":"analysis"}'
        self.window.question.setPlainText('分析这篇文章')
        with patch('paperreader.ui.window_parts.followup.complete', side_effect=waiting_model):
            self.window.submit_request()
            self.assertEqual(self.window.send_button.text(), '停止')
            self.assertFalse(self.window.read_button.isEnabled())
            self.window.send_button.click()
            self.wait()
        self.assertEqual(self.window.send_button.text(), '发送 ↑')
        self.assertEqual(self.window.read_button.text(), '阅读')
        self.assertTrue(self.window.read_button.isEnabled())
        self.assertEqual(self.window.question.toPlainText(), '')
        self.assertEqual(self.errors, [])

    def test_followup_stop_and_natural_language_continue(self):
        from PySide6.QtTest import QTest
        from paperreader.services.analysis import AnalysisStopped
        calls = []
        def model(config, key, messages, on_chunk=None, *, cancel=None):
            if '你只负责判断' in messages[0]['content']:
                return ('{"intent":"continue","target":"followup"}'
                        if '继续' in messages[-1]['content']
                        else '{"intent":"followup","target":"auto"}')
            calls.append(messages)
            if len(calls) == 1:
                on_chunk('前半段。')
                if cancel.wait(2):
                    raise AnalysisStopped()
            on_chunk('后半段。')
            return '后半段。'

        self.window.question.setPlainText('解释这个概念')
        with patch('paperreader.ui.window_parts.followup.complete', side_effect=model), \
             patch('paperreader.ui.window.complete', side_effect=model):
            self.window.submit_request()
            deadline = time.monotonic() + 2
            while '前半段。' not in self.window.chat.toPlainText() and time.monotonic() < deadline:
                QTest.qWait(10)
            self.assertEqual(self.window.send_button.text(), '停止')
            self.assertEqual(self.window.read_button.text(), '阅读')
            self.assertFalse(self.window.read_button.isEnabled())
            self.window.toggle_ask(); self.wait()
            self.assertEqual(self.window.send_button.text(), '发送 ↑')
            self.assertTrue(self.window.read_button.isEnabled())
            self.assertIn('前半段。', self.window.paper['messages'][-1]['resume']['partial'])
            self.window.question.setPlainText('继续刚才的追问')
            self.window.submit_request(); self.wait()
        self.assertIn('前半段。', calls[1][-2]['content'])
        self.assertIn('继续追问已完成', self.window.chat.toPlainText())
        self.assertEqual(self.window.paper['messages'][-1]['content'], '前半段。后半段。')
        self.assertNotIn('resume', self.window.paper['messages'][-1])
        self.assertEqual(len(self.window.paper['messages']), 2)
        self.assertEqual(self.window.send_button.text(), '发送 ↑')
        self.assertEqual(self.errors, [])

    def test_followup_without_open_paper_replies_in_chat(self):
        self.window.paper = None
        self.window.question.setPlainText('这篇论文讲什么？')
        with patch('paperreader.ui.window.complete') as complete:
            self.window.ask()
        complete.assert_not_called()
        self.assertIn('请先导入或打开一篇论文', self.window.chat.toPlainText())
        self.assertEqual(self.window.question.toPlainText(), '这篇论文讲什么？')

    def test_followup_uses_current_theme_in_same_conversation(self):
        from threading import Event

        release = Event()

        def model(config, key, messages, on_chunk=None):
            if messages[-1]["content"].endswith("先看什么？"):
                release.wait(3)
                return "嗯……让老夫看看这组对照。"
            return "第二个回答。"

        with patch('paperreader.ui.window.complete', side_effect=model) as complete:
            self.assertTrue(self.window.change_theme('naruto'))
            self.window.question.setPlainText("先看什么？")
            self.window.ask()
            try:
                self.assertTrue(self.window.change_theme('dark'))
            finally:
                release.set()
                self.wait()
            self.window.question.setPlainText("具体怎么比较？")
            self.window.ask()
            self.wait()

        first, second = [call.args[2] for call in complete.call_args_list]
        self.assertIn('蛤蟆丸', first[0]['content'])
        self.assertIn('直接、中性', second[0]['content'])
        self.assertNotIn('蛤蟆丸', second[0]['content'])
        self.assertTrue(any(m['role'] == 'assistant' and '老夫' in m['content'] for m in second))
        answers = self.library.get(self.paper['id'])['messages'][1::2]
        self.assertEqual([m['assistant_name'] for m in answers], ['蛤蟆丸', '无情的阅读机器'])

    def test_sessions_preserve_history_and_isolate_context(self):
        from paperreader.services.sessions import ensure_sessions
        paper = self.window.paper
        original = ensure_sessions(paper)['id']
        self.window.question.setPlainText('First question')
        with patch('paperreader.ui.window.complete', side_effect=self.model):
            self.window.ask(); self.wait()
        self.window.new_session()
        self.assertEqual(paper['messages'], [])
        second = paper['active_session']
        self.assertNotEqual(original, second)
        self.window.question.setPlainText('Second question')
        def model(config, key, messages, on_chunk=None):
            self.assertFalse(any('First question' in m['content'] for m in messages))
            return self.model(config, key, messages, on_chunk)
        with patch('paperreader.ui.window.complete', side_effect=model):
            self.window.ask(); self.wait()
        self.window.switch_session(original)
        self.assertEqual(paper['messages'][0]['question'], 'First question')
        self.assertEqual(len(self.library.all()[0]['sessions']), 2)
        self.assertEqual(self.window.question_navigation.items, ['First question'])

    def test_deleting_session_removes_saved_messages_and_request_context(self):
        from paperreader.services.sessions import ensure_sessions
        paper = self.window.paper
        first = ensure_sessions(paper)
        first['messages'].extend([
            {'role': 'user', 'content': '旧问题', 'question': '旧问题'},
            {'role': 'assistant', 'content': '旧回答',
             'request_status': {'title': '已完成', 'log': '旧上下文'}},
        ])
        old_id = first['id']
        self.window.chat_status.records[(paper['id'], old_id, 0)] = {
            'title': '已完成', 'log': '旧上下文', 'expanded': False}
        self.window.new_session()
        second_id = paper['active_session']
        self.window.delete_session(old_id)
        saved = self.library.get(paper['id'])
        self.assertEqual([session['id'] for session in saved['sessions']], [second_id])
        self.assertEqual(saved['messages'], [])
        self.assertNotIn('旧问题', self.window.chat.toPlainText())
        self.assertFalse(any(key[:2] == (paper['id'], old_id)
                             for key in self.window.chat_status.records))

        paper['sessions'][0]['messages'].extend([
            {'role': 'user', 'content': '新问题', 'question': '新问题'},
            {'role': 'assistant', 'content': '新回答'},
        ])
        self.window.delete_session(second_id)
        saved = self.library.get(paper['id'])
        self.assertEqual(len(saved['sessions']), 1)
        self.assertNotEqual(saved['active_session'], second_id)
        self.assertEqual(saved['sessions'][0]['messages'], [])
        self.assertEqual(saved['messages'], [])
        self.assertEqual(self.window.question_navigation.items, [])

    def test_history_right_click_deletes_selected_session(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from paperreader.ui.window_parts.sessions_notes import SessionHistoryMenu
        paper = self.window.paper
        old_id = paper['active_session']
        self.window.new_session()
        active_id = paper['active_session']

        def delete_from_history(menu, *args):
            menu.show()
            self.app.processEvents()
            selected = next(action for action in menu.actions() if action.data() == old_id)
            QTest.mousePress(menu, Qt.MouseButton.RightButton,
                             pos=menu.actionGeometry(selected).center())
            self.assertEqual([action.text() for action in menu._context_menu.actions()], ['删除会话'])
            menu._context_menu.actions()[0].trigger()

        with patch.object(SessionHistoryMenu, 'exec', delete_from_history):
            self.window.session_history()
        self.assertEqual([session['id'] for session in paper['sessions']], [active_id])
        self.assertEqual(self.library.get(paper['id'])['active_session'], active_id)

    def test_deleting_active_session_switches_to_existing_history(self):
        from paperreader.services.sessions import ensure_sessions
        paper = self.window.paper
        first = ensure_sessions(paper)
        first['messages'].extend([
            {'role': 'user', 'content': '保留的问题', 'question': '保留的问题'},
            {'role': 'assistant', 'content': '保留的回答'},
        ])
        first_id = first['id']
        self.window.new_session()
        deleted_id = paper['active_session']
        self.window.question.setPlainText('未发送草稿')
        self.window.delete_session(deleted_id)
        self.assertEqual(paper['active_session'], first_id)
        self.assertEqual(paper['messages'][0]['question'], '保留的问题')
        self.assertEqual(self.window.question.toPlainText(), '')
        self.assertIn('保留的回答', self.window.chat.toPlainText())
        self.assertEqual(self.library.get(paper['id'])['active_session'], first_id)

    def test_followup_identity_question_sends_no_paper_evidence(self):
        self.window.paper["messages"].extend([
            {"role": "user", "content": "上一条关于论文的问题"},
            {"role": "assistant", "content": "首页提到了论文背景"},
        ])
        self.window.question.setPlainText("你是谁？")
        with patch("paperreader.ui.window.complete", return_value="我是无情的阅读机器。") as complete:
            self.window.ask(); self.wait()
        messages = complete.call_args.args[2]
        self.assertEqual([m["role"] for m in messages], ["system", "user"])
        self.assertEqual(messages[-1]["content"], "你是谁？")
        self.assertIsNone(self.window.passage_index)
        self.assertEqual(self.window.paper["messages"][-1]["citations"], {})

    def test_followup_citations_reopen_and_highlight_source(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QTextCursor

        with fitz.open() as doc:
            doc.new_page().insert_text((72, 80), "Introduction to the paper.")
            doc.new_page().insert_text((72, 500), "Ablation studies remove the retrieval module.")
            paper = self.library.import_pdf(doc.tobytes(), "Retrieval example")
        self.window.reload(paper["id"])
        self.window.show()
        self.window.question.setPlainText("消融怎么做？")
        answer = "作者移除了检索模块【E1】。无效引用【E99】。代码 `【E1】`。"
        with patch("paperreader.ui.window.complete", return_value=answer) as complete:
            self.window.ask(); self.wait()
        messages = complete.call_args.args[2]
        self.assertIn("【E1】第 2 页\nAblation", messages[-1]["content"])
        self.assertNotIn("Introduction to the paper.", messages[-1]["content"])
        saved = self.library.get(paper["id"])["messages"][1]
        self.assertEqual(set(saved["citations"]), {"E1"})
        self.assertIn("【第 2 页】", self.window.answer_with_page_numbers(saved))

        self.window.reload(paper["id"])
        doc = self.window.chat.document()
        cursor = doc.find("第 2 页 · E1")
        self.assertFalse(cursor.isNull())
        cursor.setPosition(cursor.selectionStart())
        cursor.movePosition(QTextCursor.MoveOperation.NextCharacter)
        href = cursor.charFormat().anchorHref()
        self.assertTrue(href.startswith("paperreader-cite://"))
        self.window.chat.anchorClicked.emit(QUrl(href))
        self.assertEqual(self.window.view.citation_page, 1)
        self.assertEqual(self.window.view.pages[1].citation_rects, saved["citations"]["E1"]["rects"])
        # The last page may fit only with the scrollbar clamped to its maximum.
        view = self.window.view
        rect = saved['citations']['E1']['rects'][0]
        top = view.offsets[1] + rect[1] * view.scale - view.verticalScrollBar().value()
        bottom = view.offsets[1] + rect[3] * view.scale - view.verticalScrollBar().value()
        self.assertGreater(bottom, 0)
        self.assertLess(top, view.viewport().height())
        self.assertEqual(self.window.paper["marks"], [])

    def test_question_markers_overflow_and_navigation(self):
        from PySide6.QtCore import QPointF, QPoint, Qt
        from PySide6.QtGui import QWheelEvent
        nav = self.window.question_navigation
        self.window.show()
        nav.update_questions([f'Question {i}' for i in range(50)])
        self.app.processEvents()
        self.assertGreater(nav.horizontalScrollBar().maximum(), 0)
        self.assertEqual(nav.horizontalScrollBar().value(), nav.horizontalScrollBar().maximum())
        nav.choose(45)
        self.assertEqual(nav.current, 45)
        self.assertGreater(nav.horizontalScrollBar().value(), 0)
        nav.horizontalScrollBar().setValue(0)
        event = QWheelEvent(QPointF(10,10), QPointF(10,10), QPoint(-80,0), QPoint(),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.ScrollUpdate, False)
        nav.wheelEvent(event)
        self.assertGreater(nav.horizontalScrollBar().value(), 0)

    def test_question_markers_hover_forms_a_soft_size_curve(self):
        from PySide6.QtTest import QTest
        nav = self.window.question_navigation
        self.window.show()
        nav.update_questions([f'Question {i}' for i in range(12)])
        self.app.processEvents()
        markers = [nav.row.itemAt(i).widget() for i in range(12)]
        nav.ensureWidgetVisible(markers[4], 8, 0)
        self.app.processEvents()
        QTest.mouseMove(markers[4], markers[4].rect().center())
        QTest.qWait(220); self.app.processEvents()
        self.assertEqual(nav.hovered, 4)
        self.assertEqual(markers[4].diameter, 17)
        self.assertEqual(markers[3].diameter, 10.5)
        self.assertEqual(markers[5].diameter, 10.5)
        self.assertEqual(markers[2].diameter, 6.5)
        self.assertEqual(markers[11].diameter, 17)
        self.assertEqual(markers[11].tint, 0)
        self.assertEqual(markers[4].tint, 1)
        QTest.mouseMove(markers[5], markers[5].rect().center())
        QTest.qWait(220); self.app.processEvents()
        self.assertEqual(nav.hovered, 5)
        self.assertEqual(markers[5].diameter, 17)
        self.assertEqual(markers[4].diameter, 10.5)
        self.assertEqual(markers[11].diameter, 17)
        nav.choose(5)
        QTest.qWait(220); self.app.processEvents()
        self.assertEqual(markers[5].diameter, 17)
        self.assertEqual(markers[5].tint, 0)
        nav.set_hover(None)
        QTest.qWait(220); self.app.processEvents()
        self.assertEqual(markers[4].diameter, 4.5)
        self.assertEqual(markers[5].diameter, 17)

    def test_chat_bubbles_keep_alignment_after_indented_markdown(self):
        from paperreader.services.sessions import ensure_sessions
        session = ensure_sessions(self.window.paper)
        session['messages'] = self.window.paper['messages'] = [
            {'role': 'user', 'content': '> 引用\n\n- 列表'},
            {'role': 'assistant', 'content': '## 回答\n\n正文'},
            {'role': 'user', 'content': '继续提问'}]
        self.window.render_chat()
        html = self.window.chat._body_html
        self.assertEqual(html.count('<table align="right"'), 2)
        self.assertEqual(html.count('<table align="left"'), 1)
        self.assertIn('alt="无情的阅读机器"', html)
        plain = self.window.chat.toPlainText()
        self.assertLess(plain.index('引用'), plain.index('回答'))
        self.assertLess(plain.index('回答'), plain.index('继续提问'))

    def test_analysis_selected_text_followup_context_and_save(self):
        from PySide6.QtGui import QTextCursor, QContextMenuEvent
        from PySide6.QtCore import QPoint
        self.window.summary.set_markdown('## 核心贡献\n\n注意力建立长距离关联。')
        cursor = self.window.summary.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        self.window.summary.setTextCursor(cursor)
        menu = self.window.summary.createStandardContextMenu()
        def execute(position):
            action = next(a for a in menu.actions() if a.text() == '针对所选内容提问')
            self.assertTrue(action.isEnabled()); action.trigger()
        with patch.object(self.window.summary, 'createStandardContextMenu', return_value=menu), patch.object(menu, 'exec', side_effect=execute):
            self.window.summary.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(1,1)))
        self.assertIn('来源：AI 分析', self.window.quote)
        self.assertIn('注意力建立长距离关联', self.window.quote)
        self.assertNotIn('第 1 页', self.window.quote)
        def model(config, key, messages, on_chunk=None):
            self.assertIn('来源：AI 分析', messages[-1]['content'])
            return self.model(config, key, messages, on_chunk)
        self.window.question.setPlainText('为什么？')
        with patch('paperreader.ui.window.complete', side_effect=model):
            self.window.ask(); self.wait()
        self.assertIn('来源：AI 分析', self.library.all()[0]['messages'][0]['content'])
        self.assertEqual(self.window.quote, '')


    def test_shared_composer_routes_analysis_and_followup(self):
        routes = [
            ('简要分析这篇文章', '{"intent":"quick","target":"analysis"}', 'quick'),
            ('完整分析这篇文章', '{"intent":"full","target":"analysis"}', 'full'),
            ('逐段分析全文', '{"intent":"deep","target":"analysis"}', 'deep'),
            ('解释术语', '{"intent":"followup","target":"auto"}', 'followup'),
        ]
        for question, response, expected in routes:
            with self.subTest(expected=expected):
                self.window.question.setPlainText(question)
                with patch('paperreader.ui.window_parts.followup.complete', return_value=response), \
                     patch.object(self.window, 'analyze') as analyze, \
                     patch.object(self.window, 'ask') as ask:
                    self.window.submit_request(); self.wait()
                if expected == 'followup':
                    ask.assert_called_once()
                    analyze.assert_not_called()
                else:
                    analyze.assert_called_once_with(mode=expected, paper=self.window.paper,
                                                    instruction=question, previous_report='')
                    ask.assert_not_called()
                self.assertEqual(self.window.send_button.text(), '发送 ↑')
        self.assertEqual(self.errors, [])
