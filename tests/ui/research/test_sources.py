"""Removing a research source only unlinks it from the current topic."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fitz
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton
from lumileaf.services.library import Library
from lumileaf.ui.window import Window


class ResearchSourceRemoveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_right_click_unlinks_text_and_pdf_without_deleting_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            text_file = root / "notes.md"
            text_file.write_text("local source text", encoding="utf-8")
            pdf_file = root / "paper.pdf"
            with fitz.open() as doc:
                doc.new_page().insert_text((72, 72), "Paper source")
                pdf_file.write_bytes(doc.tobytes())
            library = Library(directory)
            window = Window(library=library)
            try:
                window.show()
                window.toggle_research()
                workspace = window.research_workspace
                space = {"id": "topic-1", "name": "研究课题", "sources": [], "runs": []}
                workspace.spaces.append(space)
                workspace.add_space_item(space["name"])
                workspace.space_list.setCurrentRow(0)
                with patch("lumileaf.ui.research.QFileDialog.getOpenFileNames",
                           return_value=([str(text_file), str(pdf_file)], "")):
                    workspace.import_local()
                self.app.processEvents()
                self.assertEqual(workspace.sources.count(), 2)
                text_source = next(item for item in space["sources"] if item["kind"] == "text")
                paper_source = next(item for item in space["sources"] if item["kind"] == "paper")
                pdf_copy = library.pdf_path(paper_source)
                self.assertTrue(pdf_copy.exists())
                row = next(i for i, item in enumerate(space["sources"])
                           if item["id"] == text_source["id"])
                self.assertEqual(workspace.sources.contextMenuPolicy().name, "CustomContextMenu")
                workspace.preview_source(workspace.sources.item(row))
                self.assertEqual(workspace.previewed_source_id, text_source["id"])
                menu = workspace.build_source_menu(workspace.sources.item(row))
                self.assertEqual([action.text() for action in menu.actions()], ["从知识库移出"])
                QTimer.singleShot(0, lambda: self.app.activeModalWidget().accept())
                menu.actions()[0].trigger()
                menu.deleteLater()
                self.assertIsNone(workspace.previewed_source_id)
                self.assertEqual(workspace.sources.count(), 1)
                self.assertEqual(space["sources"][0]["id"], paper_source["id"])
                self.assertTrue(text_file.exists())
                self.assertNotIn(text_source["id"],
                                 [item["id"] for item in json.loads(workspace.path.read_text())[0]["sources"]])
                self.assertTrue(workspace.remove_source(0))
                self.assertEqual(space["sources"], [])
                self.assertTrue(pdf_file.exists())
                self.assertTrue(pdf_copy.exists())
                self.assertEqual(len(library.list_metadata()), 1)
                self.assertEqual(json.loads(workspace.path.read_text())[0]["sources"], [])
            finally:
                window.close()
                library.db.close()

    def test_picker_filters_preview_and_confirmed_row_removal(self):
        with tempfile.TemporaryDirectory() as directory:
            library = Library(directory)
            self.addCleanup(library.db.close)
            with fitz.open() as doc:
                doc.new_page()
                paper = library.import_pdf(doc.tobytes(), "Sample Paper")
            window = Window(library=library)
            self.addCleanup(window.close)
            window.show()
            window.toggle_research()
            w = window.research_workspace
            w.work_tabs.setCurrentIndex(4)
            self.assertTrue(w.knowledge.create_topic.isVisible())
            with patch.object(w, "ask_topic_name", return_value="课题"):
                w.knowledge.create_topic.click()
            picked = []

            def choose():
                dialog = self.app.activeModalWidget()
                picked.append(dialog.confirm.isEnabled())
                dialog.choices[0][0].click()
                dialog.search.setText("no match")
                picked.append(dialog.empty.isVisible())
                dialog.search.clear()
                picked.append(dialog.confirm.isEnabled())
                dialog.confirm.click()

            QTimer.singleShot(0, choose)
            w.knowledge.from_library.click()
            self.assertEqual(picked, [False, True, True])
            self.assertEqual(w.selected()["sources"][0]["id"], paper["id"])
            note = Path(directory) / "记录.md"
            note.write_text("记录内容", encoding="utf-8")
            with patch("lumileaf.ui.research.QFileDialog.getOpenFileNames",
                       return_value=([str(note), str(note)], "")):
                w.knowledge.from_local.click()
            self.assertEqual(w.sources.count(), 2)
            self.assertIn("跳过 1 份", window.statusBar().currentMessage())
            w.knowledge.kind.setCurrentIndex(1)
            self.assertTrue(w.sources.item(1).isHidden())
            w.knowledge.search.setText("记录")
            self.assertTrue(w.knowledge.clear.isVisible())
            w.knowledge.clear.click()
            w.knowledge.search.setText("记录")
            self.assertTrue(w.sources.item(0).isHidden())
            self.app.processEvents()
            row = w.sources.itemWidget(w.sources.item(1))
            QTest.mouseClick(row.open, Qt.MouseButton.LeftButton)
            self.assertEqual(w.previewed_source_id, w.selected()["sources"][1]["id"])
            QTimer.singleShot(0, lambda: QTest.keyClick(self.app.activeModalWidget(), Qt.Key.Key_Return))
            row.remove.click()
            self.assertEqual(w.sources.count(), 2)
            def confirm():
                dialog = self.app.activeModalWidget()
                dialog.findChild(QPushButton, "KnowledgeConfirm").click()

            QTimer.singleShot(0, confirm)
            row.remove.click()
            self.assertEqual(w.sources.count(), 1)
            self.assertIsNone(w.previewed_source_id)
            self.assertEqual(w.selected()["sources"][0]["id"], paper["id"])
            self.assertTrue(note.exists())
            w.knowledge.clear.click()
            self.app.processEvents()
            with patch.object(window, "open_research_paper") as read:
                w.sources.itemWidget(w.sources.item(0)).open.click()
                read.assert_called_once_with(paper["id"])

    def test_save_failure_restores_source(self):
        with tempfile.TemporaryDirectory() as directory:
            library = Library(directory)
            window = Window(library=library)
            try:
                window.toggle_research()
                workspace = window.research_workspace
                source = {"kind": "text", "id": "note", "title": "note.txt", "text": "hello"}
                space = {"id": "topic-1", "name": "研究课题", "sources": [source], "runs": []}
                workspace.spaces.append(space)
                workspace.add_space_item(space["name"])
                workspace.space_list.setCurrentRow(0)
                workspace.work_tabs.setCurrentIndex(4)
                workspace.active = (space, None, None)
                workspace.render_chat()
                self.assertFalse(workspace.sources.itemWidget(workspace.sources.item(0)).remove.isEnabled())
                menu = workspace.build_source_menu(workspace.sources.item(0))
                self.assertFalse(menu.actions()[0].isEnabled())
                self.assertFalse(workspace.remove_source(0))
                menu.deleteLater()
                workspace.active = None
                with patch.object(workspace, "save", return_value=False):
                    self.assertFalse(workspace.remove_source(0))
                self.assertEqual(space["sources"], [source])
                self.assertEqual(workspace.sources.count(), 1)
            finally:
                window.close()
                library.db.close()


if __name__ == "__main__":
    unittest.main()
