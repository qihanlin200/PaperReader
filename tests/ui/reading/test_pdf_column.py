from tests.ui.base import WindowTestCase
import time
from unittest.mock import patch
import fitz
from PySide6.QtWidgets import QApplication


class PdfColumnTests(WindowTestCase):
    def test_analysis_page_references_open_the_pdf_page(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QTextCursor
        from paperreader.ui.markdown import link_analysis_pages

        pdf = fitz.open()
        for page in range(3):
            pdf.new_page().insert_text((72, 72), f'Page {page + 1}')
        paper = self.library.import_pdf(pdf.tobytes(), 'Cited pages')
        pdf.close()
        self.window.reload(paper['id'])
        source = '依据：第 2 页和 p.3。代码 `p.2`，公式 \\(p.2\\)，已有 [p.2](https://example.org)。第 9 页。'
        self.window.paper.setdefault('analyses', {})['quick'] = {'text': source}
        self.window.refresh_analysis()
        doc = self.window.summary.document()
        cursor = doc.find('第 2 页')
        self.assertFalse(cursor.isNull())
        cursor.setPosition(cursor.selectionStart())
        cursor.movePosition(QTextCursor.MoveOperation.NextCharacter)
        href = cursor.charFormat().anchorHref()
        self.assertIn('paperreader-page://open', href)
        self.window.summary.anchorClicked.emit(QUrl(href))
        self.assertEqual(self.window.view.citation_page, 1)
        self.assertIn('p.3', self.window.summary.toPlainText())
        self.assertEqual(link_analysis_pages('第 9 页', paper['id'], 3), '第 9 页')
        self.assertIn('`p.2`', link_analysis_pages('`p.2`', paper['id'], 3))

    def test_analysis_shows_cited_pdf_figure_near_its_reference(self):
        pdf = fitz.open()
        page = pdf.new_page()
        page.draw_rect(fitz.Rect(90, 130, 430, 310), color=(0, 0, 0), fill=(1, 0, 0))
        page.insert_text((90, 350), 'Figure 1: Model architecture')
        paper = self.library.import_pdf(pdf.tobytes(), 'Figure paper')
        pdf.close()
        self.window.reload(paper['id'])
        self.window.paper.setdefault('analyses', {})['quick'] = {
            'text': '方法使用 Figure 1 展示模型结构，见第 1 页。\n\n下一段分析。'}
        self.window.refresh_analysis()
        browser = self.window.summary
        self.assertIn('原文图 1', browser.toPlainText())
        self.assertLess(browser.toPlainText().index('原文图 1'),
                        browser.toPlainText().index('下一段分析'))
        self.assertTrue(any(key.startswith('paperreader-figure:')
                            for key in browser.math_resources))
        self.assertIn('paperreader-page://open', browser.document().toHtml())
        self.assertIn('原文图 1', browser.document().toHtml())

        self.window.paper['analyses']['quick']['text'] = 'Figure 9 没有对应的原文图。'
        self.window.refresh_analysis()
        self.assertFalse(any(key.startswith('paperreader-figure:')
                             for key in browser.math_resources))

    def test_continuous_scroll_lazy_render_and_selection_page(self):
        doc = fitz.open()
        for i in range(20): doc.new_page().insert_text((72, 72), f"Page {i}")
        paper = self.library.import_pdf(doc.tobytes(), 'Long paper'); doc.close()
        self.window.reload(paper['id']); self.window.show()
        for _ in range(10): self.app.processEvents()
        reader = self.window.view
        reader.jump(10)
        for _ in range(10): self.app.processEvents()
        self.assertEqual(self.window.page, 10)
        self.assertLess(sum(v.page is not None for v in reader.pages), 7)
        self.assertIsNotNone(reader.pages[10].page)
        reader.verticalScrollBar().setValue(reader.offsets[11] + 50)
        for _ in range(10): self.app.processEvents()
        self.assertEqual(self.window.page, 11)
        self.window.pdf_action(12, '高亮', 'selected', [[72, 60, 110, 75]])
        self.assertEqual(self.window.paper['marks'][-1]['page'], 12)
        reader.zoom(1.18)
        for _ in range(10): self.app.processEvents()
        self.assertEqual(self.window.page, 11)
        self.assertEqual(len(reader.pages), 20)

    def test_drag_selection_mouse_events_and_context_action(self):
        from PySide6.QtTest import QTest
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtGui import QContextMenuEvent
        from paperreader.ui.pdf import PageView
        doc = fitz.open()
        page = doc.new_page(); page.insert_text((72, 72), 'Alpha Beta Gamma')
        view = PageView(); view.display(page, []); view.show()
        words = page.get_text('words', sort=True)
        y = int((words[0][1] + words[0][3])/2 * view.scale)
        start = QPoint(int(words[0][0]*view.scale)+1, y)
        end = QPoint(int(words[1][2]*view.scale)-1, y)
        # Same-height drags used to produce a zero-height PDF rectangle and no words.
        QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
        self.assertEqual(view.selected()[0], 'Alpha Beta')
        emitted = []
        view.action.connect(lambda *args: emitted.append(args))
        from unittest.mock import MagicMock
        menu = MagicMock()
        menu.exec.return_value.text.return_value = "复制"
        with patch('paperreader.ui.pdf.QMenu', return_value=menu):
            view.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, end, view.mapToGlobal(end)))
        self.assertEqual(emitted[0][0], '复制')
        self.assertEqual(emitted[0][1], 'Alpha Beta')
        QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=end)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=start)
        self.assertEqual(view.selected()[0], 'Alpha Beta')
        view.close(); doc.close()

    def test_pdf_drag_selects_exact_characters_in_both_directions(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        from paperreader.ui.pdf import PageView
        doc = fitz.open()
        page = doc.new_page(); page.insert_text((72, 72), 'Alpha Beta')
        view = PageView(); view.display(page, []); view.show()
        chars = [char for span in page.get_text('rawdict')['blocks'][0]['lines'][0]['spans']
                 for char in span['chars']]
        def point(index, after=False):
            rect = fitz.Rect(chars[index]['bbox'])
            x = rect.x1 - .2 if after else rect.x0 + .2
            return QPoint(round(x * view.scale), round((rect.y0 + rect.y1) / 2 * view.scale))
        start, end = point(2), point(7, after=True)  # p through e
        QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(view, point(3, after=True))
        self.assertEqual(view.selected()[0], 'ph')
        QTest.mouseMove(view, end)
        self.assertEqual(view.selected()[0], 'pha Be')
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
        self.assertEqual(view.selected()[0], 'pha Be')
        QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=end)
        QTest.mouseMove(view, start)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=start)
        self.assertEqual(view.selected()[0], 'pha Be')
        QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=point(0))
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=point(0, after=True))
        self.assertEqual(view.selected()[0], 'A')
        QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
        self.assertEqual(view.selected(), ('', []))
        view.close(); doc.close()

    def test_pdf_drag_selects_across_pages_in_both_directions(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        from paperreader.ui.pdf import ContinuousPDF
        doc = fitz.open()
        for number, text in enumerate(('Alpha Beta', 'Second Page', 'Third End'), 1):
            page = doc.new_page(width=300, height=260)
            page.insert_text((40, 65), text)
            page.insert_text((148, 245), str(number))
        reader = ContinuousPDF(); reader.resize(640, 800); reader.show(); reader.load(doc)
        self.app.processEvents()
        for index in range(3):
            reader.ensure_selection_page(index)
        def point(index, x):
            view = reader.pages[index]
            word = view.words[0]
            return QPoint(round(x * view.scale), round((word[1] + word[3]) / 2 * view.scale))
        first = point(0, reader.pages[0].words[0][0] + 1)
        last = point(1, reader.pages[1].words[0][2] - .2)
        start_view, end_view = reader.pages[:2]
        cross_end = start_view.mapFrom(reader.widget(), end_view.mapTo(reader.widget(), last))
        QTest.mousePress(start_view, Qt.MouseButton.LeftButton, pos=first)
        QTest.mouseMove(start_view, cross_end)
        QTest.mouseRelease(start_view, Qt.MouseButton.LeftButton, pos=cross_end)
        payload = reader.cross_selection_payload()
        self.assertEqual([item[0] for item in payload], [0, 1])
        self.assertEqual(payload[0][1], 'Alpha Beta')
        self.assertEqual(payload[1][1], 'Second')
        self.assertTrue(all(item[2] for item in payload))
        reader.clear_cross_selection()
        reverse_start = point(1, reader.pages[1].words[0][2] - .2)
        reverse_end = point(0, reader.pages[0].words[0][0] + 1)
        cross_end = end_view.mapFrom(reader.widget(), start_view.mapTo(reader.widget(), reverse_end))
        QTest.mousePress(end_view, Qt.MouseButton.LeftButton, pos=reverse_start)
        QTest.mouseMove(end_view, cross_end)
        QTest.mouseRelease(end_view, Qt.MouseButton.LeftButton, pos=cross_end)
        payload = reader.cross_selection_payload()
        self.assertEqual([item[0] for item in payload], [0, 1])
        self.assertEqual(payload[0][1], 'Alpha Beta')
        self.assertEqual(payload[1][1], 'Second')
        reader.clear_cross_selection()
        third_view = reader.pages[2]
        third = point(2, third_view.words[0][2] - .2)
        cross_end = start_view.mapFrom(reader.widget(), third_view.mapTo(reader.widget(), third))
        QTest.mousePress(start_view, Qt.MouseButton.LeftButton, pos=first)
        QTest.mouseMove(start_view, cross_end)
        QTest.mouseRelease(start_view, Qt.MouseButton.LeftButton, pos=cross_end)
        payload = reader.cross_selection_payload()
        self.assertEqual([item[0] for item in payload], [0, 1, 2])
        self.assertEqual(payload[1][1], 'Second Page')
        self.assertEqual(payload[2][1], 'Third')
        reader.verticalScrollBar().setValue(reader.verticalScrollBar().maximum())
        reader.scrolled()
        self.assertEqual([item[1] for item in reader.cross_selection_payload()],
                         [item[1] for item in payload])
        reader.clear_document(); reader.close(); doc.close()

    def test_cross_page_selection_actions_use_all_selected_pages(self):
        from PySide6.QtWidgets import QApplication
        doc = fitz.open()
        for label in ('First page', 'Second page'):
            doc.new_page().insert_text((72, 72), label)
        paper = self.library.import_pdf(doc.tobytes(), 'Cross page paper')
        doc.close(); self.window.reload(paper['id'])
        selected = [(0, 'First', [[72, 60, 100, 75]]),
                    (1, 'Second', [[72, 60, 112, 75]])]
        with patch.object(self.window.view, 'cross_selection_payload', return_value=selected):
            self.window.pdf_action(1, '复制', 'Second', selected[1][2])
            self.assertEqual(QApplication.clipboard().text(), 'First\n\nSecond')
            self.window.pdf_action(1, '针对所选内容提问', 'Second', selected[1][2])
            self.assertIn('第 1–2 页', self.window.quote)
            self.assertIn('First\n\nSecond', self.window.quote)
            self.window.pdf_action(1, '高亮', 'Second', selected[1][2])
        self.assertEqual([mark['page'] for mark in self.window.paper['marks']], [0, 1])
        self.assertEqual([mark['text'] for mark in self.window.paper['marks']], ['First', 'Second'])

    def test_retina_render_resolution_and_native_pinch(self):
        from math import ceil
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QNativeGestureEvent, QPointingDevice
        from paperreader.ui.pdf import PageView
        doc = fitz.open(); page = doc.new_page()
        page.insert_text((72, 72), 'Retina test')
        view = PageView()
        with patch.object(PageView, 'devicePixelRatioF', return_value=2.0):
            view.display(page, [])
        self.assertEqual(view.width(), ceil(page.rect.width * view.scale))
        self.assertEqual(view.bitmap.devicePixelRatio(), 2.0)
        self.assertGreaterEqual(view.bitmap.width(), view.width()*2-1)
        word = page.get_text('words')[0]
        y = int((word[1]+word[3])/2 * view.scale)
        view.anchor = QPoint(int(word[0]*view.scale), y)
        view.endpoint = QPoint(int(word[2]*view.scale), y)
        self.assertEqual(view.selected()[0], 'Retina')
        view.close(); doc.close()
        self.window.show(); self.app.processEvents()
        reader = self.window.view
        old_scale = reader.scale
        centre = reader.viewport().rect().center()
        event = QNativeGestureEvent(Qt.NativeGestureType.ZoomNativeGesture,
            QPointingDevice.primaryPointingDevice(), 2, QPointF(centre), QPointF(centre),
            QPointF(reader.viewport().mapToGlobal(centre)), .2, QPointF())
        self.assertTrue(reader.eventFilter(reader.viewport(), event))
        self.assertAlmostEqual(reader.scale, old_scale*1.2**1.5)
        self.assertGreater(reader.verticalScrollBar().value(), 0)

    def test_native_pinch_follows_each_delta_and_ignores_duplicate_qt_pinch(self):
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QNativeGestureEvent, QPointingDevice, QWheelEvent
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QGestureEvent, QPinchGesture
        self.window.show(); self.app.processEvents()
        reader = self.window.view
        page = reader.pages[0]
        deadline = time.monotonic() + 6
        while page.bitmap is None and time.monotonic() < deadline:
            QTest.qWait(25)
            self.app.processEvents()
        self.assertIsNotNone(page.bitmap)
        original_bitmap = page.bitmap.cacheKey()
        original_scale = reader.scale
        centre = reader.viewport().rect().center()
        def native(kind, value=0):
            return QNativeGestureEvent(kind, QPointingDevice.primaryPointingDevice(), 2,
                QPointF(centre), QPointF(centre),
                QPointF(reader.viewport().mapToGlobal(centre)), value, QPointF())
        reader.eventFilter(reader.viewport(), native(Qt.NativeGestureType.BeginNativeGesture))
        reader.eventFilter(reader.viewport(), native(Qt.NativeGestureType.ZoomNativeGesture, .04))
        self.assertAlmostEqual(reader.scale, original_scale*1.04**1.5)
        reader.eventFilter(reader.viewport(), native(Qt.NativeGestureType.ZoomNativeGesture, .06))
        self.assertAlmostEqual(reader.scale, original_scale*1.04**1.5*1.06**1.5)
        self.assertTrue(page.fast_preview)
        self.assertEqual(page.bitmap.cacheKey(), original_bitmap)
        pinch = QPinchGesture(); pinch.setScaleFactor(1.3); pinch.setLastScaleFactor(1.0)
        self.assertTrue(reader.eventFilter(reader.viewport(), QGestureEvent([pinch])))
        wheel = QWheelEvent(QPointF(centre), QPointF(reader.viewport().mapToGlobal(centre)),
            QPoint(0, 120), QPoint(0, 120), Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.ControlModifier, Qt.ScrollPhase.ScrollUpdate, False)
        self.assertTrue(reader.eventFilter(reader.viewport(), wheel))
        self.assertAlmostEqual(reader.scale, original_scale*1.04**1.5*1.06**1.5)
        reader.eventFilter(reader.viewport(), native(Qt.NativeGestureType.EndNativeGesture))
        self.assertTrue(reader.settle_timer.isActive())
        self.assertEqual(reader.settle_timer.interval(), 90)

    def test_pinch_or_ctrl_wheel_alone_still_zooms_on_macos(self):
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QNativeGestureEvent, QPointingDevice, QWheelEvent
        from PySide6.QtWidgets import QGestureEvent, QPinchGesture
        self.window.show(); self.app.processEvents()
        reader = self.window.view
        initial = reader.scale
        centre = reader.viewport().rect().center()
        pinch = QPinchGesture(); pinch.setLastScaleFactor(1.0); pinch.setScaleFactor(1.1)
        self.assertTrue(reader.eventFilter(reader.viewport(), QGestureEvent([pinch])))
        self.assertAlmostEqual(reader.scale, initial*1.1**1.5)
        reader.finish_zoom_preview()
        begin = QNativeGestureEvent(Qt.NativeGestureType.BeginNativeGesture,
            QPointingDevice.primaryPointingDevice(), 3, QPointF(centre), QPointF(centre),
            QPointF(reader.viewport().mapToGlobal(centre)), 0, QPointF())
        reader.eventFilter(reader.viewport(), begin)
        wheel = QWheelEvent(QPointF(centre), QPointF(reader.viewport().mapToGlobal(centre)),
            QPoint(0, 120), QPoint(0, 120), Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.ControlModifier, Qt.ScrollPhase.ScrollUpdate, False)
        self.assertTrue(reader.eventFilter(reader.viewport(), wheel))
        self.assertGreater(reader.scale, initial*1.1**1.5)

    def test_mouse_wheel_scrolls_and_ctrl_wheel_zooms(self):
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent
        self.window.show(); self.app.processEvents()
        reader = self.window.view
        reader.resize(450, 300); self.app.processEvents()
        centre = reader.viewport().rect().center()
        global_centre = QPointF(reader.viewport().mapToGlobal(centre))
        original_scale = reader.scale
        scroll = reader.verticalScrollBar()
        self.assertGreater(scroll.maximum(), 0)
        scroll.setValue(0)
        plain = QWheelEvent(QPointF(centre), global_centre, QPoint(), QPoint(0, -120),
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.ScrollUpdate, False)
        QApplication.sendEvent(reader.viewport(), plain)
        self.assertGreater(scroll.value(), 0)
        self.assertEqual(reader.scale, original_scale)
        zoom = QWheelEvent(QPointF(centre), global_centre, QPoint(), QPoint(0, 120),
            Qt.MouseButton.NoButton, Qt.KeyboardModifier.ControlModifier,
            Qt.ScrollPhase.ScrollUpdate, False)
        QApplication.sendEvent(reader.viewport(), zoom)
        self.assertAlmostEqual(reader.scale, original_scale*2**(120/480))

    def test_pdf_fullscreen_defaults_to_150_and_restores_preview_width(self):
        from PySide6.QtTest import QTest
        self.window.show()
        QTest.qWait(120); self.app.processEvents()
        reader = self.window.view
        def expected_fit():
            width = min(reader.viewport().width(), reader.width() - 2 * reader.frameWidth()
                        - reader.verticalScrollBar().sizeHint().width())
            return max(.5, min(4, (width-28)/reader.pages[0].base_size[0]))
        self.assertTrue(reader.auto_fit_width)
        self.window.toggle_pdf_fullscreen()
        QTest.qWait(120); self.app.processEvents()
        self.assertAlmostEqual(reader.scale, 1.5, places=2)
        self.window.zoom(1.2)
        self.assertAlmostEqual(self.window.paper["fullscreen_pdf_scale"], 1.8, places=2)
        self.window.dock_pdf()
        self.app.processEvents()
        if self.window.reading_splitter.sizes()[0] == 0:
            self.window.reading_splitter.toggle(0)
        QTest.qWait(120); self.app.processEvents()
        self.assertAlmostEqual(reader.scale, expected_fit(), places=2)

    def test_fullscreen_zoom_is_saved_per_paper_and_restored_on_reload(self):
        from PySide6.QtTest import QTest
        original_id = self.window.paper["id"]
        self.window.toggle_pdf_fullscreen()
        QTest.qWait(120)
        self.window.zoom(1.2)
        self.window.dock_pdf()
        self.window.persist()
        self.window.reload(original_id)
        self.window.toggle_pdf_fullscreen()
        QTest.qWait(120)
        self.assertAlmostEqual(self.window.view.scale, 1.8, places=2)
        self.window.dock_pdf()
        pdf = fitz.open()
        pdf.new_page().insert_text((72, 72), "Another article")
        other = self.library.import_pdf(pdf.tobytes(), "Another article")
        pdf.close()
        self.window.reload(other["id"])
        self.window.toggle_pdf_fullscreen()
        QTest.qWait(120)
        self.assertAlmostEqual(self.window.view.scale, 1.5, places=2)
        self.window.dock_pdf()

    def test_pdf_selection_followup_preserves_independent_window(self):
        from PySide6.QtTest import QTest
        self.window.show()
        for maximized in (False, True):
            with self.subTest(maximized=maximized):
                if maximized:
                    self.window.toggle_pdf_fullscreen()
                else:
                    self.window.toggle_pdf_popout()
                QTest.qWait(80)
                floating = self.window.pdf_window
                geometry = floating.geometry()
                scale = self.window.view.scale
                sizes = self.window.reading_splitter.sizes()
                with patch.object(self.window, 'raise_') as raised, \
                     patch.object(self.window, 'activateWindow') as activated, \
                     patch.object(self.window.question, 'setFocus') as focused:
                    self.window.pdf_action(0, '针对所选内容提问', 'Paper text',
                                           [[72, 60, 120, 80]])
                    self.app.processEvents()
                    raised.assert_not_called()
                    activated.assert_not_called()
                    focused.assert_not_called()
                self.assertIs(self.window.pdf_window, floating)
                self.assertEqual(floating.isMaximized(), maximized)
                self.assertEqual(floating.geometry(), geometry)
                self.assertAlmostEqual(self.window.view.scale, scale)
                self.assertEqual(self.window.reading_splitter.sizes(), sizes)
                self.assertEqual(self.window.current_view_mode, 2)
                self.assertTrue(self.window.quote_box.isVisible())
                self.assertIn('Paper text', self.window.quote)
                self.assertEqual(self.window.quote_passage.page, 0)
                self.window.dock_pdf()

    def test_docked_pdf_selection_followup_focuses_composer(self):
        self.window.show()
        self.app.processEvents()
        self.window.pdf_action(0, '针对所选内容提问', 'Paper text', [[72, 60, 120, 80]])
        self.app.processEvents()
        self.assertTrue(self.window.question.hasFocus())
        self.assertIn('Paper text', self.window.quote)

    def test_pdf_popout_and_close_restore_same_reader_in_three_panes(self):
        from PySide6.QtTest import QTest
        self.window.show()
        reader, document = self.window.view, self.window.doc
        self.window.toggle_pdf_popout()
        QTest.qWait(80)
        floating = self.window.pdf_window
        self.assertIsNotNone(floating)
        self.assertIs(floating.centralWidget(), self.window.pdf_reader_panel)
        self.assertIs(self.window.view, reader)
        self.assertIs(reader.doc, document)
        self.assertEqual(self.window.current_view_mode, 2)
        self.assertEqual(self.window.reading_splitter.count(), 3)
        self.assertEqual(self.window.pdf_popout_button.text(), '')
        self.assertEqual(self.window.pdf_popout_button.accessibleName(), '收起原文窗口')
        self.assertFalse(self.window.pdf_popout_button.icon().isNull())
        self.assertTrue(all(control.isVisible() for control in self.window.pdf_layout_buttons.values()))
        self.window.set_pdf_columns(2)
        self.assertTrue(self.window.pdf_layout_buttons[2].isChecked())
        self.assertEqual(reader.columns, 2)
        self.assertIs(self.window.pdf_fullscreen_button.parentWidget(), self.window.pdf_header)
        floating.resize(760, 560)
        floating.move(-150, 80)
        self.app.processEvents()
        self.assertLess(floating.x(), 0)
        floating.close()
        self.app.processEvents()
        self.assertIsNone(self.window.pdf_window)
        self.assertIs(self.window.reading_splitter.widget(0), self.window.pdf_reader_panel)
        self.assertEqual(self.window.current_view_mode, 3)
        self.assertTrue(all(size > 0 for size in self.window.reading_splitter.sizes()))
        self.assertEqual(self.window.pdf_popout_button.text(), '')
        self.assertEqual(self.window.pdf_popout_button.accessibleName(), '弹出原文窗口')
        self.assertTrue(all(control.isHidden() for control in self.window.pdf_layout_buttons.values()))
        self.assertEqual(reader.columns, 1)

    def test_fullscreen_is_a_maximized_independent_window(self):
        from PySide6.QtTest import QTest
        self.window.show()
        self.window.toggle_pdf_fullscreen()
        QTest.qWait(80)
        floating = self.window.pdf_window
        self.assertTrue(floating.isMaximized())
        self.assertFalse(self.window.isFullScreen())
        self.assertTrue(self.window.isVisible())
        self.assertEqual(self.window.current_view_mode, 2)
        self.assertAlmostEqual(self.window.view.scale, 1.5, places=2)
        self.window.toggle_pdf_fullscreen()
        QTest.qWait(40)
        self.assertIs(self.window.pdf_window, floating)
        self.assertFalse(floating.isMaximized())
        self.window.toggle_pdf_popout()
        self.assertIsNone(self.window.pdf_window)
        self.assertEqual(self.window.current_view_mode, 3)

    def test_selecting_three_panes_docks_floating_pdf(self):
        self.window.toggle_pdf_popout()
        self.window.set_view_mode(3)
        self.app.processEvents()
        self.assertIsNone(self.window.pdf_window)
        self.assertEqual(self.window.reading_splitter.count(), 3)

    def test_pdf_auto_fit_tracks_preview_resize_until_manual_zoom(self):
        from PySide6.QtTest import QTest
        self.window.show()
        QTest.qWait(120); self.app.processEvents()
        reader = self.window.view
        def expected_fit():
            width = min(reader.viewport().width(), reader.width() - 2 * reader.frameWidth()
                        - reader.verticalScrollBar().sizeHint().width())
            return max(.5, min(4, (width - 28) / reader.pages[0].base_size[0]))
        self.assertTrue(self.window.pdf_calibrate_button.isChecked())
        self.window.reading_splitter.setSizes([650, 400, 400])
        QTest.qWait(120); self.app.processEvents()
        self.assertAlmostEqual(reader.scale, expected_fit(), places=2)
        self.window.zoom(1.2)
        manual_scale = reader.scale
        self.assertFalse(reader.auto_fit_width)
        self.assertFalse(self.window.pdf_calibrate_button.isChecked())
        self.window.reading_splitter.setSizes([500, 475, 475])
        QTest.qWait(120); self.app.processEvents()
        self.assertAlmostEqual(reader.scale, manual_scale)
        self.window.pdf_calibrate_button.click()
        QTest.qWait(120); self.app.processEvents()
        self.assertTrue(reader.auto_fit_width)
        self.assertAlmostEqual(reader.scale, expected_fit(), places=2)

    def test_live_zoom_reuses_pages_and_bitmap_until_settled(self):
        from PySide6.QtTest import QTest
        self.window.show()
        for _ in range(10): self.app.processEvents()
        reader = self.window.view; page = reader.pages[0]
        deadline = time.monotonic() + 6
        while page.bitmap is None and time.monotonic() < deadline:
            QTest.qWait(25)
            self.app.processEvents()
        self.assertIsNotNone(page.bitmap)
        bitmap_key = page.bitmap.cacheKey()
        old_render_scale = page.render_scale
        reader.zoom(1.1)
        reader.zoom(1.05)
        self.assertIs(reader.pages[0], page)
        self.assertEqual(page.bitmap.cacheKey(), bitmap_key)
        self.assertEqual(page.render_scale, old_render_scale)
        deadline = time.monotonic() + 6
        while page.render_scale != reader.scale and time.monotonic() < deadline:
            QTest.qWait(25)
            self.app.processEvents()
        self.assertEqual(page.render_scale, reader.scale)
        self.assertNotEqual(page.bitmap.cacheKey(), bitmap_key)

    def test_pdf_context_menu_adds_quick_annotation_without_dialog(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QIcon
        from PySide6.QtTest import QTest
        from unittest.mock import MagicMock
        self.window.show()
        page_view = self.window.view.pages[0]
        deadline = time.monotonic() + 6
        while page_view.page is None and time.monotonic() < deadline:
            self.app.processEvents(); QTest.qWait(25)
        self.assertIsNotNone(page_view.page)
        class FakeMenu:
            def __init__(self, parent):
                if parent is page_view:
                    raise AssertionError('菜单不应继承 PDF 页面白色样式')
                self.actions = []
            def setObjectName(self, name):
                pass
            def addSeparator(self):
                pass
            def addAction(self, *args):
                action = MagicMock()
                action.text.return_value = args[-1]
                action.icon.return_value = args[0] if len(args) == 2 else QIcon()
                self.actions.append(action)
                return action
            def exec(self, position):
                action = next(item for item in self.actions if item.text() == '快速批注')
                self.assertions(self.actions, action)
                return action
        def check_action(actions, action):
            self.assertEqual(len(actions), 8)
            self.assertTrue(all(not item.icon().isNull() for item in actions))
            self.assertFalse(action.icon().isNull())
            action.setEnabled.assert_called_with(True)
        with patch('paperreader.ui.pdf.QMenu', FakeMenu), patch.object(
                self.window, 'edit_markdown', side_effect=AssertionError('不应弹出编辑窗口')):
            FakeMenu.assertions = staticmethod(check_action)
            page_view.show_context_menu(QPoint(90, 100), QPoint(90, 100))
        mark = self.library.get(self.paper['id'])['marks'][-1]
        self.assertEqual(mark['kind'], 'quick')
        self.assertTrue(mark['highlight'])
        self.assertRegex(mark['comment'], r'^快速批注点 · \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$')
        self.assertEqual(self.window.analysis_tabs.currentWidget(), self.window.marks_tab)
        self.assertEqual(self.window.marks.currentRow(), 0)
        self.assertIn(mark['comment'], self.window.mark_preview.toPlainText())

    def test_pdf_click_shows_caret_only_on_text(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        from paperreader.ui.pdf import PageView
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((72, 72), 'Paper text')
        view = PageView()
        view.display(page, [])
        view.show()
        word = view.words[0]
        text_pos = QPoint(round((word[0] + word[2]) / 2 * view.scale),
                          round((word[1] + word[3]) / 2 * view.scale))
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=text_pos)
        self.assertIsNotNone(view.caret)
        self.assertIsNone(view.caret_at(QPoint(10, 10)))
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
        self.assertIsNone(view.caret)
        view.close(); doc.close()

    def test_double_click_word_blank_and_rotated_page(self):
        from PySide6.QtTest import QTest
        from PySide6.QtCore import QPoint, Qt
        from paperreader.ui.pdf import PageView
        doc = fitz.open(); page = doc.new_page()
        page.insert_text((72, 72), 'Alpha Beta Gamma')
        for rotation in (0, 90):
            page.set_rotation(rotation)
            view = PageView(); view.scale = .75; view.display(page, []); view.show()
            self.app.processEvents()
            rect = fitz.Rect(view.words[1][:4]) * page.rotation_matrix
            centre = (rect.tl + rect.br)/2
            point = QPoint(round(centre.x*view.scale), round(centre.y*view.scale))
            QTest.mouseDClick(view, Qt.MouseButton.LeftButton, pos=point)
            QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=point)
            self.assertEqual(view.selected()[0], 'Beta')
            self.assertEqual(view.selected()[1], [list(view.words[1][:4])])
            QTest.mouseDClick(view, Qt.MouseButton.LeftButton, pos=QPoint(10,10))
            self.assertEqual(view.selected(), ('', []))
            view.close()
        doc.close()

    def test_triple_click_selects_only_clicked_paragraph(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        from paperreader.ui.pdf import PageView

        with fitz.open() as doc:
            page = doc.new_page(width=600, height=800)
            page.insert_text((50, 80), "Alpha starts the paragraph.\nSecond line continues.\nThird line finishes.")
            page.insert_text((330, 80), "Right column starts here.\nRight column continues.\nRight column finishes.")
            page.insert_text((50, 180), "Next paragraph remains separate.")
            for rotation in (0, 90):
                page.set_rotation(rotation)
                view = PageView()
                view.scale = .75
                view.display(page, [])
                view.show()
                word = next(word for word in view.words if word[4] == "Alpha")
                rect = fitz.Rect(word[:4]) * page.rotation_matrix
                center = (rect.tl + rect.br) / 2
                point = QPoint(round(center.x * view.scale), round(center.y * view.scale))
                QTest.mouseDClick(view, Qt.MouseButton.LeftButton, pos=point)
                QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=point)
                self.assertEqual(view.selected()[0], "Alpha")
                QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=point)
                text, rects = view.selected()
                self.assertEqual(text, "Alpha starts the paragraph.\nSecond line continues.\nThird line finishes.")
                self.assertTrue(all(rect[0] < 300 for rect in rects))
                QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=point)
                self.assertEqual(view.selected(), ("", []))
                view.close()

    def test_pdf_background_switch_persists_and_ignores_theme_when_off(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from paperreader.services.themes import get_theme

        self.window.show()
        reader = self.window.view
        page = reader.pages[0]

        def await_color(expected):
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline:
                self.app.processEvents()
                if page.bitmap is not None and page.bitmap.toImage().pixelColor(0, 0).name() == expected:
                    return
                QTest.qWait(25)
            self.fail(f"PDF 纸张颜色未更新为 {expected}")

        await_color(get_theme('dark').pdf_paper)
        self.assertTrue(self.window.view.follow_theme)
        QTest.mouseClick(self.window.pdf_color_button, Qt.MouseButton.LeftButton)
        self.assertFalse(self.window.view.follow_theme)
        self.assertFalse(self.library.get(self.paper['id'])['pdf_follow_theme'])
        await_color('#ffffff')
        self.assertTrue(self.window.change_theme('cat'))
        self.assertEqual(page.bitmap.toImage().pixelColor(0, 0).name(), '#ffffff')
        QTest.mouseClick(self.window.pdf_color_button, Qt.MouseButton.LeftButton)
        await_color(get_theme('cat').pdf_paper)
        self.assertTrue(self.library.get(self.paper['id'])['pdf_follow_theme'])
        self.assertFalse(self.errors)

    def test_drag_stays_in_starting_column(self):
        from PySide6.QtCore import QPoint
        from paperreader.ui.pdf import PageView
        doc = fitz.open(); page = doc.new_page(width=600, height=800)
        for row in range(8):
            page.insert_text((50,100+row*18), f'LEFT{row} some words for this paper', fontsize=11)
            page.insert_text((330,100+row*18), f'RIGHT{row} other words for this paper', fontsize=11)
        view = PageView(); view.display(page, [])
        def centre(word):
            r = fitz.Rect(word[:4])*page.rotation_matrix
            return QPoint(round((r.x0+r.x1)/2*view.scale), round((r.y0+r.y1)/2*view.scale))
        for rotation in (0, 90):
            page.set_rotation(rotation); view.display(page, [])
            for prefix, excluded in [('LEFT', 'RIGHT'), ('RIGHT','LEFT')]:
                first = next(w for w in view.words if w[4] == prefix+'1')
                last = next(w for w in view.words if w[4] == prefix+'5')
                for start, end in [(first,last),(last,first)]:
                    view.anchor, view.endpoint = centre(start), centre(end)
                    text, rects = view.selected()
                    self.assertIn(prefix+'3', text)
                    self.assertNotIn(excluded, text)
                    self.assertTrue(all(r[0]<300 if prefix=='LEFT' else r[0]>300 for r in rects))
        view.close(); doc.close()
