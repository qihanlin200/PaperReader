from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QLineEdit, QListWidget, QPushButton

from lumileaf.research_agent import capabilities as cap
from tests.test_codex_skills import write_skill
from tests.ui.base import WindowTestCase


class ConnectorTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.source = Path(self.temp.name) / "codex" / "skills"
        self.folder = write_skill(self.source, "compare-results")
        default = patch("lumileaf.research_agent.codex_skills.default_folder", return_value=self.source)
        default.start()
        self.addCleanup(default.stop)
        self.window.show()
        self.panel = self.window.settings()
        self.panel.findChild(QListWidget, "SettingsNavigation").setCurrentRow(3)
        self.app.processEvents()

    def click(self, text):
        next(button for button in self.panel.findChildren(QPushButton)
             if button.text() == text and button.isVisible()).click()
        self.app.processEvents()

    def test_connect_enable_read_and_disconnect(self):
        self.assertTrue(self.window.skill_row.isHidden())
        self.click("连接")
        self.click("管理技能")
        library = self.window.skill_library
        self.assertEqual(library.catalog.count(), 1)
        self.assertEqual(library.search.text(), "Codex")
        item = library.items[library.current_key[1]]
        self.assertEqual(item.source, "Codex")
        self.assertFalse(library.options(item)["enabled"])
        library.search.setText("compare-results")
        self.assertEqual(library.catalog.count(), 1)
        library.catalog.itemWidget(library.catalog.item(0)).toggle.click()
        self.window.toggle_skills()
        picker = self.window.reading_skill
        self.assertTrue(picker.isVisible())
        self.assertEqual(picker.currentData(), "")
        picker.setCurrentIndex(picker.findData(item.id))
        calls = []

        def model(config, key, messages, **kwargs):
            calls.append(messages)
            kwargs["on_chunk"]("回答")
            return "回答"

        with patch("lumileaf.ui.window.complete", side_effect=model):
            for mode in ("quick", "full", "deep"):
                before = len(calls)
                self.window.analyze(mode=mode)
                self.wait()
                self.assertGreater(len(calls), before)
            self.window.ask(question="说明数据来源")
            self.wait()
            for call in calls:
                self.assertNotIn("逐项核对基线差异", call[0]["content"])
                self.assertIn("逐项核对基线差异", call[-1]["content"])
            self.assertNotIn("逐项核对基线差异", str(self.window.paper["messages"]))
            self.window.settings()
            write_skill(self.source, "added")
            self.click("刷新")
            self.assertEqual(sum(a.source == "Codex" for a in library.items.values()), 2)
            self.click("断开连接")
            self.panel.back.click()
            self.assertTrue(self.window.skill_row.isHidden())
            self.assertNotIn(item.id, library.items)
            self.assertNotIn(item.id, str(cap.load_profiles(self.library.root)))
            self.assertTrue((self.folder / "SKILL.md").is_file())
            self.window.ask(question="再解释一下")
            self.wait()
            self.assertNotIn("逐项核对基线差异", str(calls[-1]))
        self.assertFalse(self.errors)

    def test_invalid_then_custom_folder(self):
        custom = Path(self.temp.name) / "empty"
        custom.mkdir()
        with patch("lumileaf.ui.connectors.QFileDialog.getExistingDirectory", return_value=str(custom)):
            self.click("选择目录")
        self.assertEqual(self.panel.findChild(QLineEdit, "CodexSkillsPath").text(), str(custom))
        self.click("连接")
        self.assertNotIn("codex_skills", cap.load_profiles(self.library.root))
        write_skill(custom, "custom")
        self.click("连接")
        self.assertEqual(cap.load_profiles(self.library.root)["codex_skills"], str(custom))

    def test_reverse_bridge_has_independent_lifecycle(self):
        import os
        from lumileaf.services import codex_bridge

        with patch.dict(os.environ, CODEX_HOME=str(self.source.parent)):
            self.panel.refresh_connectors()
            self.click("安装到 Codex")
            self.assertEqual(codex_bridge.status(), "installed")
            self.click("连接")
            self.assertEqual(len(cap.connected_skills(cap.load_profiles(self.library.root))), 1)
            self.click("移除技能")
            self.assertEqual(codex_bridge.status(), "absent")
            self.assertTrue((self.folder / "SKILL.md").exists())
            self.assertEqual(cap.load_profiles(self.library.root)["codex_skills"], str(self.source))
