"""Acceptance checks for staged edits and the skill-library navigation."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton

from lumileaf.research_agent import domain_registry
from lumileaf.services.library import Library
from lumileaf.ui.capability_widgets import Header
from lumileaf.ui.window import Window
from lumileaf.ui.work_rail import draw_symbol


class SkillLibraryInteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.root_patch = patch.object(domain_registry, "USER_DOMAIN_ROOT", self.root / "skills")
        self.root_patch.start()
        self.library = Library(self.root / "library")
        self.lib_patch = patch("lumileaf.ui.window.Library", return_value=self.library)
        self.key_patch = patch("lumileaf.ui.window.keyring.get_password", return_value="test")
        self.lib_patch.start()
        self.key_patch.start()
        self.window = Window()
        self.window.toggle_skills()
        self.widget = self.window.skill_library
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.lib_patch.stop()
        self.key_patch.stop()
        self.library.db.close()
        self.root_patch.stop()
        self.temporary.cleanup()

    def test_domain_cards_show_actual_instructions_and_return_after_edit(self):
        p = self.widget

        def button(title):
            return next(b for b in p.panel.findChildren(QPushButton) if b.isVisible() and b.text() == title)

        def texts():
            return [line.text() for line in p.panel.findChildren(QLabel) if line.isVisible()]

        icons = set()
        for key in ("architecture", "computer_science", "medicine", "game"):
            p.reload(preferred=("domain", key))
            self.app.processEvents()
            icons.add(p.items[key].icon)
            self.assertIs(p.pages.currentWidget(), p.panel)
            self.assertTrue(any(h.isVisible() for h in p.panel.findChildren(Header)))
            self.assertIn(p.items[key].name, texts())
            self.assertIn(p.current_data["manifest"]["when"], texts())
            self.assertFalse(p.domain_fields.isVisible())
            button("展开指令").click()
            for instruction in p.current_data["instructions"].values():
                self.assertIn(instruction, texts())
            button("收起指令").click()
        self.assertEqual(len(icons), 4)
        button("编辑").click()
        self.assertTrue(p.domain_fields.isVisible())
        p.stage_edits["plan"].setPlainText("核实平台和游戏版本。再比较策略。")
        p.save_button.click()
        self.app.processEvents()
        self.assertIs(p.pages.currentWidget(), p.panel)
        self.assertIn("核实平台和游戏版本", texts())
        button("展开指令").click()
        self.assertIn("核实平台和游戏版本。再比较策略。", texts())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            button("停用").click()
        self.app.processEvents()
        self.assertFalse(p.options(p.items["game"])["enabled"])
        self.assertTrue(any(text.startswith("●  已停用 · 待恢复") and "领域技能" in text for text in texts()))
        self.assertIn("执行步骤", texts())
        self.assertIn("05", texts())
        button("恢复").click()
        self.assertEqual(p.current_key, ("domain", "game"))

    def test_existing_skill_only_takes_effect_after_save(self):
        self.widget.reload(preferred=("domain", "game"))
        before = domain_registry.load_domain_skill("game").description
        self.assertFalse(self.widget.save_button.isVisible())
        self.assertFalse(self.widget.save_button.isEnabled())

        self.widget.edit_current()
        self.assertTrue(self.widget.save_button.isVisible())
        self.widget.description.setPlainText("待保存的游戏研究规则")
        self.assertEqual(domain_registry.load_domain_skill("game").description, before)
        self.assertTrue(self.widget.save_button.isEnabled())
        self.widget.save_button.click()

        self.assertEqual(domain_registry.load_domain_skill("game").description,
                         "待保存的游戏研究规则")
        self.assertIn("已保存", self.window.statusBar().currentMessage())
        self.assertFalse(self.widget.save_button.isEnabled())

    def test_cancel_keeps_runtime_skill_unchanged(self):
        self.widget.reload(preferred=("domain", "medicine"))
        before = domain_registry.load_domain_skill("medicine").description
        self.widget.edit_current()
        self.widget.description.setPlainText("不会生效")
        self.widget.cancel_edit()
        self.assertEqual(domain_registry.load_domain_skill("medicine").description, before)

    def test_leaving_with_unsaved_changes_can_be_cancelled_or_discarded(self):
        self.widget.reload(preferred=("domain", "game"))
        original = domain_registry.load_domain_skill("game").description
        self.widget.edit_current()
        self.widget.description.setPlainText("尚未保存")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
            self.assertIsNone(self.window.settings())
            self.assertFalse(self.window.show_reader())
        self.assertIs(self.window.workspace_stack.currentWidget(), self.widget)
        self.assertEqual(domain_registry.load_domain_skill("game").description, original)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Discard):
            self.assertTrue(self.window.show_reader())
        self.assertIs(self.window.workspace_stack.currentWidget(), self.window.splitter)
        self.assertEqual(domain_registry.load_domain_skill("game").description, original)

    def test_system_skills_are_unique_bottom_cards_with_locked_switches(self):
        p = self.widget
        expected = ["literature_compare", "library_qa", "research_card", "answer_layout", "mindmap"]

        def keys():
            return [p.catalog.item(i).data(Qt.ItemDataRole.UserRole)[1] for i in range(p.catalog.count())]

        self.assertEqual(keys()[-len(expected):], expected)
        self.assertEqual(len(keys()), len(set(keys())))
        self.assertEqual(len(keys()), 20)
        for row, key in enumerate(expected, start=p.catalog.count() - len(expected)):
            p.catalog.setCurrentRow(row)
            self.app.processEvents()
            switch = p.catalog.itemWidget(p.catalog.item(row)).toggle
            self.assertTrue(switch.isChecked())
            self.assertFalse(switch.isEnabled())
            switch.click()
            self.assertTrue(switch.isChecked())
            self.assertIs(p.pages.currentWidget(), p.panel)
            self.assertEqual(p.current_data["id"], key)
            self.assertTrue(any(h.isVisible() for h in p.panel.findChildren(Header)))
        p.filters.setCurrentIndex(1)
        self.assertEqual(keys()[-len(expected):], expected)
        p.filters.setCurrentIndex(2)
        self.assertFalse(set(keys()).intersection(expected))
        p.filters.setCurrentIndex(0)
        p.search.setText("research_card")
        self.assertEqual(keys(), ["research_card"])
        p.search.clear()
        self.assertEqual(keys()[-len(expected):], expected)

    def test_domain_editor_can_collapse_and_expand(self):
        self.widget.reload(preferred=("domain", "game"))
        self.assertFalse(self.widget.domain_fields.isVisible())
        self.widget.edit_current()
        self.assertTrue(self.widget.domain_fields.isVisible())
        self.widget.toggle_domain_content()
        self.assertFalse(self.widget.domain_fields.isVisible())
        self.widget.toggle_domain_content()
        self.assertTrue(self.widget.domain_fields.isVisible())
        self.widget.toggle_stages()
        self.assertFalse(self.widget.tabs.isVisible())
        self.widget.toggle_stages()
        self.assertTrue(self.widget.tabs.isVisible())
        self.widget.cancel_edit()

    def test_naruto_rail_art_is_distinct_and_theme_recolors_catalog(self):
        self.widget.reload(preferred=("domain", "game"))
        domain_item = next(self.widget.catalog.item(index)
                           for index in range(self.widget.catalog.count())
                           if self.widget.catalog.item(index).data(Qt.ItemDataRole.UserRole)
                           == ("domain", "game"))
        dark_color = domain_item.background().color().name()
        self.assertTrue(self.window.change_theme("naruto"))
        domain_item = next(self.widget.catalog.item(index)
                           for index in range(self.widget.catalog.count())
                           if self.widget.catalog.item(index).data(Qt.ItemDataRole.UserRole)
                           == ("domain", "game"))
        self.assertNotEqual(domain_item.background().color().name(), dark_color)

        artwork = []
        for symbol in ("library", "research", "skills", "settings"):
            canvas = QPixmap(26, 26)
            canvas.fill(Qt.GlobalColor.transparent)
            painter = QPainter(canvas)
            draw_symbol(painter, symbol, QColor("#eca16e"))
            painter.end()
            data = QByteArray()
            buffer = QBuffer(data)
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            canvas.save(buffer, "PNG")
            artwork.append(bytes(data))
        self.assertEqual(len(set(artwork)), 4)


if __name__ == "__main__":
    unittest.main()
