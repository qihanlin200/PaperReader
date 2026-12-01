from tests.ui.base import WindowTestCase
import os
import json
from unittest.mock import patch
from PySide6.QtWidgets import QPushButton
from paperreader.ui.window import Window


class SettingsPageTests(WindowTestCase):
    def test_model_switch_persistence_and_inset_controls(self):
        from paperreader.services.profiles import new_profile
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
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QFrame, QListWidget, QStackedWidget

        self.window.show()
        QTest.mouseClick(self.window.settings_rail_button, Qt.MouseButton.LeftButton)
        dialog = self.window._settings_dialog
        try:
            self.assertEqual(dialog.windowTitle(), "系统设置")
            self.assertTrue(dialog.isVisible())
            self.assertFalse(dialog.isModal())
            navigation = dialog.findChild(QListWidget, "SettingsNavigation")
            self.assertEqual([navigation.item(i).text() for i in range(navigation.count())],
                             ["常规设置", "模型设置", "搜索 API"])
            cards = dialog.findChild(QStackedWidget).widget(0).findChildren(QFrame, "SettingsCard")
            self.assertEqual(len(cards), 2)
            self.assertTrue(all(card.width() <= 690 for card in cards))
            self.window.activateWindow()
            self.app.processEvents()
            self.assertTrue(dialog.isVisible())
            QTest.mouseClick(self.window.settings_rail_button, Qt.MouseButton.LeftButton)
            self.assertIs(self.window._settings_dialog, dialog)
        finally:
            dialog.reject()

    def test_typography_settings_update_interface_without_reloading_pdf(self):
        from PySide6.QtWidgets import QComboBox
        from paperreader.ui.theme import document_stylesheet
        from paperreader.ui.typography import FONT_OPTIONS, SIZE_OPTIONS

        original_doc = self.window.doc
        dialog = self.window.settings()
        def flush_typography():
            for _ in range(5):
                self.app.processEvents()
        try:
            font_picker = dialog.findChild(QComboBox, "FontPicker")
            size_picker = dialog.findChild(QComboBox, "FontSizePicker")
            self.assertEqual([font_picker.itemData(i) for i in range(font_picker.count())],
                             [item[0] for item in FONT_OPTIONS])
            self.assertEqual([size_picker.itemData(i) for i in range(size_picker.count())],
                             [item[0] for item in SIZE_OPTIONS])
            for picker in (font_picker, size_picker):
                picker.view().ensurePolished()
                self.assertTrue(all(picker.view().sizeHintForRow(i) >=
                                    picker.fontMetrics().height() + 12
                                    for i in range(picker.count())))
            font_picker.setCurrentIndex(font_picker.findData("source-han-sans"))
            flush_typography()
            self.assertEqual(self.library.config()["font_family"], "source-han-sans")
            self.assertIn("Source Han Sans SC", self.app.font().family())
            size_picker.setCurrentIndex(size_picker.findData("extra-large"))
            flush_typography()
            self.assertEqual(self.library.config()["font_size"], "extra-large")
            self.assertIn("font-size: 21px", document_stylesheet())
            self.assertEqual(self.window.read_button.height(), 54)
            self.assertIs(self.window.doc, original_doc)
            font_picker.setCurrentIndex(font_picker.findData("system"))
            flush_typography()
            self.assertIsNone(self.app.property("paperreaderFontFamily"))
            size_picker.setCurrentIndex(size_picker.findData("standard"))
            flush_typography()
            self.assertEqual(self.window.read_button.height(), 36)
        finally:
            dialog.reject()

    def test_search_api_card_keeps_credentials_and_engine_settings(self):
        from PySide6.QtWidgets import QComboBox, QFrame, QLineEdit, QListWidget, QPushButton, QStackedWidget

        dialog = self.window.settings()
        try:
            dialog.findChild(QListWidget, "SettingsNavigation").setCurrentRow(2)
            page = dialog.findChild(QStackedWidget).widget(2)
            self.assertEqual(len(page.findChildren(QFrame, "SettingsCard")), 1)
            key = page.findChild(QLineEdit, "SearchKey")
            zone = page.findChild(QLineEdit, "SearchZone")
            key.setText("new-key")
            zone.setText("new-zone")
            saves = page.findChildren(QPushButton, "SettingsInlineSave")
            with patch('paperreader.ui.settings.keyring.set_password') as save_secret:
                for button in saves:
                    button.click()
            self.assertEqual(save_secret.call_count, 2)
            engine = page.findChild(QComboBox, "BrightDataEnginePicker")
            engine.setCurrentIndex(engine.findData("google"))
            self.assertEqual(self.library.config()["brightdata_engine"], "google")
        finally:
            dialog.reject()

    def test_settings_add_and_save_multiple_profiles(self):
        from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit, QListWidget, QPushButton, QDialogButtonBox, QSpinBox
        saved_keys = {}
        def edit(dialog):
            navigation = dialog.findChild(QListWidget, 'SettingsNavigation')
            navigation.setCurrentRow(1)
            self.assertIsNone(dialog.findChild(QSpinBox, 'MaxInputChars'))
            next(b for b in dialog.findChildren(QPushButton) if b.text() == '新增配置').click()
            dialog.findChild(QLineEdit, 'ModelEndpoint').setText('https://example.org/v1')
            dialog.findChild(QLineEdit, 'ModelName').setText('new-model')
            dialog.findChild(QLineEdit, 'ModelKey').setText('new-secret')
            dialog.findChild(QLineEdit, 'ProfileName').setText('备用模型')
            navigation.setCurrentRow(0)
            theme = dialog.findChild(QComboBox, 'ThemePicker')
            theme.setCurrentIndex(theme.findData('naruto'))
            navigation.setCurrentRow(1)
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click()
        with patch('paperreader.ui.window.keyring.set_password', side_effect=lambda service, account, secret: saved_keys.update({account: secret})):
            dialog = self.window.settings()
            edit(dialog)
        config = self.library.config()
        self.assertEqual(len(config['profiles']), 2)
        self.assertEqual(config['theme'], 'naruto')
        self.assertEqual(self.window.config['model'], 'new-model')
        self.assertNotIn('max_input_chars', config['profiles'][1])
        self.assertEqual(saved_keys[self.window.config['key_account']], 'new-secret')
        self.assertNotIn('new-secret', str(config))

    def test_model_settings_import_stays_draft_until_save(self):
        from PySide6.QtWidgets import QDialog, QFormLayout, QLineEdit
        from paperreader.services.profiles import export_profiles, new_profile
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
        with patch('paperreader.ui.window.QFileDialog.getOpenFileName', return_value=(path, 'JSON 文件 (*.json)')):
            import_button.click()
        self.assertEqual(dialog.findChild(QLineEdit, 'ModelName').text(), 'local-model')
        self.assertNotEqual(self.library.config().get('model'), 'local-model')
        with patch('paperreader.ui.window.keyring.set_password'):
            save()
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
             patch('paperreader.ui.window.QFileDialog.getSaveFileName', return_value=(path, 'JSON 文件 (*.json)')):
            dialog.findChild(QPushButton, 'ExportModelConfig').click()
        with open(path, encoding='utf-8') as file:
            document = json.load(file)
        self.assertNotIn('api_key', str(document))
        self.assertEqual(document['profiles'][0]['model'], self.window.config['model'])
        self.assertFalse(self.errors)

    def test_theme_switch_preserves_document_and_restores_on_restart(self):
        from paperreader.ui.theme import ACCENT, theme_color
        from paperreader.services.themes import get_theme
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
