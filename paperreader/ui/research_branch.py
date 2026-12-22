"""Expandable branch rows with a continuous, theme-aware execution rail."""
from html import escape

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QVBoxLayout, QWidget

from paperreader.services.themes import THEME_ROOT
from .research_path import MARKS, WAITING, color
from .theme import current_theme
from .work_rail import draw_symbol


SHARINGAN_ASSETS = THEME_ROOT / "naruto"


def paint_sharingan(painter, pixmap, rect):
    painter.save()
    clip = QPainterPath()
    clip.addEllipse(rect)
    painter.setClipPath(clip)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawPixmap(rect.adjusted(-1.1, -1.1, 1.1, 1.1), pixmap, QRectF(pixmap.rect()))
    painter.restore()


class BranchHeader(QAbstractButton):
    """The whole heading toggles its contents, including the timeline marker."""

    def __init__(self, parent):
        super().__init__(parent)
        self.node = {}
        self.opened = self.selected = False
        self.pulse = None
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def bind(self, node, selected, opened):
        self.node, self.selected, self.opened = node, selected, opened
        description = " · ".join(v for v in (node.get("label"), node["title"], node.get("agent"),
                                              node["status"], node.get("detail")) if v)
        self.setToolTip(escape(description))
        self.setAccessibleName(("收起 " if opened else "展开 ") + description)
        self.setFixedHeight(max(40 if node.get("grouped") else 45, self.fontMetrics().height() + 19))
        self.update()

    def event(self, event):
        if event.type() in (QEvent.Type.Enter, QEvent.Type.Leave, QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.parentWidget().update()
        return super().event(event)

    def paintEvent(self, event):
        node = self.node
        status = node["status"]
        batch = node.get("batch")
        muted, accent = color("#a6b8ce"), color("#66ddda")
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        y = self.height() / 2
        left = self.parentWidget().inset + (2 if batch else 9)
        x = self.width() - 15
        painter.setPen(QPen(muted, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        if self.opened:
            painter.drawLine(QPointF(x-3, y-1.5), QPointF(x, y+1.5))
            painter.drawLine(QPointF(x, y+1.5), QPointF(x+3, y-1.5))
        else:
            painter.drawLine(QPointF(x-1.5, y-3), QPointF(x+1.5, y))
            painter.drawLine(QPointF(x+1.5, y), QPointF(x-1.5, y+3))
        small = self.font()
        small.setPixelSize(max(11, small.pixelSize()-1))
        painter.setFont(small)
        painter.setPen(muted if batch or status in WAITING else accent)
        mark = "" if batch or status in (*WAITING, "执行中") else MARKS.get(status, "!") + " "
        label = mark + status
        right = x - 10 - painter.fontMetrics().horizontalAdvance(label)
        painter.drawText(QRectF(right, 0, x-right, self.height()), Qt.AlignmentFlag.AlignVCenter, label)
        if status == "执行中":
            dot = QPointF(right-8, y)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.pulse or accent)
            painter.drawEllipse(dot, 5.2, 5.2)
            painter.setBrush(accent)
            painter.drawEllipse(dot, 3, 3)
            right -= 15
        font = self.font()
        font.setBold(True)
        painter.setFont(font)
        if not batch:
            painter.setPen(muted if status in WAITING else color("#8ce9e6"))
            width = painter.fontMetrics().horizontalAdvance(node["label"]) + 1
            painter.drawText(QRectF(left, 0, width, self.height()), Qt.AlignmentFlag.AlignVCenter, node["label"])
            left += width + 6
        painter.setPen(muted if status in WAITING else color("#8ce9e6" if batch else "#eaf4ff"))
        available = max(0, right-left-5)
        title = painter.fontMetrics().elidedText(" ".join(node["title"].split()), Qt.TextElideMode.ElideRight, available)
        painter.drawText(QRectF(left, 0, available, self.height()), Qt.AlignmentFlag.AlignVCenter, title)


class TraceBlock(QWidget):
    """Heading and events share a single outline. The rail spans the full expanded height."""

    def __init__(self, parent, run_icon):
        super().__init__(parent)
        self.run_icon = run_icon
        self.first = self.last = self.dashed = False
        self.inset = 33
        self.header = BranchHeader(self)
        layout = QVBoxLayout(self)
        layout.setSpacing(0)
        layout.addWidget(self.header)

    def bind(self, node, selected, opened):
        self.header.bind(node, selected, opened)
        self.inset = 47 if node.get("grouped") else 33
        self.layout().setContentsMargins(0, 0, 0, 0 if node.get("batch") else 6)
        self.update()

    def paintEvent(self, event):
        button = self.header
        node = button.node
        if not node:
            return
        status = node["status"]
        active = status == "执行中"
        waiting = status in WAITING
        selected = button.selected or button.hasFocus() or button.underMouse()
        batch, leaf = node.get("batch"), node.get("grouped")
        x, y = 13, button.height()/2
        accent, muted, base = color("#66ddda"), color("#64768d"), color("#101824")
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(muted if self.dashed else accent, 1.6 if self.dashed else 2)
        if self.dashed:
            pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        if not self.first:
            painter.drawLine(QPointF(x, 0), QPointF(x, y))
        if not self.last:
            if not leaf and (active or status in ("已停止", "已中断", "失败")):
                painter.setPen(QPen(muted, 1.5, Qt.PenStyle.DashLine))
            painter.drawLine(QPointF(x, y), QPointF(x, self.height()))
        if leaf:
            fork = QPainterPath(QPointF(x, y-14))
            fork.quadTo(x, y, x+13, y)
            fork.lineTo(self.inset, y)
            painter.setPen(QPen(muted if waiting else accent, 1.5))
            painter.drawPath(fork)
            x += 22
        center = QPointF(x, y)
        if batch:
            painter.setBrush(color("#172c38") if selected else base)
            painter.setPen(QPen(accent if selected else color("#567089"), 1.4))
            painter.drawEllipse(center, 11, 11)
            painter.translate(x-8, y-8)
            painter.scale(16/26, 16/26)
            draw_symbol(painter, "branch", accent)
            return
        self.paint_marker(painter, center, 7.5 if leaf else 9, status, accent, base)
        rect = QRectF(self.inset+.7, .7, self.width()-self.inset-1.4, self.height()-7.4)
        border = QPen(accent if selected or active else color("#567089" if waiting or button.opened else "#364458"),
                      1.4 if selected else 1)
        if waiting and not selected:
            border.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(border)
        painter.setBrush(base if waiting else color("#162130"))
        painter.drawRoundedRect(rect, 8, 8)
        if active or selected:
            painter.setClipRect(QRectF(0, 0, self.width(), button.height()))
            painter.setBrush(color("#172c38"))
            painter.drawRoundedRect(rect, 8, 8)

    def paint_marker(self, painter, center, radius, status, accent, base):
        active = status == "执行中"
        done = status in ("已完成", "已复用")
        if active:
            halo = QRadialGradient(center, radius+4)
            halo.setColorAt(0.6, self.header.pulse or accent)
            halo.setColorAt(1, Qt.GlobalColor.transparent)
            painter.setBrush(halo)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(center, radius+4, radius+4)
            painter.setPen(QPen(accent, 1.2))
            painter.setBrush(base)
            painter.drawEllipse(center, radius+1.5, radius+1.5)
        if (done or active) and current_theme() == "naruto":
            movie = self.run_icon.movie
            pixmap = movie.currentPixmap() if active and movie else QPixmap()
            if pixmap.isNull():
                name = "active" if active else "done"
                pixmap = QPixmap(str(SHARINGAN_ASSETS / f"sharingan-{name}.png"))
            if not pixmap.isNull():
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(base)
                painter.drawEllipse(center, radius, radius)
                rect = QRectF(center.x()-radius, center.y()-radius, 2*radius, 2*radius)
                paint_sharingan(painter, pixmap, rect)
                return
        painter.setPen(QPen(color("#a6b8ce") if status in WAITING else accent, 1.5))
        painter.setBrush(accent if done else base)
        size = 5.5 if status in WAITING else radius-1
        painter.drawEllipse(center, size, size)
        if status not in WAITING:
            painter.setPen(base if done else accent)
            painter.drawText(QRectF(center.x()-9, center.y()-10, 18, 20), Qt.AlignmentFlag.AlignCenter,
                             "●" if active else MARKS.get(status, "!"))
