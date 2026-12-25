"""Import, export and submit GET forms in the native capability library."""
from pathlib import Path
from time import monotonic
from unittest.mock import patch

from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton
from paperreader.research_agent import capabilities, openapi_client as client, openapi_tools as api
from paperreader.ui.openapi_dialogs import ImportTools, GetParameters
from tests.test_openapi import SAMPLE, sample
from tests.ui.base import WindowTestCase


class OpenAPIWindowTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.window.toggle_skills()
        self.page = self.window.skill_library
        self.page.open_tab("tool")
        self.window.show()
        self.app.processEvents()

    def wait_until(self, condition):
        deadline = monotonic() + 5
        while not condition() and monotonic() < deadline:
            QTest.qWait(10)
        self.assertTrue(condition())

    def test_file_selection_and_url_refresh(self):
        dialog = ImportTools(self.page)
        with patch("paperreader.ui.openapi_dialogs.QFileDialog.getOpenFileName", return_value=(str(SAMPLE), "")):
            dialog.choose_file()
            self.wait_until(dialog.submit.isEnabled)
        self.assertEqual(len(dialog.selected), 1)
        dialog.url.setText("https://example.org/document.yaml")
        operations, _ = api.parse_document(SAMPLE.read_bytes())
        with patch.object(client, "online_document", return_value=(operations * 2, ["POST"])) as online:
            dialog.fetch()
            self.wait_until(lambda: len(dialog.rows) == 2)
            online.assert_called_once_with(dialog.url.text())
        self.assertFalse(dialog.submit.isEnabled())
        dialog.all.click()
        self.assertEqual(len(dialog.selected), 2)
        dialog.rows[0][0].click()
        self.assertEqual(len(dialog.selected), 1)
        dialog.reset()
        self.assertFalse(dialog.selected)
        self.assertFalse(dialog.submit.isEnabled())

    def test_batch_and_test_and_export(self):
        p = self.page
        self.assertEqual(p.import_button.text(), "导入工具")
        self.assertTrue(p.import_button.isVisible())

        def select():
            dialog = QApplication.activeModalWidget()
            operations, _ = api.parse_document(SAMPLE.read_bytes())
            dialog.populate((operations * 2, []))
            dialog.all.click()
            dialog.submit.click()

        QTimer.singleShot(0, select)
        with patch.object(client, "invoke") as invoke:
            p.import_button.click()
            self.app.processEvents()
            entries = [a for a in p.items.values() if a.operation]
            self.assertEqual(len(entries), 2)
            self.assertEqual(len({a.name for a in entries}), 2)
            entry = p.items[p.current_key[1]]
            self.assertFalse(p.options(entry)["enabled"])
            self.assertTrue(p.options(entry)["ask"])
            p.test_call(entry)
            invoke.assert_not_called()
            p._toggle_entry(entry, True)
            self.app.processEvents()
            QTimer.singleShot(0, lambda: QApplication.activeModalWidget().reject())
            p.test_call(entry)
            invoke.assert_not_called()

            def fill():
                dialog = QApplication.activeModalWidget()
                dialog.fields["query.title"].setText("Transformers")
                dialog.fields["rows"].setText("1")
                dialog.accept()

            invoke.return_value = dict(status=200, text="Example title")
            QTimer.singleShot(0, fill)
            p.test_call(entry)
            self.wait_until(lambda: not p.tests_pending)
            invoke.assert_called_once_with(entry, {"query.title": "Transformers", "rows": "1"})
            self.wait_until(lambda: any(w.isVisible() and "HTTP 200" in w.text()
                                        for w in p.panel.findChildren(QLabel)))
        for suffix in ("json", "yaml"):
            target = Path(self.temp.name) / ("test." + suffix)
            with patch("paperreader.ui.capability_page.QFileDialog.getSaveFileName", return_value=(str(target), "")):
                next(w for w in p.panel.findChildren(QPushButton) if w.isVisible() and w.text() == "导出").click()
            self.assertEqual(api.parse_document(target.read_bytes())[0][0][2], entry.operation)
        data = capabilities.load_profiles(p.data_root)
        self.assertEqual(list(capabilities.runtime_settings(data, "")["get_tools"]), [entry.id])

    def test_form_validates_required_and_typed_values(self):
        dialog = GetParameters(self.page, sample())
        dialog.accept()
        self.assertIn("query.title", dialog.error.text())
        dialog.fields["query.title"].setText("Methods")
        dialog.fields["rows"].setText("11")
        dialog.accept()
        self.assertIn("rows", dialog.error.text())
        self.assertFalse(dialog.result())

    def test_manual_tool_key_and_edit_clear_permissions(self):
        from PySide6.QtWidgets import QLineEdit
        p = self.page

        def create():
            dialog = QApplication.activeModalWidget()
            dialog.name.setText("题录详情")
            dialog.desc.setText("通过编号查询题录")
            dialog.endpoint.setText("https://example.org/books/{id}")
            dialog.params.clear()
            dialog.auth.setCurrentIndex(2)
            dialog.key_field.setText("X-Books-Key")
            dialog.accept()

        QTimer.singleShot(0, create)
        p.new_button.click()
        self.app.processEvents()
        entry = p.items[p.current_key[1]]
        self.assertEqual(entry.operation["params"][0]["location"], "path")
        self.assertEqual(entry.operation["auth"], {"type": "apiKey", "name": "X-Books-Key", "in": "header"})
        self.assertFalse(p.options(entry)["enabled"])
        with patch.object(client, "credential") as save:
            field = next(w for w in p.panel.findChildren(QLineEdit)
                         if w.isVisible() and w.accessibleName() == "接口密钥")
            self.assertEqual(field.echoMode(), QLineEdit.EchoMode.Password)
            field.setText("private-example")
            next(w for w in p.panel.findChildren(QPushButton) if w.isVisible() and w.text() == "保存密钥").click()
            save.assert_called_once_with(entry, "private-example")
            self.assertFalse(field.text())
            self.assertNotIn("private-example", str(capabilities.load_profiles(p.data_root)))
            p._toggle_entry(entry, True)
            p.change(entry, ask=False)
            self.assertTrue(p.options(entry)["enabled"])

            def edit():
                dialog = QApplication.activeModalWidget()
                dialog.endpoint.setText("https://example.net/books/{id}")
                dialog.accept()

            QTimer.singleShot(0, edit)
            p.new_profile(original=entry)
            self.app.processEvents()
            updated = p.items[entry.id]
            save.assert_called_with(entry, "")
            self.assertFalse(p.options(updated)["enabled"])
            self.assertTrue(p.options(updated)["ask"])
            self.assertEqual(updated.address, "https://example.net/books/{id}")

    def test_legacy_tool_needs_explicit_migration(self):
        from dataclasses import asdict
        p = self.page
        entry = sample()
        old = asdict(entry)
        del old["operation"]
        p.config["custom"][entry.id] = old
        p.config["layers"]["global"] = {entry.id: dict(enabled=True, ask=False)}
        p._persist(p.config, ("entry", entry.id))
        legacy = p.items[entry.id]
        self.assertTrue(legacy.preview)
        self.assertFalse(p.options(legacy)["enabled"])
        with patch.object(client, "invoke") as invoke:
            p.test_call(legacy)
            invoke.assert_not_called()
        QTimer.singleShot(0, lambda: QApplication.activeModalWidget().accept())
        p.new_profile(original=legacy)
        updated = p.items[entry.id]
        self.assertFalse(updated.preview)
        self.assertFalse(p.options(updated)["enabled"])
        self.assertTrue(p.options(updated)["ask"])
        self.assertEqual(updated.address, legacy.address)


    def test_equal_heights_and_live_openapi_preview(self):
        from paperreader.ui.capability_widgets import ProfileEditor
        editor = ProfileEditor(self.page, "tool", self.page.items)
        editor.resize(1120, 636)
        editor.show()
        self.app.processEvents()
        self.assertFalse(editor.preview.copy.isEnabled())
        editor.name.setText("论文详情")
        editor.desc.setText("查询论文作者")
        editor.endpoint.setText("https://example.org/papers/{id}")
        editor.params.setText("language")
        editor.auth.setCurrentIndex(2)
        self.app.processEvents()
        controls = (editor.name, editor.desc, editor.endpoint, editor.params,
                    editor.auth, editor.output, editor.key_field)
        self.assertTrue(all(w.isVisible() for w in controls))
        self.assertEqual(len({w.height() for w in controls}), 1)
        self.assertGreaterEqual(editor.auth.height(), 38)
        self.assertEqual(editor.output.currentText(), "JSON")
        self.assertTrue(editor.preview.editor.isReadOnly())
        self.assertGreater(editor.preview.editor.height(), editor.name.height() * 6)
        editor.output.setCurrentIndex(editor.output.findData("text/csv"))
        self.assertIn("text/csv", editor.preview.data)
        editor.key_field.setText("X-Paper-Key")
        self.wait_until(lambda: "X-Paper-Key" in editor.preview.data)
        preview = editor.preview.data
        editor.resize(640, 450)
        self.app.processEvents()
        self.assertFalse(editor.preview.isVisible())
        self.assertTrue(editor.preview_button.isVisible())
        editor.accept()
        self.assertEqual(api.export_document(editor.entry), preview)

    def test_imported_media_type_preserved_during_edit(self):
        from paperreader.ui.capability_widgets import ProfileEditor
        entry = sample()
        entry.operation["mime"] = "application/ld+json"
        editor = ProfileEditor(self.page, "tool", self.page.items, entry)
        self.assertEqual(editor.output.currentData(), "application/ld+json")
        editor.accept()
        self.assertEqual(editor.entry.operation, entry.operation)

    def test_long_response_zoom_and_copy_use_full_text(self):
        from paperreader.ui.openapi_views import PayloadView
        view = PayloadView("响应正文")
        data = '{"text":"' + "测试" * 9000 + '"}'
        view.display(data, status="JSON")
        self.assertIn("放大查看完整内容", view.editor.toPlainText())
        with patch("paperreader.ui.openapi_views.QApplication") as app:
            view.copy.click()
            app.clipboard.return_value.setText.assert_called_once_with(data)
        captured = []

        def inspect():
            dialog = QApplication.activeModalWidget()
            captured.append(dialog.findChild(PayloadView).editor.toPlainText())
            dialog.accept()

        QTimer.singleShot(0, inspect)
        view.zoom.click()
        self.assertEqual(captured, [data])
