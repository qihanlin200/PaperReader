"""Native, keyboard-accessible execution graph and matching trace disclosures."""
from html import escape

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QPropertyAnimation, QRectF, Qt, Signal, QVariantAnimation
from PySide6.QtGui import (
    QColor, QFontMetrics, QPainter, QPainterPath, QPen, QRadialGradient, QRegion, QTextLayout, QTextOption,
)
from PySide6.QtWidgets import QAbstractButton, QApplication, QFrame, QScrollArea, QSizePolicy, QWidget

from paperreader.research_agent.execution_path import dependency_view
from .theme import theme_color


def color(token):
    return QColor(theme_color(token))


WAITING = ("待执行", "未启动")
MARKS = {"已完成": "✓", "执行中": "◉", "已复用": "↗", "需补查": "↩", "无新增": "–",
         "待执行": "○", "未启动": "○", "需修订": "↩"}


def display_status(node):
    status = node["status"]
    if "attempt" in node:
        return {"执行中": "复核中", "待执行": "待复核",
                "已完成": "已更新" if node.get("changed") else "已沿用"}.get(status, status)
    return status


class PathNode(QAbstractButton):
    def __init__(self, parent):
        super().__init__(parent)
        self.selected = False
        self.node = {}
        self.titles = []
        self.pulse = None
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def bind(self, node, selected):
        if node == self.node and self.selected == selected:
            return
        if node["status"] != self.node.get("status"):
            self.pulse = None
        self.node, self.selected = node, selected
        description = " · ".join([node["label"], node["title"], node["agent"], display_status(node)])
        if "attempt" in node:
            description += f" · 第 {node['attempt']} 次"
        if node.get("detail"):
            description += " · " + node["detail"]
        self.setToolTip(escape(description))
        self.setAccessibleName(description)
        self.update()

    def enterEvent(self, event):
        self.update()

    def leaveEvent(self, event):
        self.update()

    def layout_title(self, width):
        self.small = self.font()
        self.small.setPixelSize(max(11, self.fontMetrics().height() - 5))
        size = QFontMetrics(self.small)
        self.left = 7 if width <= 180 else 10
        self.badge_width = max(22, size.horizontalAdvance(self.node["label"]) + 10)
        available = max(0, width - self.left - self.badge_width - 16)
        self.title_font = self.font()
        self.title_font.setBold(True)
        metrics = QFontMetrics(self.title_font)
        title = " ".join(self.node["title"].split())
        self.titles = []
        length = metrics.horizontalAdvance(title)
        if length > available:
            layout = QTextLayout(title, self.title_font)
            option = QTextOption()
            option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
            layout.setTextOption(option)
            layout.beginLayout()
            first = layout.createLine()
            # Balance short overflows instead of leaving one character on line two.
            first.setLineWidth(min(available, length * .58))
            if metrics.horizontalAdvance(title[first.textLength():].strip()) > available:
                first.setLineWidth(available)
            layout.endLayout()
            split = first.textLength()
            self.titles.append(title[:split].rstrip())
            title = title[split:].lstrip()
        self.titles.append(title)

    def paintEvent(self, event):
        if not self.titles:
            return
        node = self.node
        status = node["status"]
        waiting, running = status in WAITING, status == "执行中"
        active = self.selected or self.hasFocus() or self.underMouse()
        accent, muted = color("#66ddda"), color("#a6b8ce")
        ink = muted if waiting else color("#e4ebf5")
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        border = self.pulse if running and self.pulse and not active else accent
        line = QPen(border if active or running else color("#364458"), 1.8 if active else 1)
        if waiting and not active:
            line.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(line)
        painter.setBrush(color("#172c38" if active or running else "#101824" if waiting else "#162130"))
        if "target_id" in node:
            if not active and not running:
                painter.setPen(QPen(color("#305663"), 1.2))
                painter.setBrush(color("#172c38"))
            painter.drawRoundedRect(QRectF(1, 1, w-2, h-2), h/2, h/2)
            painter.setPen(accent)
            painter.setFont(self.small)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, node["caption"])
            return
        painter.drawRoundedRect(QRectF(1, 1, w-2, h-2), 8, 8)
        painter.setFont(self.small)
        size = painter.fontMetrics()
        center = (h - 22) / 2
        badge = QRectF(self.left, center-11, self.badge_width, 22)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent if running or self.selected else color("#364458"))
        painter.drawRoundedRect(badge, 5, 5)
        painter.setPen(color("#092426") if running or self.selected else ink)
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, node["label"])
        left = self.left + self.badge_width + 7
        mark = MARKS.get(status, "!")
        text = mark + " " + display_status(node)
        status_width = size.horizontalAdvance(text) + 2
        right = w - status_width - 10
        painter.setPen(muted if waiting else accent)
        painter.drawText(QRectF(right, h-29, status_width, 28),
                         Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, text)
        if right > 70 and ("task" in node or node.get("caption")):
            caption = node.get("caption") or (f"第 {node['attempt']} 次" if "attempt" in node else node["agent"])
            owner = size.elidedText(caption, Qt.TextElideMode.ElideRight, max(0, right-15))
            painter.setPen(muted)
            painter.drawText(QRectF(10, h-29, right-15, 28), Qt.AlignmentFlag.AlignVCenter, owner)
        if self.selected or self.hasFocus():
            painter.setBrush(accent)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(w - 7, 7), 2.4, 2.4)
        painter.setFont(self.title_font)
        painter.setPen(ink)
        available = max(0, w-9-left)
        step = painter.fontMetrics().height()
        y = center - step * len(self.titles) / 2
        for title in self.titles:
            text = painter.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, available)
            painter.drawText(QRectF(left, y, available, step), Qt.AlignmentFlag.AlignVCenter, text)
            y += step


class ExecutionGraph(QWidget):
    selected = Signal(str)
    VERTICAL_PADDING = 16
    ROW_GAP = 12
    COLUMN_GAP = 40

    def __init__(self):
        super().__init__()
        self.layers = []
        self.returns = []
        self.aliases = {}
        self.buttons = {}
        self.connectors = {}
        self.moving_edges = {}
        self.flow_starts = {}
        self.suspended = False
        self.layout_key = None
        self.flow_region = QRegion()
        self.flow = QVariantAnimation(self)
        self.flow.setStartValue(0.0)
        self.flow.setEndValue(1.0)
        self.flow.setDuration(1500)
        self.flow.setLoopCount(-1)
        self.flow.valueChanged.connect(self._advance_flow)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("研究执行路径")

    @property
    def flow_paths(self):
        return list(self.moving_edges.values())

    def set_path(self, layers, selected, *, suspended=False):
        columns, returns = dependency_view(layers)
        nodes = [n for layer in columns for n in layer] + returns
        by_id = {n["id"]: n for n in nodes}
        for link in returns:
            if link["source_id"] != "audit":
                status = link["status"]
                note = f"新增 {link['added']} 段证据" if status == "已完成" else status
                link["caption"] = f"补查 {by_id[link['target_id']]['label']}  ·  {note}"
        changed = columns != self.layers or returns != self.returns or suspended != self.suspended
        self.suspended = suspended
        self.layers, self.returns = columns, returns
        self.aliases = {alias: n["id"] for n in nodes for alias in n.get("attempt_ids", [])}
        for key in self.buttons.keys() - by_id.keys():
            button = self.buttons.pop(key)
            button.hide()
            button.deleteLater()
        for node in nodes:
            key = node["id"]
            if key not in self.buttons:
                button = self.buttons[key] = PathNode(self)
                button.clicked.connect(lambda checked=False, key=key: self._select(key))
                button.show()
            self.buttons[key].bind(node, key == self.aliases.get(selected, selected))
        if changed:
            # Progress, focus and trace details do not change card geometry.
            layout_key = (
                [[(n["id"], n["title"], n["label"], "task" in n, n["depends_on"]) for n in layer]
                 for layer in columns],
                [(n["id"], n["source_id"], n["target_id"], n["caption"]) for n in returns],
            )
            if layout_key != self.layout_key:
                self.layout_key = layout_key
                self.arrange()
            else:
                self._layout_connectors()
            self.update()

    def _select(self, key):
        self.selected.emit(self.buttons[key].node.get("trace_id", key))

    def animate(self, pulse):
        if self.isVisible() and not self.suspended:
            for button in self.buttons.values():
                if button.node.get("status") == "执行中":
                    button.pulse = pulse
                    button.update()

    def arrange(self):
        if not self.layers:
            self.setFixedSize(0, 0)
            self._layout_connectors()
            return
        line = self.fontMetrics().height()
        self.levels = {n["id"]: i for i, layer in enumerate(self.layers) for n in layer}
        bypass = any(self.levels[n["id"]] - self.levels[p] > 1
                     for layer in self.layers for n in layer for p in n["depends_on"])
        top, x = self.VERTICAL_PADDING + (12 if bypass else 0), 4
        height = max(62, 2*line + 30)
        body_height = max(len(layer)*(height+self.ROW_GAP) - self.ROW_GAP for layer in self.layers)
        for layer in self.layers:
            width = max(196 if any("task" in n for n in layer) else 144, 10*line)
            column_height = len(layer)*(height+self.ROW_GAP) - self.ROW_GAP
            y = top + (body_height - column_height) // 2
            for node in layer:
                button = self.buttons[node["id"]]
                button.layout_title(width)
                button.setGeometry(x, y, width, height)
                y += height + self.ROW_GAP
            x += width + self.COLUMN_GAP
        bottom = top + body_height
        supplements = sum(link["source_id"] != "audit" for link in self.returns)
        for link in self.returns:
            source = self.buttons[link["source_id"]].geometry()
            target = self.buttons[link["target_id"]].geometry()
            draft_return = link["source_id"] == "audit"
            button = self.buttons[link["id"]]
            button.layout_title(200)
            width = QFontMetrics(button.small).horizontalAdvance(link["caption"]) + 36
            height = max(30, line+14)
            left = (source.center().x() + target.center().x() - width)//2
            if draft_return:
                # The final two cards are singletons. Keep their loop local even
                # when earlier parallel investigations span several rows.
                button.setGeometry(left, source.bottom()+9, width, height)
                bottom = max(bottom, button.geometry().bottom()+8)
                continue
            if supplements > 1:
                # Keep the vertical legs of later loops clear of earlier labels.
                left = source.center().x() - width - 19
            button.setGeometry(left, bottom+14, width, height)
            bottom += height+14
        self.setFixedSize(x - self.COLUMN_GAP + 4, bottom + self.VERTICAL_PADDING)
        self._layout_connectors()

    def _advance_flow(self, phase):
        self.update(self.flow_region)

    def _sync_flow(self):
        if self.suspended or not self.moving_edges or not self.isVisible():
            self.flow.stop()
        elif self.flow.state() != QVariantAnimation.State.Running:
            self.flow_starts.clear()
            self.flow.start()
        # New edges begin at their source. Parallel edges already in flight
        # keep their own phase when a sibling starts or finishes.
        phase = self.flow.currentValue()
        self.flow_starts = {key: self.flow_starts.get(key, phase) for key in self.moving_edges}

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_flow()

    def hideEvent(self, event):
        self.flow.stop()
        super().hideEvent(event)

    def changeEvent(self, event):
        if event.type() == QEvent.Type.FontChange:
            self.arrange()
        super().changeEvent(event)

    def _layout_connectors(self):
        # Geometry is stable between layout changes. Repaint just the moving edges.
        self.connectors.clear()
        self.moving_edges.clear()
        self.flow_region = QRegion()
        return_targets = {link["target_id"] for link in self.returns if link["source_id"] == "audit" or
                          (link["added"] and self.buttons[link["target_id"]].node.get("review") == link["review"])}
        for previous, layer in zip(self.layers, self.layers[1:]):
            upstream = {n["id"] for n in previous}
            shared = (len(previous) > 1 and len(layer) > 1
                      and all(set(n["depends_on"]) == upstream for n in layer))
            for node in layer:
                dest = self.buttons[node["id"]].geometry()
                for parent in node["depends_on"]:
                    source = self.buttons[parent]
                    start = source.geometry()
                    x, y = start.right()+1, start.center().y()
                    u, v = dest.left(), dest.center().y()
                    offset = self.levels[node["id"]] - self.levels[parent]
                    path = QPainterPath(QPointF(x, y))
                    if offset > 1:
                        # Cross above intervening columns, outside their cards.
                        path.lineTo(x+8, y)
                        path.lineTo(x+8, self.VERTICAL_PADDING)
                        path.lineTo(u-11, self.VERTICAL_PADDING)
                        path.lineTo(u-11, v)
                        path.lineTo(u-3, v)
                    elif shared and y != v:
                        # A full many-to-many dependency shares a rail instead of crossing diagonals.
                        mid = (x+u)/2
                        turn = 5 if y < v else -5
                        path.lineTo(mid-5, y)
                        path.quadTo(mid, y, mid, y+turn)
                        path.lineTo(mid, v-turn)
                        path.quadTo(mid, v, mid+5, v)
                        path.lineTo(u-3, v)
                    else:
                        path.cubicTo(x+16, y, u-16, v, u-3, v)
                    if "traversed" in node:
                        pending = parent not in node["traversed"]
                        active = node["status"] == "执行中" and parent in node.get("entered_from", [])
                    else:
                        pending = (node["status"] in (*WAITING, "未执行", "受阻") or
                                   source.node["status"] in (*WAITING, "执行中", "已停止", "已中断", "需修订", "未通过", "记录异常"))
                        active = node["status"] == "执行中" and node["id"] not in return_targets
                    self._connector(parent, node["id"], path, pending, active)
        for i, link in enumerate(self.returns):
            key, target, check = link["id"], link["target_id"], link["source_id"]
            src, dst = self.buttons[check].geometry(), self.buttons[target].geometry()
            pill = self.buttons[key].geometry()
            if check == "audit":
                x, u = src.center().x(), dst.center().x()
                y = pill.bottom()+6
                path = QPainterPath(QPointF(x, src.bottom()+1))
                path.lineTo(x, y-8)
                path.quadTo(x, y, x-8, y)
                path.lineTo(u+8, y)
                path.quadTo(u, y, u, y-8)
                path.lineTo(u, dst.bottom()+4)
                draft = self.buttons[target].node
                active = draft["status"] == "执行中" and check in draft.get("entered_from", [check])
                self._connector(check, target, path, False, active)
                continue
            x = src.center().x() + 9*i
            y = pill.center().y()
            path = QPainterPath(QPointF(x, src.bottom()+1))
            path.lineTo(x, y-7)
            path.quadTo(x, y, x-7, y)
            path.lineTo(pill.right()+4, y)
            pending = "visits" in link and not any(link["visits"])
            self._connector(check, key, path, pending, link["status"] == "执行中")
            task = self.buttons[target].node
            if not link["added"] or key not in task.get("traversed", [key]):
                continue
            path = QPainterPath(QPointF(pill.left(), y))
            # Reach an upper sibling via its gutter, never through another card.
            if any(b.geometry().left() == dst.left() and b.y() > dst.top()
                   for b in self.buttons.values() if "task" in b.node):
                x, v = dst.left()-10-6*i, dst.center().y()+14
                path.lineTo(x+6, y)
                path.quadTo(x, y, x, y-6)
                path.lineTo(x, v+6)
                path.quadTo(x, v, x+6, v)
                path.lineTo(dst.left()-3, v)
            else:
                x = dst.center().x()-9*i
                path.lineTo(x+7, y)
                path.quadTo(x, y, x, y-7)
                path.lineTo(x, dst.bottom()+4)
            self._connector(key, target, path, False, task["status"] == "执行中"
                            and task.get("review") == link["review"] and key in task.get("entered_from", [key]))
        self._sync_flow()

    def _connector(self, source, target, path, pending, active):
        self.connectors[source, target] = (path, pending)
        if active and not pending and not self.suspended:
            if hasattr(path, "setCachingEnabled"):  # Qt 6.10+ caches arc-length lookups.
                path.setCachingEnabled(True)
            self.moving_edges[source, target] = path, path.length()
            bounds = path.boundingRect().adjusted(-8, -8, 8, 8).toAlignedRect()
            self.flow_region |= QRegion(bounds)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        accent = color("#66ddda")
        muted = color("#64768d")
        for edge, (path, pending) in self.connectors.items():
            source, _ = edge
            if source.startswith("extra-"):
                # Separate feedback from crossing forward edges at the branch gutter.
                painter.setPen(QPen(self.palette().window().color(), 5.5))
                painter.drawPath(path)
            moving = edge in self.moving_edges
            ink = QColor(muted if pending else accent)
            if self.moving_edges and not moving and not pending:
                ink.setAlphaF(.55)
            pen = QPen(ink, 2.0 if moving else 1.5)
            if pending:
                pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawPath(path)
            pen.setStyle(Qt.PenStyle.SolidLine)
            painter.setPen(pen)
            painter.save()
            painter.translate(path.currentPosition())
            painter.rotate(-path.angleAtPercent(1))
            painter.drawLine(-2, -3, 1, 0)
            painter.drawLine(-2, 3, 1, 0)
            painter.restore()
        phase = self.flow.currentValue()
        for edge, (path, length) in self.moving_edges.items():
            self._draw_flow(painter, path, length, (phase - self.flow_starts[edge]) % 1.0, accent)

    @staticmethod
    def _draw_flow(painter, path, length, phase, accent):
        # Arc length keeps speed even on curved forks and right-angle detours.
        distance = length * phase
        tail = min(distance, length * .45, 36.0)
        strength = min(1.0, phase * 10, (1.0 - phase) * 10)
        head = path.pointAtPercent(path.percentAtLength(distance))
        previous = head
        trail = accent.lighter(125)
        for i in range(1, 13):
            point = path.pointAtPercent(path.percentAtLength(distance - tail * i / 12))
            weight = (13 - i) / 12
            trail.setAlphaF(strength * weight * .85)
            pen = QPen(trail, 1.5 + weight * 2.5)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(previous, point)
            previous = point

        halo = QRadialGradient(head, 7)
        halo.setColorAt(0, accent)
        halo.setColorAt(1, Qt.GlobalColor.transparent)
        painter.setOpacity(strength)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(head, 7, 7)
        painter.setBrush(color("#e4ebf5"))
        painter.drawEllipse(head, 2.5, 2.5)
        painter.setOpacity(1.0)


class ExecutionPathView(QScrollArea):
    """Scroll the graph independently of the conversation."""

    vertical_wheel = Signal(object)

    def __init__(self):
        super().__init__()
        self.graph = ExecutionGraph()
        self.run_id = None
        self.drag_start = None
        self.dragging = False
        self.last_active = None
        self.setObjectName("ExecutionPathView")
        self.setAccessibleName("研究执行路径，可左右滚动")
        self.setProperty("keepScrollbarsVisible", True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        bar = self.horizontalScrollBar()
        bar.setSingleStep(36)
        self.pan = QPropertyAnimation(bar, b"value", self)
        self.pan.setDuration(180)
        self.pan.setEasingCurve(QEasingCurve.Type.OutCubic)
        bar.sliderPressed.connect(self.pan.stop)
        bar.actionTriggered.connect(self.pan.stop)
        self.setWidget(self.graph)
        self.graph.installEventFilter(self)

    def set_path(self, run_id, layers, selected, *, suspended=False):
        previous = set(self.graph.buttons)
        self.graph.set_path(layers, selected, suspended=suspended)
        for key in self.graph.buttons.keys() - previous:
            self.graph.buttons[key].installEventFilter(self)
        if selected or suspended or self.run_id != run_id:
            self.pan.stop()
        if self.run_id != run_id:
            self.run_id = run_id
            self.last_active = None
            self.horizontalScrollBar().setValue(0)
        self.resize_to_content()
        # Follow each dispatch once. Never fight a manual pan or Trace selection.
        active = [b for b in self.graph.buttons.values() if b.node["status"] == "执行中"
                  and b.node["id"] != "return-draft"]
        if active:
            current = max(active, key=lambda b: b.x())
            key = current.node.get("trace_id", current.node["id"])
            if key != self.last_active and not suspended:
                if not selected and not self.drag_start and not self.horizontalScrollBar().isSliderDown():
                    self.follow_node(current)
                self.last_active = key

    def follow_node(self, button):
        self.pan.stop()
        bar = self.horizontalScrollBar()
        left = button.x() - 24
        right = button.x() + button.width() + 24 - self.viewport().width()
        target = max(0, min(bar.maximum(), min(left, max(bar.value(), right))))
        if target == bar.value():
            return
        if not self.isVisible():
            bar.setValue(target)
            return
        self.pan.setStartValue(bar.value())
        self.pan.setEndValue(target)
        self.pan.start()

    def hideEvent(self, event):
        self.pan.stop()
        super().hideEvent(event)

    def resize_to_content(self):
        scrollbar = self.horizontalScrollBar().sizeHint().height()
        extra = scrollbar if self.graph.width() > self.contentsRect().width() else 0
        height = self.graph.height() + extra
        if self.minimumHeight() != height or self.maximumHeight() != height:
            self.setFixedHeight(height)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resize_to_content()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange):
            self.resize_to_content()

    def eventFilter(self, widget, event):
        if widget is self.graph and event.type() == QEvent.Type.Resize:
            self.resize_to_content()
        bar = self.horizontalScrollBar()
        kind = event.type()
        if (kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton
                and bar.maximum() > 0):
            self.pan.stop()
            self.drag_start = event.globalPosition().x(), bar.value()
            if widget is self.graph:
                event.accept()
                return True
        elif kind == QEvent.Type.MouseMove and self.drag_start and event.buttons() & Qt.MouseButton.LeftButton:
            start, value = self.drag_start
            delta = round(start - event.globalPosition().x())
            if self.dragging or abs(delta) >= QApplication.startDragDistance():
                if isinstance(widget, QAbstractButton):
                    widget.setDown(False)
                self.dragging = True
                self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
                bar.setValue(value + delta)
                return True
        elif (kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton
              or kind == QEvent.Type.UngrabMouse):
            dragged = self.dragging
            self.drag_start = None
            self.dragging = False
            self.viewport().unsetCursor()
            if dragged and kind == QEvent.Type.MouseButtonRelease:
                return True
        return super().eventFilter(widget, event)

    def wheelEvent(self, event):
        pixels, degrees = event.pixelDelta(), event.angleDelta()
        dx, dy = pixels.x() or degrees.x() / 120 * 54, pixels.y() or degrees.y() / 120 * 54
        delta = dx if abs(dx) > abs(dy) else 0
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            delta = dx or dy
        bar = self.horizontalScrollBar()
        if delta and bar.maximum() > 0:
            self.pan.stop()
            bar.setValue(bar.value() - round(delta))
            event.accept()
        else:
            event.ignore()
            self.vertical_wheel.emit(event)
