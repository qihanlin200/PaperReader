"""Topic navigation in the research workspace."""
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHeaderView, QStyledItemDelegate, QTreeWidget

from lumileaf.ui.theme import theme_color
from lumileaf.ui.typography import font_pixels, pixels


def ink(text, opacity=1):
    color = QColor(theme_color(text))
    color.setAlphaF(opacity)
    return color


class TopicRowSize(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(0, pixels(32 if index.parent().isValid() else 42))


class ResearchTopicTree(QTreeWidget):
    """Top-level rows index the project array even when a session is selected."""
    def __init__(self):
        super().__init__()
        self.setObjectName("ResearchTopicList")
        self.setAccessibleName("课题与会话")
        self.setHeaderHidden(True)
        self.setColumnCount(2)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.setColumnWidth(1, 28)
        self.setIndentation(20)
        self.setItemDelegate(TopicRowSize(self))
        self.setMouseTracking(True)
        self.setExpandsOnDoubleClick(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QTreeWidget.ScrollMode.ScrollPerPixel)
        self._before_search = None

    def filter_titles(self, text):
        words = text.casefold().split()
        if not words and self._before_search is None:
            return self.topLevelItemCount() > 0
        if words and self._before_search is None:
            topics = (self.topLevelItem(i) for i in range(self.topLevelItemCount()))
            self._before_search = {t.data(0, Qt.ItemDataRole.UserRole) for t in topics if t.isExpanded()}
        found = False
        for i in range(self.topLevelItemCount()):
            topic = self.topLevelItem(i)
            title = topic.text(0).casefold()
            matches_topic = all(word in title for word in words)
            matches_session = False
            for j in range(topic.childCount()):
                child = topic.child(j)
                combined = title + " " + child.text(0).casefold()
                match = matches_topic or all(word in combined for word in words)
                child.setHidden(not match)
                matches_session |= match
            topic.setHidden(not (matches_topic or matches_session))
            found |= not topic.isHidden()
            if words and not matches_topic and matches_session:
                topic.setExpanded(True)
            elif not words and self._before_search is not None:
                was_expanded = topic.data(0, Qt.ItemDataRole.UserRole) in self._before_search
                topic.setExpanded(was_expanded or i == self.currentRow())
        if not words:
            self._before_search = None
        return found

    def mousePressEvent(self, event):
        # Context menus must not switch the selected conversation.
        if event.button() == Qt.MouseButton.RightButton:
            event.accept()
            return
        # A topic opens its remembered session. Do not let Qt subsequently select
        # the parent cell over the session selected by currentItemChanged.
        point = event.position().toPoint()
        item = self.itemAt(point)
        if (event.button() == Qt.MouseButton.LeftButton and item and not item.parent()
                and point.x() >= self.indentation()):
            current = self.currentItem()
            if current and current.parent() is item:
                item.setExpanded(True)
                self.scrollToItem(current)
            else:
                self.setCurrentItem(item)
            event.accept()
            return
        super().mousePressEvent(event)

    def currentRow(self):
        item = self.currentItem()
        return self.indexOfTopLevelItem(item.parent() or item) if item else -1

    def setCurrentRow(self, row):
        self.setCurrentItem(self.topLevelItem(row))

    def drawRow(self, painter, option, index):
        # Paint the full row once, across the branch, title and trailing action columns.
        item = self.itemFromIndex(index)
        rect = QRectF(option.rect)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        hover = self.viewport().underMouse() and rect.contains(
            self.viewport().mapFromGlobal(self.cursor().pos()))
        if item.parent() is None:
            self.paint_topic(painter, rect, item, hover)
        else:
            self.paint_session(painter, rect, item, hover)
        painter.restore()

    def paint_topic(self, painter, rect, topic, hover):
        active = self.indexOfTopLevelItem(topic) == self.currentRow()
        expanded = topic.isExpanded()
        y = rect.center().y()
        painter.setPen(Qt.PenStyle.NoPen)
        if hover or topic.isSelected() or (active and not expanded):
            painter.setBrush(ink("#172c38" if active else "#e4ebf5", .8 if active else .05))
            painter.drawRoundedRect(rect.adjusted(0, 4, 0, -4), 7, 7)
        painter.setPen(QPen(ink("#91aabd"), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.save()
        painter.translate(self.indentation() / 2, y)
        if expanded:
            painter.rotate(90)
        painter.drawPolyline([QPointF(-1.5, -3), QPointF(1.5, 0), QPointF(-1.5, 3)])
        painter.restore()

        painter.save()
        painter.translate(23, y - 8)
        folder = QPainterPath(QPointF(0, 4))
        folder.quadTo(0, 2, 2, 2)
        folder.lineTo(6, 2)
        folder.lineTo(8, 4)
        folder.lineTo(14, 4)
        folder.quadTo(16, 4, 16, 6)
        folder.lineTo(16, 13)
        folder.quadTo(16, 15, 14, 15)
        folder.lineTo(2, 15)
        folder.quadTo(0, 15, 0, 13)
        folder.closeSubpath()
        tone = "#66ddda" if active else "#91aabd"
        painter.setPen(QPen(ink(tone), 1.35))
        painter.setBrush(ink(tone, .25 if active else .06))
        painter.drawPath(folder)
        painter.restore()

        font = self.font()
        font.setPixelSize(font_pixels(14))
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(ink("#eaf4ff" if active else "#e4ebf5"))
        metrics = QFontMetrics(font)
        title_rect = rect.adjusted(48, 0, -self.columnWidth(1) - 4, 0)
        title = metrics.elidedText(topic.text(0), Qt.TextElideMode.ElideRight, int(title_rect.width()))
        painter.drawText(title_rect, Qt.AlignmentFlag.AlignVCenter, title)
        count = str(topic.childCount())
        font.setPixelSize(font_pixels(12))
        font.setBold(False)
        painter.setFont(font)
        badge_width = QFontMetrics(font).horizontalAdvance(count) + 10
        badge_height = pixels(17)
        badge_left = title_rect.left() + metrics.horizontalAdvance(title) + 7
        if badge_left + badge_width <= title_rect.right():
            badge = QRectF(badge_left, y - badge_height / 2, badge_width, badge_height)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(ink("#91aabd", .1))
            painter.drawRoundedRect(badge, 5, 5)
            painter.setPen(ink("#91aabd"))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, count)

    def paint_session(self, painter, rect, item, hover):
        selected = item.isSelected()
        painter.setPen(Qt.PenStyle.NoPen)
        line = QRectF(31, rect.y(), 1, rect.height())
        painter.fillRect(line, ink("#91aabd", .2))
        if selected or hover:
            painter.setBrush(ink("#172c38") if selected else ink("#e4ebf5", .05))
            painter.drawRoundedRect(rect.adjusted(39, 1, 0, -1), 6, 6)
        if selected:
            painter.setBrush(ink("#66ddda"))
            painter.drawRoundedRect(line.adjusted(-1, 6, 1, -6), 1.5, 1.5)
        font = self.font()
        font.setPixelSize(font_pixels(13))
        font.setBold(selected)
        painter.setFont(font)
        painter.setPen(ink("#8ce9e6" if selected else "#e4ebf5", 1 if selected or hover else .78))
        text = rect.adjusted(49, 0, -8, 0)
        title = QFontMetrics(font).elidedText(item.text(0), Qt.TextElideMode.ElideRight, int(text.width()))
        painter.drawText(text, Qt.AlignmentFlag.AlignVCenter, title)
