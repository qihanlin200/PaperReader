from tests.ui.base import WindowTestCase
import os
import json
from unittest.mock import patch
from PySide6.QtWidgets import QPushButton
from lumileaf.services.identity import KEYRING_SERVICE
from lumileaf.ui.window import Window


class SettingsPageTests(WindowTestCase):
    def test_model_popup_adapts_to_long_names_and_a_shorter_list(self):
        from PySide6.QtCore import QSignalBlocker

        self.window.show()
        self.app.processEvents()
        picker = self.window.model_selector
        picker.setFixedWidth(120)
        with QSignalBlocker(picker):
            for count in (15, 2):
                picker.clear()
                picker.addItems([f"研究工作台的备用模型 {i}" for i in range(count)])
                picker.setCurrentIndex(count - 1)
                picker.showPopup()
                self.app.processEvents()
                view = picker.view()
                try:
                    last = view.visualRect(picker.model().index(count - 1, 0))
                    self.assertTrue(view.viewport().rect().contains(last))
                    self.assertEqual(view.verticalScrollBar().maximum() > 0, count > 10)
                    if count == 2:
                        self.assertLess(view.viewport().height(), 3 * last.height())
                finally:
                    picker.hidePopup()

    def test_model_switch_persistence_and_inset_controls(self):
        from lumileaf.services.profiles import new_profile
        self.window.show(); self.app.processEvents()
        second = new_profile(); second.update(name='备用服务', model='second-model')
        self.window.profile_config['profiles'].append(second); self.window.refresh_models()
        self.window.model_selector.setCurrentIndex(1)
        self.assertEqual(self.window.config['model'], 'second-model')
        self.assertEqual(self.library.config()['active_id'], second['id'])
        self.assertIs(self.window.send_button.parent(), self.window.question.footer)
        self.assertIs(self.window.model_selector.parent(), self.window.question.footer)
        self.assertGreaterEqual(self.window.question.footer.y(), 0)

    def test_settings_rail_opens_current_sections(self):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QPixmap
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QListWidget, QStackedWidget
        from lumileaf.ui.settings import ThemeChoice
        from lumileaf.services.themes import THEMES

        self.window.show()
        QTest.mouseClick(self.window.settings_rail_button, Qt.MouseButton.LeftButton)
        panel = self.window.settings_page
        self.assertIs(panel, self.window.workspace_stack.currentWidget())
        self.assertIs(panel.window(), self.window)
        self.assertTrue(panel.isVisible())
        self.assertTrue(self.window.settings_rail_button.property("active"))
        navigation = panel.findChild(QListWidget, "SettingsNavigation")
        self.assertEqual([navigation.item(i).text() for i in range(navigation.count())],
                         ["常规设置", "模型设置", "搜索 API", "连接器"])
        choices = panel.findChild(QStackedWidget).widget(0).findChildren(ThemeChoice)
        self.assertEqual({b.property("theme") for b in choices}, set(THEMES))
        self.assertEqual([b.property("theme") for b in choices if b.isChecked()], ["dark"])
        self.assertTrue(all(not b.art.isNull() for b in choices))
        dark = THEMES["dark"]
        sky = next(b for b in choices if b.property("theme") == "dark")
        self.assertNotEqual(dark.preview, dark.workspace_background)
        self.assertEqual(sky.art.toImage(), QPixmap(str(dark.preview)).toImage())
        QTest.mouseClick(self.window.settings_rail_button, Qt.MouseButton.LeftButton)
        self.assertIs(self.window.settings_page, panel)
        panel.back.click()
        self.assertIs(self.window.workspace_stack.currentWidget(), self.window.splitter)
        self.assertFalse(self.window.settings_rail_button.property("active"))
        self.window.toggle_skills()
        self.assertEqual(self.window.skills_rail_button.accessibleName(), "能力库")
        self.assertIs(self.window.settings(), panel)
        self.assertIn("返回能力库", panel.back.text())
        panel.back.click()
        self.assertIs(self.window.workspace_stack.currentWidget(), self.window.skill_library)
        self.assertTrue(self.window.skills_rail_button.property("active"))

    def test_typography_settings_update_interface_without_reloading_pdf(self):
        from PySide6.QtWidgets import QComboBox
        from lumileaf.ui.theme import document_stylesheet
        from lumileaf.ui.typography import FONT_OPTIONS, SIZE_OPTIONS

        original_doc = self.window.doc
        panel = self.window.settings()
        def flush_typography():
            for _ in range(5):
                self.app.processEvents()
        try:
            font_picker = panel.findChild(QComboBox, "FontPicker")
            sizes = {b.property("sizeKey"): b for b in panel.findChildren(QPushButton, "FontSizeChoice")}
            self.assertEqual([font_picker.itemData(i) for i in range(font_picker.count())],
                             [item[0] for item in FONT_OPTIONS])
            self.assertEqual(list(sizes),
                             [item[0] for item in SIZE_OPTIONS])
            font_picker.view().ensurePolished()
            self.assertTrue(all(font_picker.view().sizeHintForRow(i) >=
                                font_picker.fontMetrics().height() + 12
                                for i in range(font_picker.count())))
            font_picker.setCurrentIndex(font_picker.findData("source-han-sans"))
            flush_typography()
            self.assertEqual(self.library.config()["font_family"], "source-han-sans")
            self.assertIn("Source Han Sans SC", self.app.font().family())
            sizes["extra-large"].click()
            flush_typography()
            self.assertEqual(self.library.config()["font_size"], "extra-large")
            self.assertIn("font-size: 21px", document_stylesheet())
            self.assertEqual(self.window.read_button.height(), 54)
            self.assertIs(self.window.doc, original_doc)
            font_picker.setCurrentIndex(font_picker.findData("system"))
            flush_typography()
            self.assertIsNone(self.app.property("lumileafFontFamily"))
            sizes["standard"].click()
            flush_typography()
            self.assertEqual(self.window.read_button.font().pixelSize(), 12)
            self.assertIn("font-size: 13px", document_stylesheet())
            self.assertEqual(self.window.read_button.height(), 36)
        finally:
            panel.back.click()

    def test_model_page_tracks_reader_selection_without_overwriting_edits(self):
        from PySide6.QtWidgets import QLineEdit, QListWidget
        from lumileaf.services.profiles import new_profile

        second = new_profile()
        second.update(name="备用模型", model="second")
        self.window.profile_config["profiles"].append(second)
        self.window.refresh_models()
        panel = self.window.settings()
        panel.findChild(QListWidget, "SettingsNavigation").setCurrentRow(1)
        field = panel.findChild(QLineEdit, "ModelName")
        panel.back.click()
        self.window.model_selector.setCurrentIndex(1)
        self.window.settings()
        self.assertEqual(field.text(), "second")
        field.setText("draft")
        panel.back.click()
        self.window.model_selector.setCurrentIndex(0)
        self.window.settings()
        self.assertEqual(field.text(), "draft")

    def test_search_api_card_keeps_credentials_and_engine_settings(self):
        from PySide6.QtWidgets import QComboBox, QLineEdit, QListWidget, QPushButton, QStackedWidget

        with patch("lumileaf.ui.settings.keyring.get_password", return_value="test") as read:
            panel = self.window.settings()
            read.assert_not_called()
            panel.findChild(QListWidget, "SettingsNavigation").setCurrentRow(2)
            self.assertEqual(read.call_count, 2)
        try:
            page = panel.findChild(QStackedWidget).widget(2)
            self.assertIs(panel.findChild(QStackedWidget).currentWidget(), page)
            key = page.findChild(QLineEdit, "SearchKey")
            zone = page.findChild(QLineEdit, "SearchZone")
            key.setText("new-key")
            zone.setText("new-zone")
            saves = page.findChildren(QPushButton, "SettingsInlineSave")
            with patch('lumileaf.ui.settings.keyring.set_password') as save_secret:
                for button in saves:
                    button.click()
            self.assertEqual(save_secret.call_count, 2)
            engine = page.findChild(QComboBox, "BrightDataEnginePicker")
            engine.setCurrentIndex(engine.findData("google"))
            self.assertEqual(self.library.config()["brightdata_engine"], "google")
        finally:
            panel.back.click()

    def test_settings_add_and_save_multiple_profiles(self):
        from PySide6.QtWidgets import QLineEdit, QListWidget, QPushButton, QDialogButtonBox, QSpinBox
        from lumileaf.ui.settings import ThemeChoice
        saved_keys = {}
        def edit(panel):
            navigation = panel.findChild(QListWidget, 'SettingsNavigation')
            navigation.setCurrentRow(1)
            self.assertIsNone(panel.findChild(QSpinBox, 'MaxInputChars'))
            next(b for b in panel.findChildren(QPushButton) if b.text() == '新增配置').click()
            panel.findChild(QLineEdit, 'ModelEndpoint').setText('https://example.org/v1')
            panel.findChild(QLineEdit, 'ModelName').setText('new-model')
            panel.findChild(QLineEdit, 'ModelKey').setText('new-secret')
            panel.findChild(QLineEdit, 'ProfileName').setText('备用模型')
            navigation.setCurrentRow(0)
            theme = next(b for b in panel.findChildren(ThemeChoice) if b.property('theme') == 'naruto')
            theme.click()
            self.assertTrue(theme.isChecked())
            navigation.setCurrentRow(1)
            panel.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
        with patch('lumileaf.ui.window.keyring.set_password', side_effect=lambda service, account, secret: saved_keys.update({account: secret})):
            panel = self.window.settings()
            edit(panel)
        config = self.library.config()
        self.assertEqual(len(config['profiles']), 2)
        self.assertEqual(config['theme'], 'naruto')
        self.assertEqual(self.window.config['model'], 'new-model')
        self.assertNotIn('max_input_chars', config['profiles'][1])
        self.assertEqual(saved_keys[self.window.config['key_account']], 'new-secret')
        self.assertNotIn('new-secret', str(config))

    def test_model_draft_can_be_cancelled_after_save_and_navigation(self):
        from PySide6.QtWidgets import QDialogButtonBox, QLineEdit, QListWidget
        panel = self.window.settings()
        panel.findChild(QListWidget, "SettingsNavigation").setCurrentRow(1)
        field = panel.findChild(QLineEdit, "ModelName")
        buttons = panel.findChild(QDialogButtonBox)
        field.setText("saved")
        with patch("lumileaf.ui.settings.keyring.set_password"):
            buttons.button(QDialogButtonBox.StandardButton.Save).click()
        self.assertIs(self.window.workspace_stack.currentWidget(), panel)
        field.setText("draft")
        next(b for b in panel.findChildren(QPushButton) if b.text() == "新增配置").click()
        panel.back.click()
        self.assertEqual(len(self.window.profile_config["profiles"]), 1)
        self.assertEqual(self.window.config["model"], "saved")
        self.window.settings()
        buttons.button(QDialogButtonBox.StandardButton.Cancel).click()
        self.assertEqual(field.text(), "saved")
        self.assertEqual(len(self.library.config()["profiles"]), 1)

    def test_model_settings_import_stays_draft_until_save(self):
        from PySide6.QtWidgets import QDialog, QFormLayout, QLineEdit
        from lumileaf.services.profiles import export_profiles, new_profile
        profile = new_profile()
        profile.update(name='导入模型', endpoint='http://localhost:8000/v1', model='local-model')
        document = export_profiles({'profiles': [profile], 'active_id': profile['id']})
        path = os.path.join(self.temp.name, 'models.json')
        with open(path, 'w', encoding='utf-8') as file:
            json.dump(document, file)
        dialog = QDialog(self.window)
        form = QFormLayout(dialog)
        save = self.window.build_model_settings(dialog, form)
        import_button = dialog.findChild(QPushButton, 'ImportModelConfig')
        export_button = dialog.findChild(QPushButton, 'ExportModelConfig')
        self.assertIsNotNone(import_button)
        self.assertIsNotNone(export_button)
        with patch('lumileaf.ui.window.QFileDialog.getOpenFileName', return_value=(path, 'JSON 文件 (*.json)')):
            import_button.click()
        self.assertEqual(dialog.findChild(QLineEdit, 'ModelName').text(), 'local-model')
        self.assertNotEqual(self.library.config().get('model'), 'local-model')
        self.mock_delete_password.assert_not_called()
        save()
        self.mock_delete_password.assert_called_once_with(KEYRING_SERVICE, "api")
        self.assertEqual(self.library.config()['profiles'][0]['model'], 'local-model')
        self.assertFalse(self.errors)

    def test_model_settings_export_defaults_to_no_api_key(self):
        from PySide6.QtWidgets import QDialog, QFormLayout, QMessageBox
        dialog = QDialog(self.window)
        self.window.build_model_settings(dialog, QFormLayout(dialog))
        path = os.path.join(self.temp.name, 'export.json')
        def choose_default(message):
            message.defaultButton().click()
        with patch.object(QMessageBox, 'exec', choose_default), \
             patch('lumileaf.ui.window.QFileDialog.getSaveFileName', return_value=(path, 'JSON 文件 (*.json)')):
            dialog.findChild(QPushButton, 'ExportModelConfig').click()
        with open(path, encoding='utf-8') as file:
            document = json.load(file)
        self.assertNotIn('api_key', str(document))
        self.assertEqual(document['profiles'][0]['model'], self.window.config['model'])
        self.assertFalse(self.errors)

    def test_theme_switch_preserves_document_and_restores_on_restart(self):
        from lumileaf.ui.theme import ACCENT, theme_color
        from lumileaf.services.themes import get_theme
        self.window.show(); self.app.processEvents()
        background = self.window.centralWidget()
        self.assertEqual(background._background_path, get_theme('dark').workspace_background)
        self.assertFalse(background._background.isNull())
        self.window.summary.set_markdown('## 研究问题\n\n保留正文与 #66ddda。')
        original = self.window.summary.toPlainText()
        document = self.window.doc
        self.assertTrue(self.window.sage_card.isHidden())
        self.assertTrue(self.window.change_theme('naruto'))
        self.app.processEvents()
        self.assertIsNone(background._background_path)
        self.assertFalse(self.window.sage_card.isHidden())
        self.assertIs(self.window.doc, document)
        self.assertEqual(self.window.summary.toPlainText(), original)
        heading = self.window.summary.document().find('研究问题')
        self.assertEqual(heading.charFormat().foreground().color().name(), theme_color(ACCENT))
        reopened = Window(self.library)
        try:
            self.assertFalse(reopened.sage_card.isHidden())
        finally:
            reopened.close()
        self.assertTrue(self.window.change_theme('dark'))
        self.app.processEvents()
        self.assertEqual(background._background_path, get_theme('dark').workspace_background)
        self.assertTrue(self.window.sage_card.isHidden())
        heading = self.window.summary.document().find('研究问题')
        self.assertEqual(heading.charFormat().foreground().color().name(), ACCENT)
