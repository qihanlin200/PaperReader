"""List popups shared by the reader, research workspace and settings."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QListView


class Dropdown(QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        view = QListView(self)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setView(view)
        self.setMaxVisibleItems(10)

    def showPopup(self):
        if not self.count():
            return
        # Options, theme and font may all have changed since the last opening.
        view = self.view()
        view.ensurePolished()
        rows = min(self.count(), self.maxVisibleItems())
        height = sum(view.sizeHintForRow(i) for i in range(rows)) + 2 * view.frameWidth()
        screen = self.screen().availableGeometry()
        frame = 2 * view.window().frameWidth()
        top = self.mapToGlobal(self.rect().topLeft()).y()
        space = max(top - screen.top(), screen.bottom() - top - self.height())
        # Let Qt constrain and scroll the popup when neither side has room.
        fits = height + frame <= space
        width = view.sizeHintForColumn(self.modelColumn()) + 2 * view.frameWidth()
        if not fits or rows < self.count():
            width += view.verticalScrollBar().sizeHint().width()
        view.setMinimumSize(min(width, screen.width() - frame), height if fits else 0)
        super().showPopup()
