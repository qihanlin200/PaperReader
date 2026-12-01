from tests.ui.base import WindowTestCase


from PySide6.QtWidgets import QPushButton


class ReadingPageTests(WindowTestCase):

    def test_splitter_click_collapse_restore_and_immediate_drag(self):
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt, QPoint
        self.window.show(); self.app.processEvents()
        splitter = self.window.splitter
        handle = splitter.handle(1)
        QTest.mouseClick(handle, Qt.MouseButton.LeftButton)
        self.assertEqual(splitter.sizes()[0], 0)
        self.assertFalse(self.window.library_rail_button.property('active'))
        QTest.mouseClick(handle, Qt.MouseButton.LeftButton)
        self.assertGreater(splitter.sizes()[0], 0)
        self.assertTrue(self.window.library_rail_button.property('active'))
        before = splitter.sizes()[0]
        QTest.mousePress(handle, Qt.MouseButton.LeftButton)
        QTest.qWait(handle.HOLD_MS + 150)
        self.assertTrue(handle.dragging)
        QTest.mouseRelease(handle, Qt.MouseButton.LeftButton)
        self.assertEqual(splitter.sizes()[0], before)
        QTest.mousePress(handle, Qt.MouseButton.LeftButton)
        self.assertFalse(handle.dragging)
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtCore import QEvent, QPointF
        local = handle.rect().center() + QPoint(35, 0)
        move = QMouseEvent(QEvent.Type.MouseMove, QPointF(local), QPointF(handle.mapToGlobal(local)),
                           Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        self.app.sendEvent(handle, move)
        self.assertNotEqual(splitter.sizes()[0], before)
        QTest.mouseRelease(handle, Qt.MouseButton.LeftButton)
        # Shift-click can collapse/restore the pane on the other side.
        reading_splitter = self.window.reading_splitter
        QTest.mouseClick(reading_splitter.handle(2), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(reading_splitter.sizes()[2], 0)
        QTest.mouseClick(reading_splitter.handle(2), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.ShiftModifier)
        self.assertGreater(reading_splitter.sizes()[2], 0)

    def test_dark_workspace_structure_and_quote_visibility(self):
        from PySide6.QtGui import QPalette
        from PySide6.QtWidgets import QLabel
        self.window.show(); self.app.processEvents()
        self.assertEqual(self.app.palette().color(QPalette.ColorRole.Window).name(), '#0b1019')
        self.assertEqual(self.window.splitter.count(), 2)
        self.assertEqual(self.window.reading_splitter.count(), 3)
        titles = [label.text() for label in self.window.findChildren(QLabel)]
        for title in ('原文预览', '学习工作台', '论文追问'):
            self.assertIn(title, titles)
        self.assertTrue(self.window.quote_box.isHidden())
        self.window.selection_action('针对所选内容提问', 'Paper text', [[72,60,120,80]], page=0)
        self.assertFalse(self.window.quote_box.isHidden())
        self.window.clear_quote()
        self.assertTrue(self.window.quote_box.isHidden())
        calibrate = next(button for button in self.window.findChildren(QPushButton)
                         if button.text() == '校准')
        self.assertTrue(calibrate.isChecked())

    def test_scrollbar_reveal_hides_whole_bar_without_changing_layout(self):
        self.window.show(); self.app.processEvents()
        controller = self.app._paperreader_hover_scrollbars
        self.window.chat.set_markdown('line\n\n'*100)
        self.app.processEvents()
        area = self.window.chat
        controller.register(area)
        bar = area.verticalScrollBar()
        width = area.viewport().width()
        controller.set_active(None)
        self.assertEqual(bar.graphicsEffect().opacity(), 0)
        controller.set_active(area)
        self.assertEqual(bar.graphicsEffect().opacity(), 1)
        controller.set_active(self.window.view)
        self.assertEqual(bar.graphicsEffect().opacity(), 0)
        self.assertEqual(area.viewport().width(), width)
        bar.setValue(bar.maximum())
        self.assertGreater(bar.value(), 0)
