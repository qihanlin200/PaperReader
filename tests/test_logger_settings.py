import io
import os
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QSpinBox
from paperreader.logger import configure_logging, get_logger, shutdown_logging
from paperreader.services.library import Library
from paperreader.ui.window import Window


class LoggerSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_typed_limits_save_immediately_but_prune_only_after_editing(self):
        with tempfile.TemporaryDirectory() as directory, patch("paperreader.ui.settings.configure_logging") as apply:
            library = Library(directory)
            window = Window(library=library)
            window.show()
            panel = window.settings()
            try:
                self.app.processEvents()
                apply.assert_not_called()
                days = panel.findChild(QSpinBox, "LogRetentionDays")
                days.setFocus()
                days.selectAll()
                QTest.keyClicks(days, "30")
                self.assertEqual(library.config()["log_retention_days"], 30)
                apply.assert_not_called()
                with patch("paperreader.ui.settings.QFileDialog.getSaveFileName", return_value=("", "")) as export:
                    QTest.keyClick(days, Qt.Key.Key_Return)
                    export.assert_not_called()
                self.assertTrue(panel.isVisible())
                apply.assert_called_once_with(library.root, size_mb=10, retention_days=30)
                size = panel.findChild(QSpinBox, "LogSizeMb")
                size.setFocus()
                size.selectAll()
                QTest.keyClicks(size, "25")
                self.assertEqual(library.config()["log_size_mb"], 25)
                panel.back.click()
                apply.assert_called_with(library.root, size_mb=25, retention_days=30)
                self.assertEqual(apply.call_count, 2)
                panel = window.settings()
                self.assertEqual(panel.findChild(QSpinBox, "LogSizeMb").value(), 25)
                self.assertEqual(panel.findChild(QSpinBox, "LogRetentionDays").value(), 30)
            finally:
                panel.back.click()
                window.close()
                library.db.close()

    def test_autosave_export_and_model_save_keep_log_limits(self):
        with tempfile.TemporaryDirectory() as directory, redirect_stderr(io.StringIO()):
            library = Library(directory)
            configure_logging(directory)
            window = Window(library=library)
            archive = str(Path(directory) / "export.zip")
            get_logger("paperreader.tests").warning("保留这一行")

            def edit(panel):
                try:
                    size = panel.findChild(QSpinBox, "LogSizeMb")
                    days = panel.findChild(QSpinBox, "LogRetentionDays")
                    self.assertEqual((size.value(), days.value()), (10, 14))
                    self.assertFalse(any(button.text() in ("保存设置", "保存日志设置")
                                         for button in panel.findChildren(QPushButton)))
                    size.setValue(4)
                    self.assertEqual(library.config()["log_size_mb"], 4)
                    days.setValue(7)
                    self.assertEqual(library.config()["log_retention_days"], 7)
                    next(button for button in panel.findChildren(QPushButton)
                         if button.text() == "导出全部日志").click()
                finally:
                    panel.back.click()

            try:
                with patch("paperreader.ui.settings.QFileDialog.getSaveFileName",
                           return_value=(archive, "ZIP 文件 (*.zip)")):
                    edit(window.settings())
                self.assertEqual(library.config()["log_size_mb"], 4)
                self.assertEqual(library.config()["log_retention_days"], 7)
                with zipfile.ZipFile(archive) as exported:
                    self.assertIn("保留这一行", exported.read("paperreader.log").decode())
                with patch("paperreader.ui.settings.keyring.get_password", return_value=""), \
                     patch("paperreader.ui.settings.keyring.set_password"):
                    from PySide6.QtWidgets import QDialog, QFormLayout
                    dialog = QDialog(window)
                    save = window.build_model_settings(dialog, QFormLayout(dialog))
                    save()
                self.assertEqual(library.config()["log_size_mb"], 4)
                self.assertEqual(library.config()["log_retention_days"], 7)
            finally:
                window.close()
                library.db.close()
                shutdown_logging()


if __name__ == "__main__":
    unittest.main()
