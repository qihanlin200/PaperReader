"""Native, keyboard-accessible execution graph and matching trace disclosures."""
from html import escape

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QPropertyAnimation, QRectF, Qt, Signal, QVariantAnimation
from PySide6.QtGui import (
    QColor, QFontMetrics, QPainter, QPainterPath, QPen, QRadialGradient, QRegion, QTextLayout, QTextOption,
)
from PySide6.QtWidgets import QAbstractButton, QApplication, QFrame, QScrollArea, QSizePolicy, QWidget

from lumileaf.research_agent.execution_path import dependency_view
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
        self.title_layout = None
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

    def event(self, event):
        if event.type() in (QEvent.Type.Enter, QEvent.Type.Leave, QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.parentWidget().update()
        return super().event(event)

    def layout_title(self, width, *, parallel=False):
        self.small = self.font()
        self.small.setPixelSize(max(12, self.fontMetrics().height() - 5))
        size = QFontMetrics(self.small)
        self.left = 8 if parallel and width < 180 else 13
        self.badge_width = max(22, size.horizontalAdvance(self.node["label"]) + 10)
        self.compact = "task" not in self.node and not self.node.get("caption")
        self.title_font = self.font()
        self.title_font.setBold(True)
        title = " ".join(self.node["title"].split())
        self.title_layout = QTextLayout(title, self.title_font)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.title_layout.setTextOption(option)
        self.title_layout.setCacheEnabled(True)
        inputs = self.node.get("input_text")
        self.input_height = 0
        if inputs:
            bounds = size.boundingRect(0, 0, max(1, width - 2*self.left), 1000,
                                       Qt.TextFlag.TextWordWrap, inputs)
            self.input_height = bounds.height() + 7
        if self.compact:
            return max(44, self.fontMetrics().height()+22) + self.input_height
        # Keep the task text independent of the status and owner in the top row.
        metrics = QFontMetrics(self.title_font)
        available = max(1, width - 2*self.left)
        length = metrics.horizontalAdvance(title)
        self.title_layout.beginLayout()
        y = 0
        while True:
            line = self.title_layout.createLine()
            if not line.isValid():
                break
            if not y and available < length < available*1.8:
                # Balance two-line titles without stranding a single word below.
                line.setLineWidth(length * .57)
                if metrics.horizontalAdvance(title[line.textLength():].strip()) > available:
                    line.setLineWidth(available)
            else:
                line.setLineWidth(available)
            line.setPosition(QPointF(0, y))
            y += line.height() + 3
        self.title_layout.endLayout()
        return max(100 if parallel else 76, 51 + int(y)) + self.input_height

    def paintEvent(self, event):
        if self.title_layout is None:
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
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                             painter.fontMetrics().elidedText(node["caption"], Qt.TextElideMode.ElideRight, w-12))
            return
        painter.drawRoundedRect(QRectF(1, 1, w-2, h-2), 8, 8)
        painter.setFont(self.small)
        size = painter.fontMetrics()
        if self.input_height:
            h -= self.input_height
            painter.setPen(muted if waiting else accent)
            painter.drawText(QRectF(self.left, h-3, w-2*self.left, self.input_height),
                             Qt.TextFlag.TextWordWrap, node["input_text"])
        center = h/2 if self.compact else 22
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
        painter.drawText(QRectF(right, center-14, status_width, 28),
                         Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, text)
        if not self.compact:
            caption = node.get("caption") or (f"第 {node['attempt']} 次" if "attempt" in node else node["agent"])
            caption = caption.removesuffix(" " + node["label"])
            owner = size.elidedText(caption, Qt.TextElideMode.ElideRight, max(0, right-left-6))
            painter.setPen(muted)
            painter.drawText(QRectF(left, center-14, right-left-6, 28), Qt.AlignmentFlag.AlignVCenter, owner)
        if self.selected or self.hasFocus():
            painter.setBrush(accent)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(w - 7, 7), 2.4, 2.4)
        painter.setFont(self.title_font)
        painter.setPen(ink)
        if self.compact:
            available = max(0, right-left-8)
            text = painter.fontMetrics().elidedText(node["title"], Qt.TextElideMode.ElideRight, available)
            painter.drawText(QRectF(left, 0, available, h), Qt.AlignmentFlag.AlignVCenter, text)
        else:
            self.title_layout.draw(painter, QPointF(self.left, 41))


class ExecutionGraph(QWidget):
    selected = Signal(str)
    VERTICAL_PADDING = 16
    ROW_GAP = 20
    BRANCH_GAP = 40
    COLUMN_GAP = 18
    BRANCH_WIDTH = 222

    def __init__(self):
        super().__init__()
        self.layers = []
        self.returns = []
        self.aliases = {}
        self.buttons = {}
        self.connectors = {}
        self.data_links = {}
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
                note = link["evidence_summary"] or link["status"]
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
        self.update()
        if changed:
            # Progress, focus and trace details do not change card geometry.
            layout_key = (
                [[(n["id"], n["title"], n["label"], "task" in n, bool(n.get("caption")), n["depends_on"],
                   n.get("input_text")) for n in layer]
                 for layer in columns],
                [(n["id"], n["source_id"], n["target_id"], n["caption"]) for n in returns],
            )
            if layout_key != self.layout_key:
                self.layout_key = layout_key
                self.arrange()
            else:
                self._layout_connectors()

    def _select(self, key):
        self.selected.emit(self.buttons[key].node.get("trace_id", key))

    def arrange(self):
        line = self.fontMetrics().height()
        depth = {n["id"]: i for i, layer in enumerate(self.layers) for n in layer}
        bypass = any(depth[node["id"]] != depth[parent] + 1
                     for layer in self.layers for node in layer for parent in node["depends_on"])
        count = max(map(len, self.layers), default=1)
        inset = 24 if count > 1 or bypass or self.returns else 8
        gap = self.COLUMN_GAP
        branch_width = self.BRANCH_WIDTH
        viewport = self.parentWidget()
        if count > 1 and viewport:
            available = viewport.width()
            # Fit the whole fork when every card still has room for its
            # badge and status. Use the full panning canvas below that width.
            compact = (available - 24 - (count-1)*12) // count
            if available >= 430 and max(144, self.fontMetrics().height()*9) <= compact < self.BRANCH_WIDTH + 12:
                inset, gap = 12, 12
                branch_width = min(compact, self.BRANCH_WIDTH)
        minimum = count*branch_width + (count-1)*gap + 2*inset
        self.setMinimumWidth(minimum if count > 1 else 0)
        y = self.VERTICAL_PADDING
        for level, layer in enumerate(self.layers):
            # Keep sibling widths consistent across every parallel batch.
            parallel = len(layer) > 1
            width = branch_width if parallel else min(276, max(1, self.width()-2*inset))
            x = (self.width() - len(layer)*width - (len(layer)-1)*gap) // 2
            buttons = [self.buttons[node["id"]] for node in layer]
            height = max(button.layout_title(width, parallel=parallel) for button in buttons)
            for button in buttons:
                button.setGeometry(x, y, width, height)
                x += width + gap
            fork = level+1 < len(self.layers) and len(self.layers[level+1]) > 1
            y += height + (self.BRANCH_GAP if parallel or fork else self.ROW_GAP)
            for link in self.returns:
                audit = link["source_id"] == "audit"
                anchor = link["target_id"] if audit else link["source_id"]
                if depth[anchor] != level:
                    continue
                source = self.buttons[anchor]
                pill = self.buttons[link["id"]]
                pill.layout_title(width)
                length = QFontMetrics(pill.small).horizontalAdvance(link["caption"]) + 28
                pill_width = max(1, min(width//2 - 8 if audit else width - 16, length))
                x = source.geometry().right() + 1 - pill_width if audit else source.x()
                pill.setGeometry(x, y-6, pill_width, max(30, line+12))
                y += pill.height() + self.ROW_GAP
        self.setFixedHeight(y - self.ROW_GAP + self.VERTICAL_PADDING if self.layers else 0)
        self._layout_connectors()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.arrange()

    def _advance_flow(self, phase):
        self.update(self.flow_region)
        pulse = color("#66ddda")
        pulse.setAlphaF(0.55 + 0.45 * abs(2*phase - 1))
        for button in self.buttons.values():
            if button.node.get("status") == "执行中":
                button.pulse = pulse
                button.update()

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
        if event.type() == QEvent.Type.FontChange and hasattr(self, "layers"):
            self.arrange()
        super().changeEvent(event)

    def _layout_connectors(self):
        # Geometry is stable between layout changes. Repaint just the moving edges.
        self.connectors.clear()
        self.data_links.clear()
        self.moving_edges.clear()
        self.flow_region = QRegion()
        return_targets = {link["target_id"] for link in self.returns if link["source_id"] == "audit" or
                          self.buttons[link["target_id"]].node.get("review") == link["review"]}
        for level, layer in enumerate(self.layers):
            many_to_many = level > 0 and len(layer) > 1 and len(self.layers[level-1]) > 1
            shared = False
            if many_to_many:
                previous = {n["id"] for n in self.layers[level-1]}
                shared = all(set(n["depends_on"]) == previous for n in layer)
            for node in layer:
                dest = self.buttons[node["id"]].geometry()
                # The left gutter carries data across intervening decisions.
                # A dependency already on the main path needs no duplicate line.
                inputs = [p for p in node["data_inputs"] if p not in node["depends_on"]]
                if inputs:
                    # Keep the gutter in the viewport on a narrow sidebar.
                    # Only rows between the earliest source and the destination
                    # need clearance, even if a preceding fork is very wide.
                    y0 = min(self.buttons[p].geometry().bottom() for p in inputs)
                    left = min((b.x() for b in self.buttons.values() if y0 < b.y() <= dest.top()),
                               default=dest.left())
                    data_rail = max(4, left - 14)
                for parent in inputs:
                    start = self.buttons[parent].geometry()
                    x, y = start.center().x()-16, start.bottom()+1
                    u, v = dest.left()+14, dest.top()
                    path = QPainterPath(QPointF(x, y))
                    path.lineTo(x, y+10)
                    path.lineTo(data_rail, y+10)
                    path.lineTo(data_rail, v-10)
                    path.lineTo(u, v-10)
                    path.lineTo(u, v-4)
                    self.data_links[parent, node["id"]] = path
                for parent in node["depends_on"]:
                    source = self.buttons[parent]
                    start = source.geometry()
                    x, y = start.center().x(), start.bottom()+1
                    u, v = dest.center().x(), dest.top()
                    path = QPainterPath(QPointF(x, y))
                    if v-y == self.BRANCH_GAP and shared:
                        # All children need the same batch. Join once, then split
                        # below it instead of drawing a mesh of crossing curves.
                        center = self.rect().center().x()
                        path.lineTo(x, y+12)
                        path.lineTo(center, y+12)
                        path.lineTo(center, v-12)
                        path.lineTo(u, v-12)
                        path.lineTo(u, v-4)
                    elif v-y == self.BRANCH_GAP and many_to_many and x != u:
                        # Separate edges so two independent pairs cannot look like a shared join.
                        path.cubicTo(x, v-5, u, y+4, u, v-4)
                    elif x == u and v-y > self.BRANCH_GAP and level and source.node in self.layers[level-1]:
                        # Stay beside local revision labels instead of detouring to the canvas edge.
                        if parent.startswith("check-"):
                            x = start.right() - 8
                            path = QPainterPath(QPointF(x, y))
                        path.lineTo(x, v-4)
                    elif v-y in (self.ROW_GAP, self.BRANCH_GAP):
                        if x != u:
                            mid = (y+v)/2
                            # Round the outside elbow only. The shared T-junction
                            # stays straight so the two arms meet at one point.
                            radius = min(6, abs(u-x)/2)
                            dx = radius if u > x else -radius
                            if len(layer) > 1:
                                path.lineTo(x, mid)
                                path.lineTo(u-dx, mid)
                                path.quadTo(u, mid, u, mid+radius)
                            else:
                                path.lineTo(x, mid-radius)
                                path.quadTo(x, mid, x+dx, mid)
                                path.lineTo(u, mid)
                        path.lineTo(u, v-4)
                    else:
                        # Route forks and joins outside intervening cards.
                        join = len(node["depends_on"]) > 1
                        rail = self.width()-9 if join else 8
                        x = start.right()-18 if join else start.left()+18
                        u = dest.right()-18 if join else dest.left()+18
                        path.moveTo(x, y)
                        path.lineTo(x, y+7)
                        path.lineTo(rail, y+7)
                        path.lineTo(rail, v-9)
                        path.lineTo(u, v-9)
                        path.lineTo(u, v-4)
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
            rail = self.width()-4-(i % 3)*4
            y = pill.center().y()
            if check == "audit":
                rail = min(rail, max(src.right(), dst.right()) + 18)
                path = QPainterPath(QPointF(src.right()+1, src.center().y()))
                path.lineTo(rail, src.center().y())
                path.lineTo(rail, dst.center().y())
                path.lineTo(dst.right()+4, dst.center().y())
                draft = self.buttons[target].node
                active = draft["status"] == "执行中" and check in draft.get("entered_from", [check])
                self._connector(check, target, path, False, active)
                continue
            x = pill.center().x()
            path = QPainterPath(QPointF(x, src.bottom()+1))
            path.lineTo(x, pill.top()-4)
            pending = "visits" in link and not any(link["visits"])
            self._connector(check, key, path, pending, link["status"] == "执行中")
            task = self.buttons[target].node
            queued = key not in task.get("traversed", [key])
            path = QPainterPath(QPointF(pill.right()+1, y))
            path.lineTo(rail, y)
            # Approach from below so a return to the leftmost sibling never
            # crosses the other tasks on its row.
            entry = dst.center().x() + min(16, dst.width()//4)
            path.lineTo(rail, dst.bottom()+7)
            path.lineTo(entry, dst.bottom()+7)
            path.lineTo(entry, dst.bottom()+4)
            self._connector(key, target, path, queued, task["status"] == "执行中"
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
        dot = color("#a6b8ce")
        dot.setAlpha(35)
        painter.setPen(QPen(dot, 1.25))
        area = event.rect()
        painter.drawPoints([QPointF(x, y) for x in range(area.left()//18*18, area.right()+1, 18)
                            for y in range(area.top()//18*18, area.bottom()+1, 18)])
        accent = color("#66ddda")
        muted = color("#64768d")
        # Only expand one set of long dependencies at a time. Supplement
        # sources stay visible at rest. Never animate these as execution.
        destinations = dict.fromkeys(dst for _, dst in self.data_links)
        focus = next((key for match in (lambda b: b.underMouse(), lambda b: b.hasFocus(),
                                        lambda b: b.selected, lambda b: b.node["status"] == "执行中")
                      for key in destinations if match(self.buttons[key])), None)
        for (_, dst), path in self.data_links.items():
            if dst != focus and (focus or not dst.startswith("extra-")):
                continue
            ink = color("#a6b8ce")
            painter.setPen(QPen(ink, 1.6, Qt.PenStyle.DotLine))
            painter.drawPath(path)
            painter.setPen(QPen(ink, 1.6))
            end = path.currentPosition()
            painter.drawLine(end + QPointF(-3, -3), end)
            painter.drawLine(end + QPointF(3, -3), end)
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
    """Follow newly active nodes until the reader intervenes."""

    def __init__(self):
        super().__init__()
        self.graph = ExecutionGraph()
        self.run_id = None
        self.drag_start = None
        self.dragging = False
        self.last_active = None
        self.active_node = None
        self.pending_focus = None
        self.setObjectName("ExecutionPathView")
        self.setAccessibleName("工作流，可上下左右滚动")
        self.setProperty("keepScrollbarsVisible", True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
        self.horizontalScrollBar().setSingleStep(48)
        bar = self.verticalScrollBar()
        bar.setSingleStep(36)
        self.pan = QPropertyAnimation(bar, b"value", self)
        self.pan.setDuration(180)
        self.pan.setEasingCurve(QEasingCurve.Type.OutCubic)
        bar.sliderPressed.connect(self.pan.stop)
        bar.actionTriggered.connect(self.pan.stop)
        self.setWidget(self.graph)
        self.graph.installEventFilter(self)

    def resizeEvent(self, event):
        # Keep the same point under the middle of the viewport on splitter moves.
        bar = self.horizontalScrollBar()
        middle = bar.value() + event.oldSize().width()//2 if bar.maximum() else None
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width() and self.graph.layers:
            self.graph.arrange()
        if bar.maximum() and middle is not None and event.oldSize().width() > 0:
            bar.setValue(middle - self.viewport().width()//2)

    def showEvent(self, event):
        super().showEvent(event)
        if self.pending_focus in self.graph.buttons:
            self.follow_node(self.graph.buttons[self.pending_focus])

    def set_path(self, run_id, layers, selected, *, suspended=False):
        previous = set(self.graph.buttons)
        old_width = self.graph.minimumWidth()
        self.graph.set_path(layers, selected, suspended=suspended)
        for key in self.graph.buttons.keys() - previous:
            self.graph.buttons[key].installEventFilter(self)
        if selected or suspended or self.run_id != run_id:
            self.pan.stop()
        new_run = self.run_id != run_id
        if new_run:
            self.run_id = run_id
            self.last_active = None
            self.pending_focus = None
            self.verticalScrollBar().setValue(0)
        # Follow each dispatch once. Never fight a manual pan or Trace selection.
        active = [b for b in self.graph.buttons.values() if b.node["status"] == "执行中"
                  and b.node["id"] != "return-draft"]
        current = self.active_node = max(active, key=lambda b: b.y(), default=None)
        changed = new_run or old_width != self.graph.minimumWidth()
        if changed and self.graph.layers:
            focus = self.graph.buttons.get(self.graph.aliases.get(selected, selected))
            self.follow_node(focus or current or self.graph.buttons["plan"])
        if current:
            key = current.node.get("trace_id", current.node["id"])
            if key != self.last_active and not suspended:
                if not changed and not selected and not self.drag_start and not self.verticalScrollBar().isSliderDown():
                    self.follow_node(current)
                self.last_active = key

    def follow_node(self, button):
        self.pan.stop()
        self.pending_focus = None if self.isVisible() else button.node["id"]
        bar = self.verticalScrollBar()
        horizontal = self.horizontalScrollBar()
        if horizontal.maximum() and not horizontal.isSliderDown():
            horizontal.setValue(button.x() + (button.width() - self.viewport().width())//2)
        top = button.y() - 24
        bottom = button.y() + button.height() + 24 - self.viewport().height()
        target = max(0, min(bar.maximum(), min(top, max(bar.value(), bottom))))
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

    def eventFilter(self, widget, event):
        bar = self.verticalScrollBar()
        horizontal = self.horizontalScrollBar()
        kind = event.type()
        if (kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton
                and (bar.maximum() or horizontal.maximum())):
            self.pan.stop()
            self.drag_start = event.globalPosition(), horizontal.value(), bar.value()
            if widget is self.graph:
                event.accept()
                return True
        elif kind == QEvent.Type.MouseMove and self.drag_start and event.buttons() & Qt.MouseButton.LeftButton:
            start, x, y = self.drag_start
            delta = (start - event.globalPosition()).toPoint()
            if self.dragging or delta.manhattanLength() >= QApplication.startDragDistance():
                if isinstance(widget, QAbstractButton):
                    widget.setDown(False)
                self.dragging = True
                self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
                horizontal.setValue(x + delta.x())
                bar.setValue(y + delta.y())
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
        self.pan.stop()
        delta = event.pixelDelta()
        if not delta.isNull():
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier and not delta.x():
                delta = delta.transposed()
            for bar, change in ((self.horizontalScrollBar(), delta.x()), (self.verticalScrollBar(), delta.y())):
                bar.setValue(bar.value() - change)
            event.accept()
            return
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier and event.angleDelta().y():
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() - event.angleDelta().y())
            event.accept()
            return
        super().wheelEvent(event)
