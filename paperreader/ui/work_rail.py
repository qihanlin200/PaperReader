"""Fixed, theme-aware icon rail beside the resizable reading panes."""
from math import cos, pi, sin

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QToolButton

from paperreader.ui.theme import current_theme, theme_color


def draw_symbol(painter, symbol, color):
    painter.setPen(QPen(color, 1.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if symbol == "research-topic":
        if current_theme() == "naruto":
            draw_naruto_topic(painter)
            return
        symbol = "folder"
    if current_theme() == "naruto" and symbol in ("paper", "library", "research", "skills", "settings"):
        draw_naruto_symbol(painter, symbol)
        return
    if symbol in ("pages-1", "pages-2", "pages-3"):
        count = int(symbol[-1])
        width = {1: 13, 2: 9, 3: 6}[count]
        gap = 2.5
        left = (26 - count * width - (count - 1) * gap) / 2
        for page in range(count):
            painter.drawRoundedRect(QRectF(left + page * (width + gap), 5, width, 16), 0.8, 0.8)
    elif symbol in ("window-popout", "window-dock"):
        frame = QPainterPath(QPointF(13, 5))
        frame.lineTo(3, 5)
        frame.lineTo(3, 23)
        frame.lineTo(21, 23)
        frame.lineTo(21, 13)
        painter.drawPath(frame)
        painter.drawLine(12, 14, 23, 3)
        if symbol == "window-popout":
            painter.drawLine(15, 3, 23, 3)
            painter.drawLine(23, 3, 23, 11)
        else:
            painter.drawLine(12, 6, 12, 14)
            painter.drawLine(12, 14, 20, 14)
    elif symbol in ("expand", "contract"):
        corner, length = (4, 6) if symbol == "expand" else (9, -5)
        for horizontal in (-1, 1):
            for vertical in (-1, 1):
                x = 13 + horizontal * (corner - 13)
                y = 13 + vertical * (corner - 13)
                painter.drawLine(x, y, x + horizontal * length, y)
                painter.drawLine(x, y, x, y + vertical * length)
    elif symbol == 'pdf':
        page = QPainterPath(QPointF(5, 2))
        page.lineTo(16, 2); page.lineTo(21, 7); page.lineTo(21, 18)
        page.moveTo(16, 2); page.lineTo(16, 7); page.lineTo(21, 7)
        page.moveTo(5, 2); page.lineTo(5, 23); page.lineTo(15, 23)
        painter.drawPath(page)
        painter.drawLine(8, 11, 15, 11); painter.drawLine(8, 15, 13, 15)
        painter.drawEllipse(QRectF(14, 16, 10, 10))
        painter.drawLine(19, 18.5, 19, 23.5); painter.drawLine(16.5, 21, 21.5, 21)
    elif symbol == 'link':
        painter.save()
        painter.translate(13, 13); painter.rotate(-42)
        painter.drawRoundedRect(QRectF(-11, -4, 13, 8), 4, 4)
        painter.drawRoundedRect(QRectF(-2, -4, 13, 8), 4, 4)
        painter.restore()
    elif symbol == 'group':
        folder = QPainterPath(QPointF(2, 7))
        folder.lineTo(10, 7); folder.lineTo(12, 10); folder.lineTo(24, 10)
        folder.lineTo(24, 22); folder.lineTo(2, 22); folder.closeSubpath()
        painter.drawPath(folder)
        painter.drawLine(13, 13, 13, 19)
        painter.drawLine(10, 16, 16, 16)
    elif symbol == 'library':
        book = QPainterPath(QPointF(13, 6))
        book.cubicTo(9, 3, 5, 3, 2, 5)
        book.lineTo(2, 20); book.cubicTo(6, 18, 10, 19, 13, 22)
        book.cubicTo(16, 19, 20, 18, 24, 20)
        book.lineTo(24, 5); book.cubicTo(20, 3, 17, 3, 13, 6)
        book.closeSubpath()
        painter.drawPath(book)
        painter.drawLine(13, 6, 13, 22)
    elif symbol == 'skills':
        page = QPainterPath(QPointF(7, 2))
        page.lineTo(18, 2); page.lineTo(22, 6); page.lineTo(22, 24)
        page.lineTo(7, 24); page.closeSubpath()
        page.moveTo(18, 2); page.lineTo(18, 6); page.lineTo(22, 6)
        painter.drawPath(page)
        painter.drawLine(11, 10, 18, 10)
        painter.drawLine(12, 14, 10, 17); painter.drawLine(10, 17, 12, 20)
        painter.drawLine(17, 14, 19, 17); painter.drawLine(19, 17, 17, 20)
    elif symbol == 'folder':
        folder = QPainterPath(QPointF(2, 7))
        folder.lineTo(10, 7); folder.lineTo(13, 10); folder.lineTo(24, 10)
        folder.lineTo(24, 21); folder.lineTo(2, 21); folder.closeSubpath()
        painter.drawPath(folder)
    elif symbol in ('document', 'paper', 'text'):
        page = QPainterPath(QPointF(5, 2))
        page.lineTo(15, 2); page.lineTo(21, 8); page.lineTo(21, 24)
        page.lineTo(5, 24); page.closeSubpath()
        page.moveTo(15, 2); page.lineTo(15, 8); page.lineTo(21, 8)
        painter.drawPath(page)
        painter.drawLine(8, 13, 18, 13)
        painter.drawLine(8, 17, 18 if symbol == 'text' else 14, 17)
    elif symbol == 'discussion':
        bubble = QPainterPath(QPointF(4, 3))
        bubble.lineTo(22, 3); bubble.lineTo(24, 5); bubble.lineTo(24, 16)
        bubble.lineTo(22, 18); bubble.lineTo(11, 18); bubble.lineTo(5, 23)
        bubble.lineTo(5, 18); bubble.lineTo(2, 16); bubble.lineTo(2, 5)
        bubble.closeSubpath()
        painter.drawPath(bubble)
        painter.drawLine(7, 8, 19, 8); painter.drawLine(7, 13, 16, 13)
    elif symbol == 'matrix':
        painter.drawRoundedRect(QRectF(3, 3, 20, 20), 3, 3)
        painter.drawLine(3, 10, 23, 10)
        painter.drawLine(3, 16, 23, 16)
        painter.drawLine(11, 3, 11, 23)
    elif symbol == 'flow':
        painter.drawLine(13, 8, 13, 13)
        painter.drawLine(5, 13, 21, 13)
        painter.drawLine(5, 13, 5, 18); painter.drawLine(21, 13, 21, 18)
        for x, y in ((13, 5), (5, 21), (21, 21)):
            painter.drawEllipse(QPointF(x, y), 3, 3)
    elif symbol == 'pulse':
        pulse = QPainterPath(QPointF(2, 13))
        for x, y in ((8, 13), (11, 5), (15, 21), (18, 11), (21, 14), (24, 14)):
            pulse.lineTo(x, y)
        painter.drawPath(pulse)
    elif symbol == 'clipboard':
        painter.drawRoundedRect(QRectF(5, 5, 16, 19), 2, 2)
        painter.drawRoundedRect(QRectF(9, 2, 8, 6), 2, 2)
        for y in (12, 16, 20):
            painter.drawLine(9, y, 17, y)
    elif symbol == 'copy':
        painter.drawRoundedRect(QRectF(7, 6, 15, 17), 2, 2)
        painter.drawLine(4, 18, 4, 3); painter.drawLine(4, 3, 17, 3)
        painter.drawLine(10, 11, 18, 11); painter.drawLine(10, 15, 18, 15)
    elif symbol == 'translate':
        painter.drawRoundedRect(QRectF(2, 3, 22, 20), 3, 3)
        painter.drawLine(13, 3, 13, 23)
        painter.drawText(QRectF(3, 4, 10, 17), Qt.AlignmentFlag.AlignCenter, 'A')
        painter.drawText(QRectF(13, 4, 10, 17), Qt.AlignmentFlag.AlignCenter, '文')
    elif symbol == 'highlight':
        painter.drawLine(3, 23, 23, 23)
        marker = QPainterPath(QPointF(5, 18))
        marker.lineTo(16, 4); marker.lineTo(22, 9); marker.lineTo(11, 22)
        marker.closeSubpath()
        painter.drawPath(marker)
        painter.drawLine(14, 7, 20, 12)
    elif symbol == 'shield':
        shield = QPainterPath(QPointF(13, 2))
        shield.lineTo(22, 6); shield.lineTo(21, 15)
        shield.quadTo(19, 21, 13, 24); shield.quadTo(7, 21, 5, 15)
        shield.lineTo(4, 6); shield.closeSubpath()
        painter.drawPath(shield)
        painter.drawLine(9, 13, 12, 16); painter.drawLine(12, 16, 17, 10)
    elif symbol in ('download', 'upload'):
        tip, wings, tail = (3, 8, 16) if symbol == 'upload' else (16, 11, 3)
        painter.drawLine(13, tail, 13, tip)
        painter.drawLine(8, wings, 13, tip); painter.drawLine(13, tip, 18, wings)
        tray = QPainterPath(QPointF(4, 15))
        tray.lineTo(4, 22); tray.lineTo(22, 22); tray.lineTo(22, 15)
        painter.drawPath(tray)
    elif symbol == 'question':
        painter.drawEllipse(QRectF(2, 2, 22, 22))
        curve = QPainterPath(QPointF(9, 9))
        curve.cubicTo(9, 4, 18, 5, 17, 10)
        curve.cubicTo(17, 13, 13, 13, 13, 16)
        painter.drawPath(curve)
        painter.drawPoint(13, 20)
    elif symbol == 'info':
        painter.drawEllipse(QRectF(3, 3, 20, 20))
        painter.drawPoint(13, 8)
        painter.drawLine(13, 12, 13, 18)
    elif symbol == 'trace':
        painter.drawArc(QRectF(3, 3, 20, 20), 20 * 16, 300 * 16)
        painter.drawLine(13, 7, 13, 13); painter.drawLine(13, 13, 18, 15)
        painter.drawLine(3, 11, 3, 4); painter.drawLine(3, 11, 9, 11)
    elif symbol == 'target':
        painter.drawEllipse(QPointF(12, 14), 9, 9)
        painter.drawEllipse(QPointF(12, 14), 4, 4)
        painter.drawLine(12, 14, 23, 3)
        painter.drawLine(23, 3, 23, 8); painter.drawLine(23, 3, 18, 3)
    elif symbol == 'edit':
        pencil = QPainterPath(QPointF(4, 22))
        pencil.lineTo(5, 16); pencil.lineTo(17, 4); pencil.lineTo(22, 9)
        pencil.lineTo(10, 21); pencil.closeSubpath()
        painter.drawPath(pencil)
        painter.drawLine(15, 6, 20, 11)
    elif symbol == 'eraser':
        eraser = QPainterPath(QPointF(4, 16))
        eraser.lineTo(15, 5); eraser.lineTo(22, 12); eraser.lineTo(12, 22)
        eraser.lineTo(10, 22); eraser.closeSubpath()
        painter.drawPath(eraser)
        painter.drawLine(9, 11, 16, 18)
        painter.drawLine(12, 22, 23, 22)
    elif symbol == 'trash':
        painter.drawLine(4, 6, 22, 6)
        painter.drawLine(10, 3, 16, 3)
        painter.drawRoundedRect(QRectF(7, 6, 12, 17), 2, 2)
        painter.drawLine(11, 10, 11, 19); painter.drawLine(15, 10, 15, 19)
    elif symbol == 'research':
        painter.drawEllipse(QRectF(7, 3, 16, 16))
        painter.drawLine(9, 17, 3, 23)
        star = QPainterPath(QPointF(15, 7))
        for point in ((16.2, 9.8), (19, 11), (16.2, 12.2), (15, 15),
                      (13.8, 12.2), (11, 11), (13.8, 9.8)):
            star.lineTo(*point)
        star.closeSubpath()
        painter.drawPath(star)
    elif symbol == 'settings':
        center = QPointF(13, 13)
        painter.drawEllipse(center, 7, 7)
        painter.drawEllipse(center, 2.5, 2.5)
        for index in range(8):
            angle = index * pi / 4
            painter.drawLine(QPointF(13 + 8 * cos(angle), 13 + 8 * sin(angle)),
                             QPointF(13 + 11 * cos(angle), 13 + 11 * sin(angle)))


def draw_naruto_symbol(painter, symbol):
    if symbol == "paper":
        # Reading: a rolled mission scroll.
        painter.save()
        painter.translate(13, 13)
        painter.rotate(-42)
        painter.drawRoundedRect(QRectF(-11, -5, 22, 10), 3, 3)
        painter.drawEllipse(QRectF(6, -5, 5, 10))
        painter.drawLine(-2, -5, -2, 5)
        painter.drawLine(1, -5, 1, 5)
        painter.drawLine(0, 5, 3, 8)
        painter.restore()
    elif symbol == "library":
        # Library: the Leaf Village forehead protector.
        painter.drawRoundedRect(QRectF(2, 7, 22, 13), 3, 3)
        painter.drawLine(5, 7, 5, 20); painter.drawLine(21, 7, 21, 20)
        leaf = QPainterPath(QPointF(8, 14))
        leaf.cubicTo(10, 10, 16, 10, 18, 13)
        leaf.cubicTo(19, 16, 15, 18, 12, 16)
        leaf.cubicTo(10, 14, 13, 12, 15, 14)
        painter.drawPath(leaf)
        painter.drawLine(8, 14, 6, 17)
    elif symbol == "research":
        # Research: an eye with three distinct Sharingan marks.
        eye = QPainterPath(QPointF(2, 13))
        eye.quadTo(13, 2, 24, 13)
        eye.quadTo(13, 24, 2, 13)
        painter.drawPath(eye)
        painter.drawEllipse(QRectF(8, 8, 10, 10))
        painter.drawEllipse(QRectF(11, 11, 4, 4))
        for x, y in ((13, 9), (9, 16), (18, 16)):
            painter.drawEllipse(QRectF(x - 0.8, y - 0.8, 1.6, 1.6))
    elif symbol == "skills":
        # Skill creation: paired fingers forming a hand seal.
        seal = QPainterPath(QPointF(7, 23))
        seal.lineTo(7, 10); seal.quadTo(7, 8, 9, 8)
        seal.quadTo(11, 8, 11, 10); seal.lineTo(11, 3)
        seal.quadTo(11, 1, 13, 1); seal.quadTo(15, 1, 15, 3)
        seal.lineTo(15, 10); seal.quadTo(15, 8, 17, 8)
        seal.quadTo(19, 8, 19, 10); seal.lineTo(19, 23)
        painter.drawPath(seal)
        painter.drawLine(7, 17, 19, 17)
        painter.drawLine(7, 21, 19, 21)
        painter.drawLine(4, 12, 7, 15); painter.drawLine(22, 12, 19, 15)
    elif symbol == "settings":
        # Restore the original four-point shuriken for system settings.
        blade = QPainterPath(QPointF(13, 2))
        blade.quadTo(16, 10, 24, 13)
        blade.quadTo(16, 16, 13, 24)
        blade.quadTo(10, 16, 2, 13)
        blade.quadTo(10, 10, 13, 2)
        painter.drawPath(blade)
        painter.drawEllipse(QRectF(10, 10, 6, 6))


def draw_naruto_topic(painter):
    body = QPainterPath(QPointF(7, 7))
    body.cubicTo(2, 12, 3, 22, 8, 24)
    body.quadTo(13, 25, 18, 24)
    body.cubicTo(23, 22, 24, 12, 19, 7)
    body.closeSubpath()
    painter.fillPath(body, QColor("#ff9954"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#a75a32"))
    painter.drawRoundedRect(QRectF(7, 2, 12, 4), 1, 1)

    rope = QPainterPath(QPointF(6, 8))
    rope.quadTo(14, 5, 21, 8)
    rope.quadTo(24, 10, 23, 15)
    painter.strokePath(rope, QPen(QColor("#fff0d6"), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))

    seal = QPainterPath(QPointF(13, 10))
    seal.lineTo(18, 16)
    seal.lineTo(13, 22)
    seal.lineTo(8, 16)
    seal.closeSubpath()
    seal.moveTo(13, 10)
    seal.lineTo(13, 21)
    seal.moveTo(10, 17)
    seal.lineTo(16, 17)
    painter.strokePath(seal, QPen(QColor("#382216"), 1.3))


def menu_symbol_icon(symbol, *, color="#a6b8ce", size=26):
    """Use the same theme-colored artwork in menus and the fixed rail."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 26, size / 26)
    draw_symbol(painter, symbol, QColor(theme_color(color)))
    painter.end()
    return QIcon(pixmap)


class WorkRailButton(QToolButton):
    ICON_SIZE = 21

    def __init__(self, symbol, label, parent=None):
        super().__init__(parent)
        self.symbol = symbol
        self.setObjectName("WorkRailButton")
        self.setFixedSize(38, 38)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(label)
        self.setAccessibleName(label)
        self.setProperty("active", False)

    def set_active(self, active):
        if self.property("active") == active:
            return
        self.setProperty("active", active)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate((self.width() - self.ICON_SIZE) / 2,
                          (self.height() - self.ICON_SIZE) / 2)
        painter.scale(self.ICON_SIZE / 26, self.ICON_SIZE / 26)
        draw_symbol(painter, self.symbol,
                    QColor(theme_color('#66ddda' if self.property('active') else '#a6b8ce')))
        painter.end()
