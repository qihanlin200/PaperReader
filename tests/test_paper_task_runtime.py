import time
import unittest
from threading import Event
from unittest.mock import patch
import fitz
from tests.ui import base as ui_base


class PaperTaskRuntimeTests(unittest.TestCase):
    setUpClass = classmethod(ui_base.WindowTestCase.setUpClass.__func__)
    setUp = ui_base.WindowTestCase.setUp
    tearDown = ui_base.WindowTestCase.tearDown

    def wait(self):
        self.until(lambda: not any(s.get('busy') for s in self.window.__dict__.get('_paper_tasks', {}).values()))

    def until(self, predicate):
        deadline = time.monotonic() + 5
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents(); time.sleep(.005)
        self.app.processEvents()
        self.assertTrue(predicate())

    def second_paper(self):
        with fitz.open() as doc:
            doc.new_page().insert_text((72, 72), 'Second paper')
            return self.library.import_pdf(doc.tobytes(), 'Second')

    def test_two_analyses_run_independently_and_same_paper_is_serial(self):
        a, b = self.window.paper, self.second_paper()
        started_a, started_b = Event(), Event()
        release_a, release_b = Event(), Event()
        def analyze(pages, config, key, mode, complete, emit, **kwargs):
            second = 'Second' in pages[0][1]
            started, release = (started_b, release_b) if second else (started_a, release_a)
            started.set()
            if not release.wait(4): raise RuntimeError('test timeout')
            return dict(scope='all', text='RESULT B' if second else 'RESULT A', segments=1)
        try:
            with patch('paperreader.ui.window.run_analysis', side_effect=analyze) as model:
                self.window.analyze(); self.until(started_a.is_set)
                self.window.analyze()
                self.assertEqual(model.call_count, 1)
                self.window.reload(b['id'])
                self.assertFalse(self.window.busy)
                self.window.analyze(); self.until(started_b.is_set)
                self.assertEqual(model.call_count, 2)
                self.assertEqual(self.window.send_button.text(), '停止')
                release_a.set()
                self.until(lambda: not self.window.paper_runtime(a).get('busy'))
                self.assertTrue(self.window.busy)
                self.assertEqual(self.window.send_button.text(), '停止')
                self.assertNotIn('RESULT A', self.window.summary.toPlainText())
                self.assertIn('RESULT A', self.library.get(a['id'])['summary'])
                self.window.reload(a['id'])
                self.assertFalse(self.window.busy)
                self.assertIn('RESULT A', self.window.summary.toPlainText())
                release_b.set(); self.wait()
                self.assertIn('RESULT B', self.library.get(b['id'])['summary'])
                self.assertFalse(self.errors)
        finally:
            release_a.set(); release_b.set(); self.wait()

    def test_followup_completes_on_original_paper_after_switch(self):
        a, b = self.window.paper, self.second_paper()
        started, release = Event(), Event()
        def answer(config, key, messages, on_chunk=None, **kwargs):
            started.set()
            if not release.wait(4): raise RuntimeError('test timeout')
            on_chunk('ANSWER A')
            return 'ANSWER A'
        try:
            with patch('paperreader.ui.window.complete', side_effect=answer):
                self.window.question.setPlainText('你是谁')
                self.window.ask(); self.until(started.is_set)
                self.window.reload(b['id'])
                self.window.question.setPlainText('B 的草稿')
                self.assertFalse(self.window.busy)
                release.set(); self.wait()
                self.assertEqual(self.window.question.toPlainText(), 'B 的草稿')
                self.assertNotIn('ANSWER A', self.window.chat.toPlainText())
                self.assertEqual(self.library.get(a['id'])['messages'][-1]['content'], 'ANSWER A')
                self.assertEqual(self.library.get(b['id'])['messages'], [])
        finally:
            release.set(); self.wait()

    def test_intent_can_finish_after_switch_and_start_original_analysis(self):
        a, b = self.window.paper, self.second_paper()
        router_started, router_release = Event(), Event()
        analysis_started, analysis_release = Event(), Event()
        def router(*args, **kwargs):
            router_started.set(); router_release.wait(4)
            return '{"intent":"quick"}'
        def analyze(pages, *args, **kwargs):
            self.assertIn('Paper text', pages[0][1])
            analysis_started.set(); analysis_release.wait(4)
            return dict(scope='all', text='ROUTED A', segments=1)
        try:
            with patch('paperreader.ui.window_parts.followup.complete', side_effect=router), \
                    patch('paperreader.ui.window.run_analysis', side_effect=analyze):
                self.window.question.setPlainText('分析这篇论文')
                self.window.submit_request(); self.until(router_started.is_set)
                self.window.reload(b['id'])
                self.window.question.setPlainText('B 草稿')
                router_release.set(); self.until(analysis_started.is_set)
                self.assertFalse(self.window.busy)
                self.assertEqual(self.window.question.toPlainText(), 'B 草稿')
                analysis_release.set(); self.wait()
                self.assertIn('ROUTED A', self.library.get(a['id'])['summary'])
                self.assertEqual(self.library.get(b['id'])['summary'], '')
                self.assertFalse(self.errors)
        finally:
            router_release.set(); analysis_release.set(); self.wait()

    def test_stop_only_cancels_selected_paper(self):
        a, b = self.window.paper, self.second_paper()
        started_a, started_b = Event(), Event()
        release = Event()
        def analyze(pages, *args, cancel=None, **kwargs):
            second = 'Second' in pages[0][1]
            (started_b if second else started_a).set()
            if second:
                release.wait(4)
            else:
                cancel.wait(4)
            return dict(scope='all', text='B complete' if second else 'A partial', segments=1)
        try:
            with patch('paperreader.ui.window.run_analysis', side_effect=analyze):
                self.window.analyze(); self.until(started_a.is_set)
                self.window.reload(b['id']); self.window.analyze(); self.until(started_b.is_set)
                cancel_b = self.window.analysis_cancel
                self.window.reload(a['id'])
                self.assertTrue(self.window.busy)
                self.assertEqual(self.window.read_button.text(), '停止')
                self.window.toggle_ask()
                self.until(lambda: not self.window.busy)
                self.assertFalse(cancel_b.is_set())
                self.assertTrue(self.window.paper_runtime(b)['busy'])
                self.assertTrue(self.library.get(a['id'])['analyses']['quick']['stopped'])
                release.set(); self.wait()
                self.assertIn('B complete', self.library.get(b['id'])['summary'])
        finally:
            release.set()
            cancel_a = self.window.paper_runtime(a).get('analysis_cancel')
            if cancel_a: cancel_a.set()
            self.wait()

    def test_background_failure_does_not_interrupt_current_paper(self):
        a, b = self.window.paper, self.second_paper()
        started, fail_now = Event(), Event()
        def analyze(*args, **kwargs):
            started.set(); fail_now.wait(4)
            raise ValueError('A model failed')
        try:
            with patch('paperreader.ui.window.run_analysis', side_effect=analyze):
                self.window.analyze(); self.until(started.is_set)
                self.window.reload(b['id'])
                self.window.question.setPlainText('继续阅读 B')
                fail_now.set(); self.wait()
                self.assertFalse(self.errors)
                self.assertEqual(self.window.question.toPlainText(), '继续阅读 B')
                self.assertEqual(self.window.paper_runtime(a)['error'], 'A model failed')
                self.assertEqual(self.window.send_button.text(), '发送 ↑')
        finally:
            fail_now.set(); self.wait()
