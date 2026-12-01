"""A movable PDF window sharing the main reader's document and controls."""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QShortcut
from PySide6.QtWidgets import QMainWindow


class PDFWindow(QMainWindow):
    def __init__(self, owner):
        super().__init__(owner, Qt.WindowType.Window)
        self.owner = owner
        self.setMinimumSize(520, 360)
        self.resize(900, 800)
        self.escape = QShortcut("Escape", self)
        self.escape.activated.connect(self.restore_window)

    def restore_window(self):
        if self.isMaximized():
            self.showNormal()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self.owner.sync_pdf_window_controls()

    def closeEvent(self, event):
        event.ignore()
        self.owner.dock_pdf()
