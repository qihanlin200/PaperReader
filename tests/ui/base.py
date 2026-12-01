import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
import time
import unittest
from unittest.mock import patch
import fitz
from PySide6.QtWidgets import QApplication
from paperreader.services.library import Library
from paperreader.ui.window import Window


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
        self.lib_patch = patch('paperreader.ui.window.Library', return_value=self.library)
        self.key_patch = patch('paperreader.ui.window.keyring.get_password', return_value='test')
        self.lib_patch.start(); self.key_patch.start()
        self.window = Window(); self.window.reload(self.paper['id'])
        self.errors = []
        self.window.error = self.errors.append

    def tearDown(self):
        self.wait()
        self.window.close()
        self.lib_patch.stop(); self.key_patch.stop()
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
