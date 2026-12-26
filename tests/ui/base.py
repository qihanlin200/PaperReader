import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
import time
import unittest
from unittest.mock import patch
import fitz
from PySide6.QtWidgets import QApplication
from lumileaf.services.library import Library
from lumileaf.ui.window import Window


class WindowTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        with fitz.open() as doc:
            doc.new_page().insert_text((72, 72), 'Paper text')
            cls.fixture_pdf = doc.tobytes()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.library = Library(self.temp.name)
        self.paper = self.library.import_pdf(self.fixture_pdf, 'Test')
        self.lib_patch = patch('lumileaf.ui.window.Library', return_value=self.library)
        self.lib_patch.start()
        self.addCleanup(self.lib_patch.stop)
        # Direct unittest runs also need isolation. Settings can remove the
        # legacy account when a test imports a replacement profile list.
        for method, value in (('get_password', 'test'), ('set_password', None), ('delete_password', None)):
            guard = patch('lumileaf.services.lazy.keyring.' + method, return_value=value)
            self.addCleanup(guard.stop)
            setattr(self, 'mock_' + method, guard.start())
        self.window = Window(); self.window.reload(self.paper['id'])
        self.errors = []
        self.window.error = self.errors.append

    def tearDown(self):
        self.wait()
        self.window.close()
        self.library.db.close(); self.temp.cleanup()

    def wait(self):
        deadline = time.monotonic() + 5
        while any(state.get("busy") for state in self.window.__dict__.get("_paper_tasks", {}).values()) and time.monotonic() < deadline:
            self.app.processEvents(); time.sleep(.005)
        self.app.processEvents()
        self.assertFalse(self.window.busy)

    @staticmethod
    def model(config, key, messages, on_chunk=None, *, cancel=None):
        assert on_chunk is not None
        for text in ['## Answer\n\n', '**Markdown** result']:
            on_chunk(text); time.sleep(.01)
        return '## Answer\n\n**Markdown** result'
