"""Native run timeline with a fixed export action."""
from datetime import datetime
from math import cos, tau
import re
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QMovie, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from lumileaf.ui.research_branch import SHARINGAN_ASSETS, TraceBlock, paint_sharingan
from lumileaf.ui.theme import current_theme, theme_color
from lumileaf.ui.work_rail import menu_symbol_icon


def text(value, style="", wrap=False):
    label = QLabel(value)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setObjectName(style)
    label.setWordWrap(wrap)
    return label


class TraceIcon(QLabel):
    def __init__(self, symbol, size):
        super().__init__()
        self.symbol = symbol
        self.active = False
        self.setFixedSize(size, size)
        self.refresh()

    def refresh(self):
        ink = "#66ddda" if self.active else "#a6b8ce"
        self.setPixmap(menu_symbol_icon(self.symbol, color=ink).pixmap(self.size()))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.StyleChange:
            self.refresh()


BREATH_FRAMES = 34


def breath_color(phase):
    brightness = (1 - cos(tau * phase / BREATH_FRAMES)) / 2
    color = QColor(theme_color("#66ddda"))
    color.setAlphaF(0.25 + 0.73 * brightness)
    return color


class TimelineMarker(QWidget):
    phase = 0
    def __init__(self, state, first, last):
        super().__init__()
        self.state, self.first, self.last = state, first, last
        self.movie = None
        self.setFixedWidth(24)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        accent = QColor(theme_color("#66ddda"))
        muted = QColor(theme_color("#64768d"))
        dark = QColor(theme_color("#101824"))
        x, y = 12, 22
        for endpoint, enabled, completed in ((0, not self.first, self.state != "terminal"),
                                             (self.height(), not self.last, self.state == "done")):
            if enabled:
                painter.setPen(QPen(accent if completed else muted, 2))
                painter.drawLine(QPointF(x, y), QPointF(x, endpoint))
        if self.state in ("active", "done") and current_theme() == "naruto":
            name = "active" if self.state == "active" else "done"
            pixmap = self.movie.currentPixmap() if self.state == "active" and self.movie else QPixmap()
            if pixmap.isNull():
                pixmap = QPixmap(str(SHARINGAN_ASSETS / f"sharingan-{name}.png"))
            if not pixmap.isNull():
                paint_sharingan(painter, pixmap, QRectF(x - 9, y - 9, 18, 18))
                return
        dot = breath_color(self.phase) if self.state == "active" else accent
        painter.setPen(QPen(muted if self.state == "terminal" else dot, 2))
        painter.setBrush(accent if self.state == "done" else dark)
        painter.drawEllipse(QPointF(x, y), 7, 7)
        if self.state == "active":
            painter.setBrush(dot)
            painter.drawEllipse(QPointF(x, y), 3, 3)
        elif self.state == "done":
            painter.setPen(QPen(dark, 1.6))
            painter.drawLine(QPointF(x - 3, y), QPointF(x - 1, y + 2))
            painter.drawLine(QPointF(x - 1, y + 2), QPointF(x + 4, y - 3))


class TraceBreathingFrame(QFrame):
    running = False
    phase = 0

    clicked = Signal()

    def mousePressEvent(self, event):
        if self.focusPolicy() == Qt.FocusPolicy.StrongFocus and event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if (self.focusPolicy() == Qt.FocusPolicy.StrongFocus and event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.position().toPoint())):
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.running:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(breath_color(self.phase), 1.5))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 9, 9)


class TracePulse(QWidget):
    animation_frame = Signal()
    def __init__(self):
        super().__init__()
        self.movie = None
        self.setFixedSize(24, 20)
        self.phase = 0
        self.running = False

    def on_movie_frame(self, _frame):
        self.update()
        self.animation_frame.emit()

    def sync_movie(self):
        enabled = self.running and self.isVisible() and current_theme() == "naruto"
        if enabled and self.movie is None:
            self.movie = QMovie(str(SHARINGAN_ASSETS / "sharingan.gif"), parent=self)
            self.movie.frameChanged.connect(self.on_movie_frame)
        if self.movie is not None:
            if enabled and self.movie.state() != QMovie.MovieState.Running:
                self.movie.start()
            elif not enabled:
                self.movie.stop()

    def event(self, event):
        result = super().event(event)
        if event.type() in (QEvent.Type.Show, QEvent.Type.Hide, QEvent.Type.StyleChange):
            self.sync_movie()
        return result

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if current_theme() == "naruto":
            pixmap = self.movie.currentPixmap() if self.running and self.movie else QPixmap()
            if pixmap.isNull():
                pixmap = QPixmap(str(SHARINGAN_ASSETS / "sharingan-done.png"))
            if not pixmap.isNull():
                paint_sharingan(painter, pixmap, QRectF(2, 0, 20, 20))
                return
        color = QColor(theme_color("#66ddda" if self.running else "#a6b8ce"))
        painter.setPen(QPen(color, 1.6))
        path = QPainterPath(QPointF(1, 10))
        for x, y in ((6, 10), (9, 4), (12, 16), (15, 7), (18, 10), (23, 10)):
            path.lineTo(x, y)
        painter.drawPath(path)
        if self.running:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawEllipse(path.pointAtPercent(self.phase / 24), 2.2, 2.2)
        painter.end()


class ResearchTrace(QWidget):
    toggle_requested = Signal(int)
    model_requested = Signal(int)
    export_requested = Signal()
    node_requested = Signal(str)
    mode_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("ResearchTimeline")
        self.snapshot = None
        self.rows = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(9)
        self.header = TraceBreathingFrame()
        self.header.setObjectName("TraceRunHeader")
        row = QHBoxLayout(self.header)
        row.setContentsMargins(10, 8, 10, 8)
        self.run_icon = TracePulse()
        self.run_icon.animation_frame.connect(self.update_active_marker)
        row.addWidget(self.run_icon)
        self.run_label = text("", "TraceTitle")
        row.addWidget(self.run_label)
        self.run_status = text("", "TraceStatus")
        row.addWidget(self.run_status, 1)
        self.elapsed = text("", "TraceDuration")
        row.addWidget(self.elapsed)
        self.info = TraceIcon("info", 16)
        row.addWidget(self.info)
        layout.addWidget(self.header)
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.header.setAccessibleName("展开或收起运行摘要")
        self.run_note = text("", "TraceMuted", True)
        self.run_note.hide()
        self.header.clicked.connect(lambda: self.run_note.setVisible(self.run_note.isHidden()))
        layout.addWidget(self.run_note)
        self.controls = QFrame()
        self.controls.setObjectName("TraceModes")
        modes = QHBoxLayout(self.controls)
        modes.setContentsMargins(3, 3, 3, 3)
        modes.setSpacing(2)
        self.by_branch, self.by_time = QPushButton("按分支"), QPushButton("按时间")
        for control in (self.by_time, self.by_branch):
            control.setObjectName("TraceMode")
            control.setCheckable(True)
            control.setAutoExclusive(True)
            modes.addWidget(control)
            control.clicked.connect(self.mode_changed)
        self.by_time.setChecked(True)
        self.by_branch.toggled.connect(self.refresh_icons)
        self.by_time.toggled.connect(self.refresh_icons)
        self.refresh_icons()
        self.batches = {}
        self.folded = set()
        layout.addWidget(self.controls)
        self.headers = {}
        self.open_nodes = set()
        self.path_snapshot = None
        self.path_run = None
        self.path_focus = None
        self.manual = False
        self.jump = QTimer(self)
        self.jump.setSingleShot(True)
        self.jump.timeout.connect(self.reveal_selection)
        self.anchor = None
        self.restore_timer = QTimer(self)
        self.restore_timer.setSingleShot(True)
        self.restore_timer.timeout.connect(self.restore_anchor)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("TraceScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        panel = QWidget()
        self.events_layout = QVBoxLayout(panel)
        self.events_layout.setContentsMargins(0, 0, 1, 0)
        self.events_layout.setSpacing(0)
        self.running_rows = []
        self.empty = text("暂无执行记录。", "TraceMuted", True)
        self.events_layout.addWidget(self.empty)
        self.events_layout.addStretch()
        self.scroll.setWidget(panel)
        self.follow_timer = QTimer(self)
        self.follow_timer.setInterval(16)
        self.follow_timer.timeout.connect(self.follow_latest)
        self.following = True
        self.follow_step = False
        bar = self.scroll.verticalScrollBar()
        bar.sliderPressed.connect(self.pause_following)
        bar.valueChanged.connect(self.scroll_position_changed)
        bar.rangeChanged.connect(self.scroll_range_changed)
        layout.addWidget(self.scroll, 1)
        self.export = QPushButton(menu_symbol_icon("download"), "导出 Trace")
        self.export.setObjectName("TraceExport")
        self.export.clicked.connect(self.export_requested)
        layout.addWidget(self.export)
        self.clock = QTimer(self)
        self.clock.setInterval(55)
        self.clock.timeout.connect(self.update_clock)
        self.started = None
        self.ended = None
        self.show_events("", "", [])

    def refresh_icons(self):
        for button, symbol in ((self.by_branch, "branch"), (self.by_time, "clock")):
            ink = "#66ddda" if button.isChecked() else "#a6b8ce"
            button.setIcon(menu_symbol_icon(symbol, color=ink))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.StyleChange and hasattr(self, "by_time"):
            self.refresh_icons()
            if hasattr(self, "export"):
                self.export.setIcon(menu_symbol_icon("download"))

    def update_active_marker(self):
        for row in self.running_rows:
            row.marker.movie = self.run_icon.movie
            row.marker.update()

    def hideEvent(self, event):
        self.clock.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self.run_icon.running:
            self.clock.start()
            self.update_clock()

    def update_clock(self):
        self.run_icon.phase = (self.run_icon.phase + 1) % 24
        self.run_icon.update()
        if self.header.running:
            phase = self.header.phase = (self.header.phase + 1) % BREATH_FRAMES
            self.header.update()
            pulse = breath_color(phase)
            for button in self.headers.values():
                if button.isVisible() and button.node.get("status") == "执行中":
                    button.pulse = pulse
                    button.parentWidget().update(button.geometry())
            for row in self.running_rows:
                row.marker.phase = row.tile.phase = phase
                row.marker.update()
                row.tile.update()
        if self.started is not None:
            now = self.ended or datetime.now(tz=self.started.tzinfo)
            seconds = max(0, int((now - self.started).total_seconds()))
            hours, remainder = divmod(seconds, 3600)
            minutes, seconds = divmod(remainder, 60)
            self.elapsed.setText(f"{hours:02d}:{minutes:02d}:{seconds:02d}")

    def scroll_position_changed(self, value):
        if self.follow_step or (self.by_branch.isChecked() and self.path_snapshot and self.path_snapshot[0]):
            return
        self.following = value == self.scroll.verticalScrollBar().maximum()
        if not self.following:
            self.follow_timer.stop()

    def scroll_range_changed(self, _minimum, _maximum):
        if self.following and not self.follow_timer.isActive():
            self.follow_timer.start()

    def pause_following(self):
        self.following = False
        self.follow_timer.stop()
        self.jump.stop()

    def pin(self, widget, index=None):
        """Keep a clicked header or event at its viewport position across Qt relayout."""
        self.pause_following()
        if widget and widget.isVisible():
            y = widget.mapTo(self.scroll.viewport(), widget.rect().topLeft()).y()
            self.anchor = (widget if index is None else None, index, y)

    def restore_anchor(self):
        if not self.anchor:
            return
        widget, index, y = self.anchor
        self.anchor = None
        if index is not None:
            widget = self.rows[index] if index < len(self.rows) else None
        bar = self.scroll.verticalScrollBar()
        if widget and widget.isVisible() and not bar.isSliderDown():
            self.events_layout.activate()
            offset = widget.mapTo(self.scroll.viewport(), widget.rect().topLeft()).y() - y
            self.follow_step = True
            try:
                bar.setValue(bar.value() + offset)
            finally:
                self.follow_step = False

    def follow_latest(self):
        bar = self.scroll.verticalScrollBar()
        if not self.following or bar.isSliderDown():
            self.follow_timer.stop()
            return
        remaining = bar.maximum() - bar.value()
        if remaining <= 0:
            self.follow_timer.stop()
            return
        self.follow_step = True
        try:
            bar.setValue(bar.value() + max(1, (remaining + 3) // 4))
        finally:
            self.follow_step = False

    def select_node(self, key, *, toggle=False):
        self.pause_following()
        if toggle:
            self.pin(self.headers.get(key))
        self.manual = True
        self.path_focus = key
        self.folded = {ids for ids in self.folded if key not in ids}
        if toggle and key in self.open_nodes:
            self.open_nodes.remove(key)
        else:
            self.open_nodes.add(key)
        if not toggle and not self.anchor:
            self.jump.start(0)

    def reveal_selection(self):
        if self.by_branch.isChecked():
            target = self.headers.get(self.path_focus) if self.manual else next(
                (b for key, b in self.headers.items() if key in self.open_nodes and b.isVisible()), None)
        else:
            target = next((self.rows[i] for i in reversed(self.time_order)
                           if self.rows[i].property("node") == self.path_focus), None)
        if target:
            self.scroll.ensureWidgetVisible(target, 0, 12)

    def toggle_batch(self, keys):
        self.pin(self.batches[keys].header)
        self.manual = True
        self.folded.symmetric_difference_update([keys])
        self.show_events(*self.snapshot, *self.timestamps, layers=self.path_snapshot[0],
                         owners=self.owners, run_id=self.path_run, time_order=self.time_order)

    def batch_block(self, layer):
        keys = tuple(n["id"] for n in layer)
        if keys not in self.batches:
            block = self.batches[keys] = TraceBlock(self.scroll.widget(), self.run_icon)
            block.header.clicked.connect(lambda: self.toggle_batch(keys))
        block = self.batches[keys]
        finished = sum(n["status"] in ("已完成", "已复用") for n in layer)
        count = f"{finished} / {len(layer)} 已完成"
        title = "并行任务" if any(n["agent"] == "交叉分析" for n in layer) else "并行取证"
        block.bind(dict(batch=True, title=title, status=count), False, keys not in self.folded)
        return block

    def arrange_events(self, layers, owners):
        nodes = [n for layer in layers for n in layer]
        grouped = bool(nodes) and self.by_branch.isChecked()
        self.controls.setVisible(bool(nodes))
        self.events_layout.setEnabled(False)
        try:
            groups = {}
            for i, row in enumerate(self.rows):
                key = owners.get(str(i))
                row.setProperty("node", key)
                row.tile.setProperty("branchSelected", bool(nodes and not grouped and key and self.path_focus == key))
                self.style_tile(row.tile, self.snapshot[2][i])
                groups.setdefault(key, []).append(row)
            blocks = []
            for layer in layers if grouped else []:
                collapsed = False
                if len(layer) > 1:
                    batch = self.batch_block(layer)
                    blocks.append(batch)
                    collapsed = not batch.header.opened
                for node in layer:
                    key = node["id"]
                    rows = groups.pop(key, [])
                    if collapsed:
                        for row in rows:
                            row.hide()
                        continue
                    if key not in self.headers:
                        block = TraceBlock(self.scroll.widget(), self.run_icon)
                        block.note = text("", "TraceMuted", True)
                        block.note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                        block.layout().addWidget(block.note)
                        self.headers[key] = block.header
                        block.header.clicked.connect(lambda checked=False, key=key: self.node_requested.emit(key))
                    block = self.headers[key].parentWidget()
                    blocks.append(block)
                    opened = key in self.open_nodes
                    block.bind(node, self.path_focus == key, opened)
                    show_note = opened and (bool(node.get("detail")) or not rows)
                    block.note.setVisible(show_note)
                    if show_note:
                        note = node.get("detail") or node["status"]
                        if node["status"] == "待执行":
                            note = "等待调度 · " + note
                        if node.get("reused_from"):
                            note += " · 来源 " + node["reused_from"][:8]
                        block.note.setText(note)
                        block.note.setContentsMargins(block.inset + 10, 6, 9, 8)
                    for i, row in enumerate(rows):
                        row.layout().setContentsMargins(block.inset + 9, 0, 9, 1)
                        row.divider.setVisible(i > 0)
                        position = 2 + i
                        if block.layout().indexOf(row) != position:
                            block.layout().insertWidget(position, row)
                        row.setVisible(opened)
            visible = set(blocks)
            for block in [*self.batches.values(), *(b.parentWidget() for b in self.headers.values())]:
                if block not in visible:
                    block.hide()
            pending = False
            for i, block in enumerate(blocks):
                node = block.header.node
                block.first, block.last = i == 0, i == len(blocks)-1
                block.dashed = pending or node["status"] in ("待执行", "未启动")
                if not node.get("grouped"):
                    pending = node["status"] in ("待执行", "未启动", "已停止", "已中断", "失败")
                if self.events_layout.indexOf(block) != i+1:
                    self.events_layout.insertWidget(i+1, block)
                block.show()
            rest = ([row for group in groups.values() for row in group] if grouped else
                    [self.rows[i] for i in self.time_order])
            for i, row in enumerate(rest):
                row.marker.first, row.marker.last = i == 0, i == len(rest)-1
                if self.events_layout.indexOf(row) != len(blocks)+i+1:
                    self.events_layout.insertWidget(len(blocks)+i+1, row)
                row.show()
            self.empty.setVisible(not nodes and not self.rows)
        finally:
            self.events_layout.setEnabled(True)
            self.events_layout.invalidate()
            if self.anchor:
                # Avoid measuring transient, compressed rows while the scroll area
                # still has the old content height.
                panel = self.scroll.widget()
                height = self.events_layout.heightForWidth(panel.width())
                panel.resize(panel.width(), max(self.scroll.viewport().height(), height))
                self.restore_timer.start(0)

    def show_events(self, label, status, events, started="", ended="", *, layers=(), owners=None,
                    run_id=None, totals=None, time_order=None):
        owners = owners or {}
        identifier = run_id or label
        if identifier != self.path_run:
            self.restore_timer.stop()
            self.anchor = None
            self.path_run = identifier
            self.run_note.hide()
            self.folded.clear()
            for block in self.batches.values():
                block.hide()
                block.deleteLater()
            self.batches.clear()
            self.manual = False
            self.path_focus = None
            self.open_nodes.clear()
            self.path_snapshot = None
            self.snapshot = None
            self.jump.stop()
        if layers and not self.manual:
            self.open_nodes = {n["id"] for layer in layers for n in layer if n["status"] == "执行中"}
            if not self.open_nodes:
                self.open_nodes = {owners.get(str(len(events)-1), "plan")}
        self.time_order = tuple(range(len(events)) if time_order is None else time_order)
        layout_state = (layers, self.time_order, self.by_branch.isChecked(), self.path_focus,
                        frozenset(self.open_nodes), frozenset(self.folded))
        events = tuple(events)
        snapshot = (label, status, events)
        if snapshot == self.snapshot and layout_state == self.path_snapshot:
            return
        bar = self.scroll.verticalScrollBar()
        same_run = self.snapshot is not None and self.snapshot[0] == label
        previous = self.snapshot[2] if same_run else ()
        if same_run and self.manual and not self.anchor and self.by_branch.isChecked() and not self.jump.isActive():
            header = self.headers.get(self.path_focus)
            if header and not header.visibleRegion().isEmpty():
                self.pin(header)
            else:
                # A different branch may receive new events above the one being read.
                for index, row in enumerate(self.rows):
                    if row.isVisible() and not row.visibleRegion().isEmpty():
                        self.pin(row, index)
                        break
        if not same_run:
            self.following = True
        if layers and self.by_branch.isChecked():
            self.following = False
        elif self.path_snapshot and self.path_snapshot[2] and not self.manual:
            self.following = True
        self.snapshot = snapshot
        self.timestamps = started, ended
        self.owners = owners
        self.header.setVisible(bool(label))
        self.export.setVisible(bool(label))
        self.empty.setVisible(not events)
        self.run_label.setText(label)
        self.run_status.setText("· " + status)
        self.run_icon.running = status == "运行中"
        self.run_icon.sync_movie()
        if self.header.running != self.run_icon.running:
            self.header.running = self.run_icon.running
            self.header.phase = 0
            self.header.update()
        self.started = datetime.fromisoformat(started) if started else None
        self.ended = datetime.fromisoformat(ended) if ended and not self.run_icon.running else None
        self.elapsed.setVisible(self.started is not None)
        if self.run_icon.running and self.isVisible():
            self.clock.start()
        else:
            self.clock.stop()
        self.update_clock()
        self.info.setToolTip(f"{len(events)} 条执行事件")
        tasks = [n for layer in layers for n in layer if "task" in n and n["id"].startswith("task-")]
        count = sum(n["status"] in ("已完成", "已复用") for n in tasks)
        active = [n["title"] for layer in layers for n in layer if n["status"] == "执行中"]
        note = [f"{len(events)} 条执行事件"]
        if tasks:
            note.append(f"{count}/{len(tasks)} 项任务已完成")
        if active:
            note.append("正在执行 " + "、".join(active))
        if totals:
            note.append(f"已返回用量　输入 {totals.get('prompt_tokens', '—')} / 输出 {totals.get('completion_tokens', '—')} Token")
        self.run_note.setText(" · ".join(note))
        keep = min(len(previous), len(events))
        for row in self.rows[keep:]:
            self.remove_row(row)
        del self.rows[keep:]
        inline_ids = {n["id"] for layer in layers for n in layer} if self.by_branch.isChecked() else set()
        refocus = None
        new_rows = []
        for index, event in enumerate(events):
            inline = owners.get(str(index)) in inline_ids
            last = index == len(events) - 1
            if (index < keep and self.rows[index].inline == inline
                    and previous[index][:6] == event[:6]
                    and (not event[4] or previous[index][6:-2] == event[6:-2])):
                marker = self.rows[index].marker
                state = self.marker_state(event)
                if (marker.state, marker.last) != (state, last):
                    marker.state, marker.last = state, last
                    marker.update()
                    self.style_tile(self.rows[index].tile, event)
                    self.rows[index].tile.update()
                continue
            row = self.event_row(index, event, first=index == 0, last=last, inline=inline)
            new_rows.append(row)
            # Inline rows live under their owner even when collapsed. Avoid
            # reparenting an entire branch during the next graph transition.
            owner = self.headers.get(owners.get(str(index))) if inline else None
            if owner:
                owner.parentWidget().layout().addWidget(row)
            else:
                self.events_layout.insertWidget(self.events_layout.count()-1, row)
            if index < keep:
                old_row = self.rows[index]
                self.rows[index] = row
                if old_row.tile.hasFocus():
                    refocus = row.tile
                self.remove_row(old_row)
            else:
                self.rows.append(row)
        self.running_rows = [row for row in self.rows if row.marker.state == "active"]
        if layout_state != self.path_snapshot or events != previous:
            self.path_snapshot = layout_state
            self.arrange_events(layers, owners)
            for row in new_rows:
                # Resolve styles once at insertion, not for an entire branch
                # on the first frame in which it becomes active.
                if row.inline and row.isHidden():
                    row.ensurePolished()
            if refocus and refocus.isVisible():
                self.events_layout.activate()
                refocus.setFocus(Qt.FocusReason.OtherFocusReason)
            if not self.manual and layers and self.by_branch.isChecked() and status == "运行中":
                self.jump.start(0)
        if self.following and not bar.isSliderDown():
            if not same_run:
                bar.setValue(bar.maximum())
            elif not self.follow_timer.isActive():
                self.follow_timer.start()
        else:
            self.follow_timer.stop()

    def remove_row(self, row):
        row.parentWidget().layout().removeWidget(row)
        row.hide()
        row.deleteLater()

    @staticmethod
    def marker_state(event):
        return "active" if event[-2] else "terminal" if event[-1] else "done"

    @staticmethod
    def style_tile(tile, event):
        if tile.property("inlineEvent"):
            name = "TraceStatus" if event[-2] else "TraceTitle"
            if tile.title.objectName() == name:
                return
            tile.symbol.active = event[-2]
            tile.symbol.refresh()
            tile.title.setObjectName(name)
            tile.title.style().unpolish(tile.title)
            tile.title.style().polish(tile.title)
            return
        tile.running = event[-2]
        name = "TraceEventActive" if event[4] or tile.property("branchSelected") else "TraceEvent"
        if tile.objectName() != name:
            tile.setObjectName(name)
            tile.style().unpolish(tile)
            tile.style().polish(tile)
            tile.update()

    def event_row(self, index, event, *, first, last, inline=False):
        stage, timestamp, elapsed, details, expanded, symbol = event[:6]
        usage = event[6] if len(event) >= 9 else {}
        row = QWidget()
        row.inline = inline
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        row.marker = TimelineMarker(self.marker_state(event), first, last)
        row.marker.movie = self.run_icon.movie
        layout.addWidget(row.marker)
        tile = row.tile = TraceBreathingFrame()
        row.marker.setHidden(inline)
        tile.setProperty("inlineEvent", inline)
        outer = QVBoxLayout(tile)
        if inline:
            tile.setObjectName("TraceInline")
            outer.setContentsMargins(2, 7, 2, 8)
            outer.setSpacing(3)
        else:
            outer.setContentsMargins(10, 8, 9, 8)
            outer.setSpacing(6)
        title_row = QHBoxLayout()
        title_row.setSpacing(6)
        if inline:
            symbol = {"证据评估": "shield", "原文回读": "book", "任务规划": "clipboard"}.get(stage, symbol)
        tile.symbol = TraceIcon(symbol, 16 if inline else 18)
        title_row.addWidget(tile.symbol, 0, Qt.AlignmentFlag.AlignTop)
        title = tile.title = text(stage, "TraceTitle", True)
        self.style_tile(tile, event)
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        title_row.addWidget(title, 1)
        title_row.addWidget(text(timestamp, "TraceMuted"), 0, Qt.AlignmentFlag.AlignTop)
        if inline:
            title_row.addWidget(text("⌄" if expanded else "›", "TraceMuted"), 0, Qt.AlignmentFlag.AlignTop)
        outer.addLayout(title_row)
        summary = QHBoxLayout()
        summary.setSpacing(5)
        summary.addSpacing(22 if inline else 24)
        excerpt = details if len(details) <= 92 else details[:92] + "…"
        description = text(excerpt, "TraceMuted", True)
        description.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        summary.addWidget(description, 1)
        if elapsed or not inline:
            summary.addWidget(text(elapsed or "—", "TraceDuration"), 0, Qt.AlignmentFlag.AlignTop)
        tile.setCursor(Qt.CursorShape.PointingHandCursor)
        tile.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        tile.setAccessibleName(f"{stage}，{'收起' if expanded else '展开'}事件详情")
        tile.clicked.connect(lambda event_index=index: self.toggle_requested.emit(event_index))
        outer.addLayout(summary)
        if inline and not details and not elapsed:
            description.hide()
        if expanded:
            prefix = "总" if stage.split(" · ")[-1] in ("已完成", "部分完成", "失败", "未发布", "达到调用上限", "已停止", "达到时间上限") else ""
            fields = [
                (prefix + name, f"{usage[key]} tokens" if key in usage else "未返回" if len(event) == 10 and event[7] else "—")
                for name, key in (("输入", "prompt_tokens"), ("输出", "completion_tokens"))
            ]
            if "模型分析 · " in stage:
                fields.append(("模型", stage.partition("模型分析 · ")[2]))
                count = re.search(r"(\d+) 段证据", details)
                if count:
                    fields.append(("来源", f"{count[1]} 段"))
            if elapsed:
                fields.append(("耗时", elapsed))
            metrics = QGridLayout()
            metrics.setHorizontalSpacing(6)
            metrics.setVerticalSpacing(5)
            metrics.setColumnStretch(1, 1)
            metrics.setColumnStretch(3, 1)
            badges = [text(name, "TraceDuration") for name, _ in fields]
            width = max(badge.sizeHint().width() for badge in badges)
            height = max(badge.sizeHint().height() for badge in badges)
            for metric_index, (badge, (_, value)) in enumerate(zip(badges, fields)):
                index_row, pair = divmod(metric_index, 1 if prefix else 2)
                badge.setFixedSize(width, height)
                badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
                metrics.addWidget(badge, index_row, pair * 2, Qt.AlignmentFlag.AlignVCenter)
                metrics.addWidget(text(value, "TraceMuted", True), index_row, pair * 2 + 1)
            for section in (metrics, None):
                line = QFrame()
                line.setObjectName("TraceDivider")
                line.setFixedHeight(1)
                outer.addWidget(line)
                if section is not None:
                    outer.addLayout(section)
            if len(event) == 10 and event[7]:
                model_detail = QPushButton("事件摘要 · 查看模型调用 ›")
                model_detail.setObjectName("Quiet")
                model_detail.setCursor(Qt.CursorShape.PointingHandCursor)
                model_detail.clicked.connect(lambda checked=False, i=index: self.model_requested.emit(i))
                outer.addWidget(model_detail, 0, Qt.AlignmentFlag.AlignLeft)
            else:
                outer.addWidget(text("事件摘要", "TraceTitle"))
            outer.addWidget(text(details or stage, "TraceMuted", True))
        for child in tile.findChildren(QWidget):
            if not isinstance(child, QPushButton):
                child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0 if inline else 8)
        if inline:
            column.setSpacing(0)
            row.divider = QFrame()
            row.divider.setObjectName("TraceDivider")
            row.divider.setFixedHeight(1)
            column.addWidget(row.divider)
        column.addWidget(tile)
        layout.addLayout(column, 1)
        return row
