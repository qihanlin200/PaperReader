"""Centered question markers, horizontally scrollable without a visible scrollbar."""
from PySide6.QtCore import QEvent, QEasingCurve, QPoint, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QCursor, QPainter
from PySide6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QScrollArea, QWidget

from paperreader.ui.theme import theme_color


class QuestionMarker(QPushButton):
    def __init__(self, navigation, index):
        super().__init__(navigation.widget())
        self.navigation = navigation
        self.index = index
        self.diameter = 4.5
        self.tint = 0.0
        self.keyboard_focus = False
        self.setObjectName('QuestionMarker')
        self.setFixedSize(22, 28)

    def focusInEvent(self, event):
        self.keyboard_focus = event.reason() in (
            Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):
        self.keyboard_focus = False
        super().focusOutEvent(event)
        self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.navigation.set_hover(self.index)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        if self.navigation.hovered == self.index:
            self.navigation.set_hover(None)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        base = QColor(theme_color('#66ddda'))
        lighter = QColor(theme_color('#8ce9e6'))
        tint = self.tint
        color = QColor(round(base.red() * (1 - tint) + lighter.red() * tint),
                       round(base.green() * (1 - tint) + lighter.green() * tint),
                       round(base.blue() * (1 - tint) + lighter.blue() * tint))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        diameter = self.diameter
        circle = QRectF((self.width() - diameter) / 2, (self.height() - diameter) / 2,
                        diameter, diameter)
        painter.drawEllipse(circle)
        if self.keyboard_focus and self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(lighter)
            painter.drawEllipse(circle.adjusted(-2, -2, 2, 2))


class QuestionNavigation(QScrollArea):
    selected = Signal(int)
    contextRequested = Signal(int, QPoint)

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFixedHeight(32)
        self.setMinimumWidth(20)
        self.items = []; self.current = -1
        self.hovered = None
        self.context = None
        self.viewport().installEventFilter(self)
        content = QWidget(); self.row = QHBoxLayout(content)
        self.row.setContentsMargins(0, 0, 0, 0); self.row.setSpacing(2)
        self.row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setWidget(content)
        self.latest_scroll = QTimer(self, interval=0, singleShot=True)
        self.latest_scroll.timeout.connect(self.scroll_to_latest)
        self.visual_animation = QVariantAnimation(self)
        self.visual_animation.setDuration(180)
        self.visual_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.visual_animation.setStartValue(0.0)
        self.visual_animation.setEndValue(1.0)
        self.visual_animation.valueChanged.connect(self._advance_visuals)
        self._visual_start = []
        self._visual_targets = []

    def update_questions(self, questions, *, context=None):
        if questions == self.items and context == self.context: return
        self.visual_animation.stop()
        self.context = context
        self.items = list(questions); self.current = len(questions)-1
        self.hovered = None
        while self.row.count():
            item = self.row.takeAt(0)
            if item.widget(): item.widget().deleteLater()
        for index, text in enumerate(questions):
            button = QuestionMarker(self, index)
            button.setToolTip(f'问题 {index+1}：{text}')
            button.setAccessibleName(f'跳到问题 {index+1}：{text}')
            button.clicked.connect(lambda _, i=index: self.choose(i))
            button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda pos, i=index, b=button: self.contextRequested.emit(i, b.mapToGlobal(pos)))
            self.row.addWidget(button)
        self.widget().setMinimumWidth(max(0, len(questions)*24))
        self._update_visuals(animate=False)
        self.latest_scroll.start()

    def _markers(self):
        return [self.row.itemAt(i).widget() for i in range(self.row.count())]

    def _target_visuals(self):
        targets = []
        for index in range(self.row.count()):
            distance = abs(index - self.hovered) if self.hovered is not None else None
            diameter = 17.0 if index == self.current or distance == 0 else (
                10.5 if distance == 1 else 6.5 if distance == 2 else 4.5)
            tint = 0.0 if index == self.current else (
                1.0 if distance == 0 else .6 if distance == 1 else .25 if distance == 2 else 0.0)
            targets.append((diameter, tint))
        return targets

    def _update_visuals(self, *, animate=True):
        markers = self._markers()
        targets = self._target_visuals()
        if not animate:
            self.visual_animation.stop()
            for marker, (diameter, tint) in zip(markers, targets):
                marker.diameter = diameter
                marker.tint = tint
                marker.update()
            return
        starts = [(marker.diameter, marker.tint) for marker in markers]
        if starts == targets:
            return
        self.visual_animation.stop()
        self._visual_start = starts
        self._visual_targets = targets
        self.visual_animation.start()

    def _advance_visuals(self, progress):
        for marker, start, target in zip(self._markers(), self._visual_start, self._visual_targets):
            marker.diameter = start[0] + (target[0] - start[0]) * progress
            marker.tint = start[1] + (target[1] - start[1]) * progress
            marker.update()

    def set_hover(self, index):
        if index == self.hovered:
            return
        self.hovered = index
        self._update_visuals()

    def eventFilter(self, watched, event):
        if watched is self.viewport() and event.type() == QEvent.Type.Leave:
            self.set_hover(None)
        return super().eventFilter(watched, event)

    def _sync_hover_from_cursor(self):
        widget = QApplication.widgetAt(QCursor.pos())
        self.set_hover(widget.index if isinstance(widget, QuestionMarker)
                       and widget.navigation is self else None)

    def scroll_to_latest(self):
        bar = self.horizontalScrollBar()
        bar.setValue(bar.maximum())

    def choose(self, index):
        self.latest_scroll.stop()
        self.current = index
        self._update_visuals()
        self.ensureWidgetVisible(self.row.itemAt(index).widget(), 8, 0)
        self.selected.emit(index)

    def wheelEvent(self, event):
        self.latest_scroll.stop()
        pixels, angles = event.pixelDelta(), event.angleDelta()
        delta = pixels.x() or pixels.y() or angles.x() or angles.y()
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()-delta)
        QTimer.singleShot(0, self._sync_hover_from_cursor)
        event.accept()
