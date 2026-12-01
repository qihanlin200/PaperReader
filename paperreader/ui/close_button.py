"""Theme-aware close control with a font-independent icon."""
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QToolButton

from paperreader.ui.theme import theme_color


class CloseButton(QToolButton):
    def __init__(self, label, parent=None, *, symbol="close"):
        super().__init__(parent)
        self.symbol = symbol
        self.setObjectName("DetailsCloseButton")
        self.setFixedSize(30, 30)
        self.setAccessibleName(label)
        self.setToolTip(label)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = theme_color("#66ddda" if self.underMouse() else "#a6b8ce")
        if self.symbol != "close":
            from paperreader.ui.work_rail import draw_symbol
            painter.translate((self.width() - 18) / 2, (self.height() - 18) / 2)
            painter.scale(18 / 26, 18 / 26)
            draw_symbol(painter, self.symbol, QColor(color))
            return
        painter.setPen(QPen(QColor(color), 1.8, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap))
        center = self.rect().center()
        x, y = center.x() + .5, center.y() + .5
        painter.drawLine(QPointF(x - 5, y - 5), QPointF(x + 5, y + 5))
        painter.drawLine(QPointF(x + 5, y - 5), QPointF(x - 5, y + 5))
