from paperreader.ui.paper_list import PAPER_ID_ROLE, PAPER_MIME
from tests.ui.base import WindowTestCase
import json
from unittest.mock import patch
import fitz
from PySide6.QtWidgets import QPushButton
from paperreader.services.library import Library
from paperreader.ui.paper_list import PAPER_ID_ROLE, GROUP_ID_ROLE, PAPER_MIME, GROUP_MIME
from paperreader.ui.window import Window
from tests.qt_helpers import choose_message_button


class PaperLibraryTests(WindowTestCase):
    def test_library_search_and_group_rows(self):
        doc = fitz.open(); doc.new_page().insert_text((72, 72), 'Second paper')
        other = self.library.import_pdf(doc.tobytes(), 'Other study', 'https://arxiv.org/abs/1234.5678')
        doc.close()
        other['title'] = 'Other study'
        self.library.save(other)
        self.window.reload(self.paper['id'])
        self.assertEqual(self.window.list.count(), 3)
        self.assertEqual(self.window.list.item(0).data(GROUP_ID_ROLE), -1)

        with patch.object(self.library, 'list_metadata', wraps=self.library.list_metadata) as list_metadata:
            self.window.paper_search.setText('other')
            list_metadata.assert_not_called()
        self.assertEqual(self.window.list.count(), 2)
        self.assertEqual(self.window.papers[0]['id'], other['id'])
        self.window.paper_search.clear()
        self.assertEqual(self.window.list.count(), 3)

        group_id = self.library.create_group('重点论文')
        self.window.move_paper_to_group(other, group_id)
        self.assertEqual(self.window.list.count(), 4)
        self.assertEqual(self.window.list.item(0).data(GROUP_ID_ROLE), group_id)
        self.assertEqual(self.window.list.item(1).data(PAPER_ID_ROLE), other['id'])
        self.assertEqual(self.window.list.item(2).data(GROUP_ID_ROLE), -1)
        self.assertEqual(self.window.list.item(3).data(PAPER_ID_ROLE), self.paper['id'])
        self.window.open_paper(0)
        self.assertEqual(self.window.paper['id'], self.paper['id'])
        self.window.open_paper(1)
        self.assertEqual(self.window.paper['id'], other['id'])
        self.window.show(); self.app.processEvents()
        add_group = self.window.findChild(QPushButton, 'AddPaperGroup')
        self.assertEqual(self.window.paper_search.height(), add_group.height())
        self.assertEqual(self.window.paper_search.geometry().top(), add_group.geometry().top())
        self.assertFalse(self.errors)

    def test_ungrouped_header_exists_without_custom_groups_or_papers(self):
        self.assertEqual(self.library.list_groups(), [])
        self.assertEqual(self.window.list.item(0).data(GROUP_ID_ROLE), -1)
        self.assertEqual(self.window.list.item(1).data(PAPER_ID_ROLE), self.paper['id'])
        self.window.all_papers = []
        self.window.reload(None, refresh_metadata=False)
        self.assertEqual(self.window.list.count(), 1)
        self.assertEqual(self.window.list.item(0).data(GROUP_ID_ROLE), -1)

    def test_new_import_stays_ungrouped_and_duplicate_keeps_its_group(self):
        group_id = self.library.create_group('已整理')
        doc = fitz.open(); doc.new_page().insert_text((72, 72), 'New paper')
        data = doc.tobytes(); doc.close()
        imported = self.library.import_pdf(data, 'New paper')
        self.window.reload(imported['id'])
        metadata = {item['id']: item for item in self.library.list_metadata()}
        self.assertIsNone(metadata[imported['id']]['group_id'])
        self.assertEqual(self.window.list.item(1).data(GROUP_ID_ROLE), -1)
        self.assertGreaterEqual(self.window.row_for_paper(imported['id']), 2)
        self.library.set_group(imported['id'], group_id)
        self.library.import_pdf(data, 'New paper')
        metadata = {item['id']: item for item in self.library.list_metadata()}
        self.assertEqual(metadata[imported['id']]['group_id'], group_id)

    def test_delete_group_dialog_moves_papers_to_ungrouped(self):
        group_id = self.library.create_group('待整理')
        self.library.set_group(self.paper['id'], group_id)
        self.window.reload(self.paper['id'], reopen=False)

        with choose_message_button('仅删除分组'):
            self.window.delete_paper_group(self.library.list_groups()[0])
        self.assertEqual(self.library.list_groups(), [])
        self.assertIsNone(self.library.list_metadata()[0]['group_id'])
        self.assertTrue(self.library.pdf_path(self.paper).exists())
        self.assertEqual(self.window.paper['id'], self.paper['id'])
        self.assertFalse(self.errors)

    def test_click_group_header_collapses_and_expands_without_closing_paper(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        group_id = self.library.create_group('阅读计划')
        self.library.set_group(self.paper['id'], group_id)
        self.window.reload(self.paper['id'], reopen=False)
        self.window.show(); self.app.processEvents()
        self.assertEqual(self.window.list.count(), 3)

        def click_group():
            header = self.window.list.item(0)
            center = self.window.list.visualItemRect(header).center()
            QTest.mouseClick(self.window.list.viewport(), Qt.MouseButton.LeftButton, pos=center)
            self.app.processEvents()

        click_group()
        self.assertEqual(self.window.list.count(), 2)
        self.assertTrue(self.window.list.item(0).text().startswith('▸'))
        self.assertEqual(self.window.paper['id'], self.paper['id'])
        self.window.reload(self.paper['id'], reopen=False)
        self.assertEqual(self.window.list.count(), 2)
        self.window.paper_search.setText(self.window.paper['title'])
        self.assertEqual(self.window.list.count(), 2)
        self.window.paper_search.clear()
        self.assertEqual(self.window.list.count(), 2)
        click_group()
        self.assertEqual(self.window.list.count(), 3)
        self.assertTrue(self.window.list.item(0).text().startswith('▾'))
        self.assertEqual(self.window.paper['id'], self.paper['id'])

    def test_fixed_work_rail_controls_and_library_restore(self):
        from PySide6.QtWidgets import QLabel
        self.window.show(); self.app.processEvents()
        self.assertEqual(self.window.windowTitle(), 'PaperReader · 读起来不烧心')
        self.assertEqual(self.window.work_rail.width(), 48)
        controls = (self.window.library_rail_button, self.window.settings_rail_button)
        self.assertEqual([control.size().width() for control in controls], [38, 38])
        centers = [control.geometry().center() for control in controls]
        self.assertEqual(centers[0].x(), centers[1].x())
        self.assertGreater(self.window.splitter.sizes()[0], 0)
        self.assertTrue(self.window.library_rail_button.property('active'))
        self.assertIsNone(self.window.findChild(QLabel, 'LibraryRailHint'))
        self.assertIsNotNone(self.window.findChild(QLabel, 'BrandLabel'))
        self.assertIsNone(self.window.findChild(QPushButton, 'Brand'))
        self.assertIsNone(self.window.findChild(QLabel, 'BrandSlogan'))
        self.assertEqual(self.window.reader_paper_title.full_text, self.paper['title'])
        self.assertNotIn(self.paper['title'], [label.text() for label in self.window.top_bar.findChildren(QLabel)])
        long_title = 'An unusually long paper title ' * 12
        self.window.set_reader_title(long_title)
        self.app.processEvents()
        self.assertEqual(self.window.reader_paper_title.toolTip(), long_title)
        self.assertTrue(self.window.reader_paper_title.text().endswith('…'))

        expanded_sizes = self.window.splitter.sizes()
        self.window.library_rail_button.click(); self.app.processEvents()
        collapsed_sizes = self.window.splitter.sizes()
        self.assertEqual(self.window.splitter.sizes()[0], 0)
        self.assertTrue(self.window.work_rail.isVisible())
        self.assertFalse(self.window.library_rail_button.property('active'))
        self.window.library_rail_button.click(); self.app.processEvents()
        self.assertEqual(self.window.splitter.sizes(), expanded_sizes)
        self.assertTrue(self.window.library_rail_button.property('active'))
        self.window.library_rail_button.click(); self.app.processEvents()
        self.assertEqual(self.window.splitter.sizes(), collapsed_sizes)
        self.assertFalse(self.errors)

    def test_library_add_menu_has_three_actions_and_icons(self):
        from paperreader.ui.work_rail import menu_symbol_icon
        menu = self.window.library_add_menu
        self.assertEqual([action.text() for action in menu.actions()],
                         ['本地论文导入', '网页链接导入', '创建分组'])
        self.assertTrue(all(not menu_symbol_icon(action.data()).isNull()
                            for action in menu.actions()))

    def test_drag_papers_onto_group_and_back_to_ungrouped(self):
        from PySide6.QtCore import QMimeData, QPointF, Qt
        from PySide6.QtGui import QDragLeaveEvent, QDragMoveEvent, QDropEvent
        doc = fitz.open(); doc.new_page().insert_text((72, 72), 'Another paper')
        other = self.library.import_pdf(doc.tobytes(), 'Another paper'); doc.close()
        group_id = self.library.create_group('研究分组')
        self.window.reload(self.paper['id'], reopen=False)
        self.window.show(); self.app.processEvents()

        dragged = []
        class FakeDrag:
            def __init__(self, _source): pass
            def setMimeData(self, mime): self.mime = mime
            def setPixmap(self, pixmap): self.pixmap = pixmap
            def setHotSpot(self, point): self.hotspot = point
            def exec(self, action):
                dragged.append((bytes(self.mime.data(PAPER_MIME)), action, self.pixmap, self.hotspot))

        self.window.list.setCurrentRow(self.window.row_for_paper(self.paper['id']))
        with patch('paperreader.ui.paper_list.QDrag', FakeDrag):
            self.window.list.startDrag(Qt.DropAction.MoveAction)
        self.assertEqual(dragged[0][:2], (json.dumps([self.paper['id']]).encode('ascii'), Qt.DropAction.MoveAction))
        preview, hotspot = dragged[0][2:]
        self.assertFalse(preview.isNull())
        self.assertGreater(preview.width(), 0)
        self.assertGreater(preview.height(), 0)
        self.assertGreaterEqual(hotspot.x(), 0)
        self.assertGreaterEqual(hotspot.y(), 0)

        mime = QMimeData(); mime.setData(PAPER_MIME, json.dumps([self.paper['id']]).encode('ascii'))
        target = self.window.list.visualItemRect(self.window.list.item(0)).center()
        move = QDragMoveEvent(target, Qt.DropAction.MoveAction, mime,
                              Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        self.window.list.dragMoveEvent(move)
        self.assertTrue(move.isAccepted())
        self.assertEqual(self.window.list.drop_target_row, 0)
        self.window.list.dragLeaveEvent(QDragLeaveEvent())
        self.assertEqual(self.window.list.drop_target_row, -1)

        def drop(identifier, target_row):
            mime = QMimeData(); mime.setData(PAPER_MIME, json.dumps([identifier]).encode('ascii'))
            point = self.window.list.visualItemRect(self.window.list.item(target_row)).center()
            event = QDropEvent(QPointF(point), Qt.DropAction.MoveAction, mime,
                               Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            self.window.list.dropEvent(event)
            self.assertTrue(event.isAccepted())

        drop(self.paper['id'], 0)
        self.assertEqual(next(p for p in self.library.list_metadata() if p['id'] == self.paper['id'])['group_id'], group_id)
        self.assertEqual(self.window.list.item(1).data(PAPER_ID_ROLE), self.paper['id'])
        # Dropping on a paper also targets its containing group.
        drop(other['id'], 1)
        self.assertEqual(next(p for p in self.library.list_metadata() if p['id'] == other['id'])['group_id'], group_id)
        # The empty default group remains a drop target.
        default_row = next(i for i in range(self.window.list.count())
                           if self.window.list.item(i).data(GROUP_ID_ROLE) == -1)
        drop(self.paper['id'], default_row)
        self.assertIsNone(next(p for p in self.library.list_metadata() if p['id'] == self.paper['id'])['group_id'])
        self.window.collapsed_groups.add(group_id)
        self.window.reload(self.paper['id'], reopen=False)
        self.assertEqual(self.window.list.count(), 3)
        drop(self.paper['id'], 0)
        self.assertNotIn(group_id, self.window.collapsed_groups)
        self.assertGreaterEqual(self.window.row_for_paper(self.paper['id']), 0)
        self.assertFalse(self.errors)

    def test_drag_group_header_reorders_without_collapsing(self):
        from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt
        from PySide6.QtGui import QDragMoveEvent, QDropEvent, QMouseEvent
        from PySide6.QtTest import QTest
        ids = [self.library.create_group(name) for name in ('第一组', '第二组', '第三组')]
        self.window.reload(self.paper['id'], reopen=False)
        self.window.show(); self.app.processEvents()
        header = self.window.list.item(0)
        start = self.window.list.visualItemRect(header).center()
        dragged = []

        class FakeDrag:
            def __init__(self, _source): pass
            def setMimeData(self, mime): self.mime = mime
            def setPixmap(self, pixmap): self.pixmap = pixmap
            def setHotSpot(self, point): self.hotspot = point
            def exec(self, _action): dragged.append((bytes(self.mime.data(GROUP_MIME)), self.pixmap))

        with patch('paperreader.ui.paper_list.QDrag', FakeDrag):
            QTest.mousePress(self.window.list.viewport(), Qt.MouseButton.LeftButton, pos=start)
            moved = start + QPoint(0, self.app.startDragDistance() + 5)
            event = QMouseEvent(QEvent.Type.MouseMove, QPointF(moved),
                                QPointF(self.window.list.viewport().mapToGlobal(moved)),
                                Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
                                Qt.KeyboardModifier.NoModifier)
            self.window.list.mouseMoveEvent(event)
            QTest.mouseRelease(self.window.list.viewport(), Qt.MouseButton.LeftButton, pos=moved)
        self.assertEqual(dragged[0][0], str(ids[0]).encode('ascii'))
        self.assertFalse(dragged[0][1].isNull())
        self.assertFalse(self.window.collapsed_groups)

        mime = QMimeData(); mime.setData(GROUP_MIME, str(ids[0]).encode('ascii'))
        target_rect = self.window.list.visualItemRect(self.window.list.item(1))
        target = QPoint(target_rect.center().x(), target_rect.bottom() - 2)
        move = QDragMoveEvent(target, Qt.DropAction.MoveAction, mime,
                              Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        self.window.list.dragMoveEvent(move)
        self.assertTrue(move.isAccepted())
        self.assertEqual(self.window.list.drop_target_kind, 'group')
        self.assertTrue(self.window.list.drop_after)
        drop = QDropEvent(QPointF(target), Qt.DropAction.MoveAction, mime,
                          Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        self.window.list.dropEvent(drop)
        self.assertTrue(drop.isAccepted())
        self.assertEqual([group['id'] for group in self.library.list_groups()], [ids[1], ids[0], ids[2]])
        self.assertEqual(self.window.list.item(0).data(GROUP_ID_ROLE), ids[1])
        self.assertFalse(self.errors)

    def test_create_group_dialog_has_wider_input(self):
        from PySide6.QtWidgets import QInputDialog

        def check_width(dialog):
            self.assertGreaterEqual(dialog.minimumWidth(), 620)
            return 0

        with patch.object(QInputDialog, 'exec', check_width):
            self.window.create_paper_group()

    def test_delete_group_dialog_can_purge_current_paper(self):
        group_id = self.library.create_group('彻底清理')
        self.library.set_group(self.paper['id'], group_id)
        self.window.reload(self.paper['id'], reopen=False)

        with choose_message_button('删除分组及全部论文'):
            self.window.delete_paper_group(self.library.list_groups()[0])
        self.assertEqual(self.library.list_groups(), [])
        self.assertEqual(self.library.list_metadata(), [])
        self.assertFalse(self.library.pdf_path(self.paper).exists())
        self.assertIsNone(self.window.paper)
        self.assertFalse(self.errors)

    def test_title_double_click_opens_and_context_menu_renames_in_wide_dialog(self):
        from PySide6.QtWidgets import QInputDialog, QMenu
        item = self.window.list.currentItem()
        with patch('paperreader.ui.window.QInputDialog.getText') as old_dialog:
            self.window.list.itemDoubleClicked.emit(item)
            old_dialog.assert_not_called()
        self.assertEqual(self.window.paper['id'], self.paper['id'])
        self.window.notes.setPlainText('Keep notes'); self.window.save_notes()
        renamed = 'A longer renamed paper title'
        def edit(dialog):
            self.assertGreaterEqual(dialog.minimumWidth(), 760)
            self.assertEqual(dialog.textValue(), self.window.paper['title'])
            dialog.setTextValue(renamed)
            return 1
        from unittest.mock import MagicMock
        from PySide6.QtGui import QAction
        menu = MagicMock()
        rename = QAction('修改论文标题…', self.window)
        remove = QAction('移除论文…', self.window)
        menu.addAction.side_effect = [
            QAction('收藏论文', self.window), rename, QAction('导出学习内容', self.window),
            QAction('清除学习内容', self.window), remove,
        ]
        menu.exec.side_effect = lambda position: rename.trigger()
        self.window.show(); self.app.processEvents()
        with patch.object(QInputDialog, 'exec', edit), patch('paperreader.ui.window_parts.papers.QMenu', return_value=menu):
            self.window.paper_context_menu(self.window.list.visualItemRect(item).center())
        self.assertEqual(item.text(), renamed)
        saved = self.library.get(self.paper['id'])
        self.assertEqual(saved['title'], renamed)
        self.assertEqual(saved['notes'], 'Keep notes')

    def test_favorite_reorders_library_without_reopening_paper(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QToolButton

        doc = fitz.open()
        doc.new_page().insert_text((72, 72), 'Another paper')
        newer = self.library.import_pdf(doc.tobytes(), 'Newer paper')
        doc.close()
        identifier = self.paper['id']
        paper = self.library.get(identifier)
        paper['title'] = 'A long paper title that must not push the favorite button out of view ' * 5
        self.library.save(paper)
        self.window.show()
        self.window.reload(newer['id'])
        self.app.processEvents()
        self.assertEqual(self.window.papers[0]['id'], newer['id'])
        original_doc = self.window.doc
        view = self.window.list

        def click_star(identifier):
            self.app.processEvents()
            row = self.window.row_for_paper(identifier)
            button = view.itemWidget(view.item(row)).findChild(QToolButton, "PaperFavoriteButton")
            self.assertTrue(button.isVisible())
            self.assertTrue(view.viewport().rect().contains(button.mapTo(view.viewport(), button.rect().topLeft())))
            self.assertTrue(view.viewport().rect().contains(button.mapTo(view.viewport(), button.rect().bottomRight())))
            position = button.mapTo(view.viewport(), button.rect().center())
            self.assertIs(view.viewport().childAt(position), button)
            QTest.mouseClick(self.window.windowHandle(), Qt.MouseButton.LeftButton,
                             pos=button.mapTo(self.window, button.rect().center()))

        click_star(identifier)
        self.assertIs(self.window.doc, original_doc)
        self.assertEqual(view.currentRow(), self.window.row_for_paper(newer['id']))
        self.assertEqual(self.window.papers[0]['id'], identifier)
        self.assertTrue(self.window.papers[0]['favorite'])
        reopened = Library(self.library.root)
        try:
            self.assertTrue(reopened.list_metadata()[0]['favorite'])
        finally:
            reopened.db.close()
        for theme in ('naruto', 'cat'):
            self.assertTrue(self.window.change_theme(theme))
            self.app.processEvents()
            click_star(identifier)
            self.assertEqual(self.window.papers[0]['id'], newer['id'])
            self.assertFalse(self.window.papers[1]['favorite'])
            click_star(identifier)
            self.assertEqual(self.window.papers[0]['id'], identifier)
            self.assertIs(self.window.doc, original_doc)

    def test_paper_context_exports_selected_paper(self):
        from pathlib import Path
        from PySide6.QtGui import QAction
        from unittest.mock import MagicMock

        self.window.show()
        with fitz.open() as doc:
            doc.new_page().insert_text((72, 72), "Other paper")
            other = self.library.import_pdf(doc.tobytes(), "Other")
        other["notes"] = "右击论文的笔记"
        self.library.save(other)
        self.window.reload(self.paper["id"])
        self.window.notes.setPlainText("正在阅读的论文笔记")
        path = Path(self.temp.name) / "export.md"
        menu = MagicMock()
        actions = {}

        def add_action(icon, text):
            actions[text] = QAction(icon, text, self.window)
            return actions[text]

        menu.addAction.side_effect = add_action
        menu.exec.side_effect = lambda position: actions["导出学习内容"].trigger()
        row = self.window.row_for_paper(other["id"])
        position = self.window.list.visualItemRect(self.window.list.item(row)).center()
        with patch('paperreader.ui.window_parts.papers.QMenu', return_value=menu), patch(
            'paperreader.ui.window.QFileDialog.getSaveFileName', return_value=(str(path), "")
        ):
            self.window.paper_context_menu(position)
        move_icon = menu.addMenu.return_value.menuAction.return_value.setIcon.call_args.args[0]
        self.assertFalse(move_icon.isNull())
        self.assertFalse(move_icon.pixmap(16, 16).isNull())
        exported = path.read_text(encoding="utf-8")
        self.assertIn("右击论文的笔记", exported)
        self.assertNotIn("正在阅读的论文笔记", exported)
        self.assertEqual(self.window.paper["id"], self.paper["id"])

    def test_batch_pdf_import_partial_failure(self):
        from pathlib import Path
        source = Path(self.temp.name)/'source.pdf'
        doc = fitz.open(); doc.new_page().insert_text((72,72), 'Batch paper'); source.write_bytes(doc.tobytes()); doc.close()
        invalid = Path(self.temp.name)/'broken.pdf'; invalid.write_text('not PDF')
        with patch('paperreader.ui.window.QFileDialog.getOpenFileNames', return_value=([str(source), str(invalid)], '')):
            self.window.import_file()
        self.assertEqual(len(self.library.all()), 2)
        self.assertTrue(self.errors)

    def test_clear_learning_confirms_and_keeps_pdf_and_favorite(self):

        with fitz.open() as doc:
            doc.new_page().insert_text((72, 72), "First page")
            doc.new_page().insert_text((72, 72), "Second page")
            imported = self.library.import_pdf(doc.tobytes(), "Paper with reading progress")
        self.window.reload(imported["id"])
        paper = self.window.paper
        old_session = paper["active_session"]
        paper["summary"] = "旧概要"
        paper["analyses"] = {"deep": {"text": "旧精读"}}
        paper["notes"] = "旧笔记"
        paper["messages"].append({"role": "user", "content": "旧问题"})
        paper["marks"] = [{"page": 1, "text": "批注原文", "comment": "旧批注", "rects": [], "highlight": True}]
        self.window.reading_page_changed(1)
        self.assertEqual(paper["page"], 1)
        self.library.save(paper)
        self.library.set_favorite(paper["id"], True)
        self.window.notes.setPlainText("待保存的旧笔记")
        self.window.question.setPlainText("旧问题草稿")
        self.window.ask_about_analysis("旧引用")
        self.window.preview_mark(0)

        with choose_message_button('取消'):
            self.window.clear_paper_learning(paper)
        self.assertEqual(self.window.paper["summary"], "旧概要")
        self.assertEqual(self.window.notes.toPlainText(), "待保存的旧笔记")

        with choose_message_button('确认清除'):
            self.window.clear_paper_learning(paper)
        self.window.save_notes()
        saved = self.library.get(paper["id"])
        for field, value in (("summary", ""), ("analyses", {}), ("notes", ""), ("messages", [])):
            self.assertEqual(saved[field], value)
        self.assertEqual(len(saved["sessions"]), 1)
        self.assertNotEqual(saved["active_session"], old_session)
        self.assertEqual(saved["marks"], [])
        self.assertEqual(saved["page"], 0)
        self.assertEqual(self.window.page, 0)
        self.assertEqual(self.window.mark_preview.toPlainText(), "")
        self.assertEqual(self.window.marks.count(), 0)
        self.assertTrue(self.library.pdf_path(saved).exists())
        self.assertTrue(self.library.list_metadata()[0]["favorite"])
        self.assertEqual(self.window.question.toPlainText(), "")
        self.assertEqual(self.window.quote, "")
        self.assertEqual(self.window.question_navigation.items, [])

    def test_purge_current_paper_clears_ui_and_cannot_resurrect(self):
        from unittest.mock import MagicMock
        from PySide6.QtWidgets import QMessageBox
        paper = self.window.paper
        self.window.notes.setPlainText('pending note')
        dialog = MagicMock(); dialog.findChild.return_value = None
        from PySide6.QtWidgets import QPushButton
        cancel, hide, purge = QPushButton(), QPushButton(), QPushButton()
        dialog.addButton.side_effect = [cancel, hide, purge]
        dialog.clickedButton.return_value = purge
        with patch('paperreader.ui.window_parts.papers.QMessageBox', dialog_factory := MagicMock(return_value=dialog)):
            dialog_factory.ButtonRole = QMessageBox.ButtonRole
            self.window.remove_paper(paper)
        self.assertIsNone(self.window.paper)
        self.assertEqual(self.library.all(include_removed=True), [])
        self.assertFalse(self.library.pdf_path(paper).exists())
        self.window.save_notes(); self.window.persist()
        self.assertEqual(self.library.all(include_removed=True), [])

    def test_startup_only_loads_metadata_then_selected_paper(self):
        self.window.close()
        with patch.object(self.library, 'all', side_effect=AssertionError('Must not load all')), \
             patch.object(self.library, 'get', wraps=self.library.get) as get_record:
            window = Window(library=self.library)
            self.assertEqual(window.list.count(), 2)
            self.assertEqual(window.list.item(0).data(GROUP_ID_ROLE), -1)
            self.assertIsNone(window.paper)
            self.assertIsNone(window.doc)
            get_record.assert_not_called()
            window.list.setCurrentRow(window.row_for_paper(self.paper['id']))
            get_record.assert_called_once_with(self.paper['id'])
            self.assertIsNotNone(window.doc)
            window.close()

    def test_ctrl_and_shift_select_multiple_papers_for_one_drag(self):
        from PySide6.QtCore import QMimeData, QPointF, Qt
        from PySide6.QtGui import QDropEvent
        from PySide6.QtTest import QTest
        papers = [self.paper]
        for title in ('Second paper', 'Third paper'):
            doc = fitz.open(); doc.new_page().insert_text((72, 72), title)
            papers.append(self.library.import_pdf(doc.tobytes(), title)); doc.close()
        group_id = self.library.create_group('批量整理')
        self.window.reload(self.paper['id'], reopen=False)
        self.window.show(); self.app.processEvents()

        def click(paper, modifier=Qt.KeyboardModifier.NoModifier):
            row = self.window.row_for_paper(paper['id'])
            point = self.window.list.visualItemRect(self.window.list.item(row)).center()
            QTest.mouseClick(self.window.list.viewport(), Qt.MouseButton.LeftButton, modifier, pos=point)
            self.app.processEvents()

        def selected_ids():
            return {item.data(PAPER_ID_ROLE) for item in self.window.list.selectedItems()}

        click(papers[0])
        click(papers[2], Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(selected_ids(), {papers[0]['id'], papers[2]['id']})
        self.assertEqual(self.window.paper['id'], papers[0]['id'])
        with patch('paperreader.ui.paper_list.MACOS', True):
            click(papers[1], Qt.KeyboardModifier.MetaModifier)
            self.assertEqual(selected_ids(), {paper['id'] for paper in papers})
            click(papers[1], Qt.KeyboardModifier.MetaModifier)
            self.assertEqual(selected_ids(), {papers[0]['id'], papers[2]['id']})
        self.assertEqual(self.window.paper['id'], papers[0]['id'])

        click(papers[0])
        click(papers[2], Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(selected_ids(), {paper['id'] for paper in papers})
        self.assertEqual(self.window.paper['id'], papers[0]['id'])

        dragged = []
        class FakeDrag:
            def __init__(self, _source): pass
            def setMimeData(self, mime): self.mime = mime
            def setPixmap(self, pixmap): self.pixmap = pixmap
            def setHotSpot(self, point): self.hotspot = point
            def exec(self, _action): dragged.append((json.loads(bytes(self.mime.data(PAPER_MIME))), self.pixmap))

        drag_row = self.window.row_for_paper(papers[2]['id'])
        drag_point = self.window.list.visualItemRect(self.window.list.item(drag_row)).center()
        QTest.mousePress(self.window.list.viewport(), Qt.MouseButton.LeftButton, pos=drag_point)
        self.assertEqual(selected_ids(), {paper['id'] for paper in papers})
        self.assertEqual(self.window.paper['id'], papers[0]['id'])
        with patch('paperreader.ui.paper_list.QDrag', FakeDrag):
            self.window.list.startDrag(Qt.DropAction.MoveAction)
        QTest.mouseRelease(self.window.list.viewport(), Qt.MouseButton.LeftButton, pos=drag_point)
        self.assertEqual(set(dragged[0][0]), {paper['id'] for paper in papers})
        self.assertFalse(dragged[0][1].isNull())

        mime = QMimeData()
        mime.setData(PAPER_MIME, json.dumps([paper['id'] for paper in papers]).encode('ascii'))
        target = self.window.list.visualItemRect(self.window.list.item(0)).center()
        event = QDropEvent(QPointF(target), Qt.DropAction.MoveAction, mime,
                           Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        self.window.list.dropEvent(event)
        self.assertTrue(event.isAccepted())
        self.assertEqual({paper['group_id'] for paper in self.library.list_metadata()}, {group_id})
        self.assertFalse(self.errors)
