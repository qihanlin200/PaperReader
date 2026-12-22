"""Acceptance checks for the compact, vertically scrolling skill page."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QLabel, QPushButton

from paperreader.research_agent import domain_registry
from paperreader.services.library import Library
from paperreader.ui.window import Window


class SkillLibraryLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.root_patch = patch.object(domain_registry, "USER_DOMAIN_ROOT", self.root / "skills")
        self.root_patch.start()
        self.library = Library(self.root / "library")
        self.lib_patch = patch("paperreader.ui.window.Library", return_value=self.library)
        self.key_patch = patch("paperreader.ui.window.keyring.get_password", return_value="test")
        self.lib_patch.start(); self.key_patch.start()
        self.window = Window()
        self.window.toggle_skills()
        self.widget = self.window.skill_library
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.lib_patch.stop(); self.key_patch.stop()
        self.library.db.close()
        self.root_patch.stop()
        self.temporary.cleanup()

    def test_heading_is_one_line_and_editors_are_taller(self):
        title = self.widget.findChild(QLabel, "SkillLibraryTitle")
        subtitle = self.widget.findChild(QLabel, "SkillLibraryMuted")
        separator = self.widget.findChild(QLabel, "SkillLibrarySeparator")
        self.assertEqual(separator.text(), "|")
        controls = (title, separator, subtitle, self.widget.import_button,
                    self.widget.new_button)
        midlines = [control.mapTo(self.widget, control.rect().center()).y()
                    for control in controls]
        self.assertLessEqual(max(midlines) - min(midlines), 6)
        self.assertGreaterEqual(self.widget.workflow.height(), 120)
        self.assertGreaterEqual(self.widget.tabs.minimumHeight(), 260)

    def test_system_card_can_inspect_and_export_original_definition(self):
        p = self.widget
        self.window.resize(1050, 560)
        p.reload(preferred=("entry", "answer_layout"))
        self.app.processEvents()

        def click(title):
            next(b for b in p.panel.findChildren(QPushButton) if b.isVisible() and b.text() == title).click()
            self.app.processEvents()

        click("展开指令")
        texts = [w.text() for w in p.panel.findChildren(QLabel) if w.isVisible()]
        for key in ("source", "output", "prompt"):
            self.assertIn(p.current_data["spec"][key], texts)
        scroll = p.panel_box.itemAt(0).widget().verticalScrollBar()
        self.assertGreater(scroll.maximum(), 0)
        scroll.setValue(scroll.maximum())
        p.catalog.setCurrentRow(p.catalog.count() - 4)
        self.app.processEvents()
        self.assertEqual(p.panel_box.itemAt(0).widget().verticalScrollBar().value(), 0)
        self.assertNotIn("技能文件", [b.text() for b in p.panel.findChildren(QPushButton)])
        self.assertIn(p.current_data["spec"]["prompt"], p.current_files()[1]["SKILL.md"].decode())
        target = self.root / "definition.zip"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            click("导出")
        self.assertTrue(target.is_file())

    def test_medicine_switch_preserves_scrollbar_row_and_selection(self):
        p = self.widget
        self.window.resize(1050, 660)
        p.reload(preferred=("entry", "answer_layout"))
        self.app.processEvents()
        catalog = p.catalog
        next(b for b in p.panel.findChildren(QPushButton) if b.isVisible() and b.text() == "展开指令").click()
        self.app.processEvents()
        detail = p.panel_box.itemAt(0).widget()
        detail.verticalScrollBar().setValue(detail.verticalScrollBar().maximum())
        detail_offset = detail.verticalScrollBar().value()
        self.assertGreater(detail_offset, 0)
        item = next(catalog.item(i) for i in range(catalog.count())
                    if catalog.item(i).data(Qt.ItemDataRole.UserRole) == ("domain", "medicine"))
        catalog.scrollToItem(item, catalog.ScrollHint.PositionAtCenter)
        self.app.processEvents()
        bar = catalog.verticalScrollBar()
        self.assertGreater(bar.value(), 0)
        selected, offset = p.current_key, bar.value()
        y = catalog.visualItemRect(item).y()
        switch = catalog.itemWidget(item).toggle
        for checked in (False, True):
            QTest.mouseClick(switch, Qt.MouseButton.LeftButton)
            self.app.processEvents()
            self.assertEqual(switch.isChecked(), checked)
            self.assertEqual(p.options(p.items["medicine"])["enabled"], checked)
            self.assertEqual(p.current_key, selected)
            self.assertIs(p.panel_box.itemAt(0).widget(), detail)
            self.assertEqual(detail.verticalScrollBar().value(), detail_offset)
            self.assertEqual(bar.value(), offset)
            self.assertEqual(catalog.visualItemRect(item).y(), y)
            self.assertTrue(bar.isVisible())
            self.assertIsNone(bar.graphicsEffect())

    def test_short_window_scroll_reaches_bottom_and_shrinks_after_fold(self):
        self.window.resize(1050, 560)
        self.widget.reload(preferred=("domain", "game"))
        self.widget.edit_current()
        self.app.processEvents()
        scroll = self.widget.detail_scroll.verticalScrollBar()
        self.assertGreater(scroll.maximum(), 0)
        before = scroll.maximum()
        scroll.setValue(before)
        self.app.processEvents()
        tab_bottom = self.widget.tabs.mapTo(self.widget.detail_scroll.viewport(),
                                            QPoint(0, self.widget.tabs.height())).y()
        self.assertLessEqual(tab_bottom, self.widget.detail_scroll.viewport().height() + 4)
        self.widget.toggle_domain_content()
        self.app.processEvents()
        self.assertLess(scroll.maximum(), before)


if __name__ == "__main__":
    unittest.main()
