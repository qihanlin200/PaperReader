"""Native, theme-aware controls for the research library."""
import re
from uuid import uuid4

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPointF, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QPlainTextEdit, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from paperreader.research_agent.capabilities import Entry, effective, validate_profile
from .dropdown import Dropdown
from .skill_dependencies import DependencyPicker
from .theme import ThemeSwitch, theme_color, theme_css
from .work_rail import menu_symbol_icon


def label(text, style="", *, wrap=False):
    widget = QLabel()
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setText(text)
    widget.setWordWrap(wrap)
    if style:
        widget.setStyleSheet(theme_css("QLabel {background: transparent; border: none; " + style + "}"))
    return widget


def skill_heading(text):
    heading = label(text)
    heading.setObjectName("SkillSectionTitle")
    return heading


def combo(values, index=0):
    box = Dropdown()
    box.addItems(values)
    box.setCurrentIndex(index)
    box.setMinimumHeight(34)
    return box


def action(text, slot, *, primary=False, icon=None):
    b = QPushButton(text)
    b.setObjectName("SkillLibraryPrimary" if primary else "SkillLibraryButton")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setMinimumHeight(34)
    if icon:
        b.setIcon(menu_symbol_icon(icon, color="#092426" if primary else "#a6b8ce", size=16))
    b.clicked.connect(slot)
    return b


class CompactSwitch(ThemeSwitch):
    def __init__(self, text=""):
        super().__init__()
        self.setText(text)
        self.setFixedHeight(36)
        if not text:
            self.setFixedWidth(44)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        track = QRectF(4, 8, 36, 20)
        painter.setPen(QColor(theme_color("#eaf4ff")) if self.hasFocus() else Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme_color("#66ddda" if self.isChecked() else "#46576a")))
        painter.drawRoundedRect(track, 10, 10)
        painter.setBrush(QColor(theme_color("#092426" if self.isChecked() else "#eaf4ff")))
        painter.drawEllipse(QRectF(23 if self.isChecked() else 7, 11, 14, 14))
        if self.text():
            painter.setPen(QColor(theme_color("#e4ebf5")))
            painter.drawText(self.rect().adjusted(48, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.text())


class Toggle(CompactSwitch):
    def __init__(self, item):
        super().__init__()
        self.setObjectName("CapabilityToggle")
        self.setProperty("capabilityId", item.id)
        self.item = item

    def set_state(self, checked, enabled):
        item = self.item
        self.setChecked(checked)
        self.setEnabled(enabled and not item.system)
        if item.system:
            tip = "系统技能 · 默认开启，无法手动关闭"
            self.setCursor(Qt.CursorShape.ArrowCursor)
        else:
            tip = ("未接入 · " if item.preview else "") + ("停用" if checked else "启用") + item.name
        self.setAccessibleName(item.name if item.system else "启用" + item.name)
        self.setToolTip(tip)


class CatalogSubtitle(QLabel):
    """Fit a single description line without pushing the switch out of view."""
    def __init__(self):
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setStyleSheet(theme_css("QLabel {background: transparent; border: none; font-size:12px; color:#a6b8ce;}"))
        self.summary = ""

    def set_summary(self, text):
        self.summary = " ".join(text.split())
        self.setAccessibleName(self.summary)
        self._fit()

    def _fit(self):
        self.setText(self.fontMetrics().elidedText(
            self.summary, Qt.TextElideMode.ElideRight, self.contentsRect().width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()


class CatalogRow(QWidget):
    def __init__(self, entry, on_toggle):
        super().__init__()
        box = QHBoxLayout(self)
        box.setContentsMargins(12, 4, 10, 4)
        box.setSpacing(12)
        color = {"shield": "#c4a7f7", "target": "#74d2a9", "pulse": "#89b8ff",
                 "settings": "#e0b95f", "library": "#bf9be3", "matrix": "#89b8ff",
                 "flow": "#74d2a9", "branch": "#b3a7f7", "building": "#e0b95f",
                 "code-monitor": "#89b8ff", "gamepad": "#c4a7f7",
                 "medical": "#74d2a9"}.get(entry.icon, "#66ddda")
        mark = label("")
        artwork = menu_symbol_icon(entry.icon, color=color, size=44).pixmap(44, 44)
        artwork.setDevicePixelRatio(2)
        mark.setPixmap(artwork)
        mark.setFixedSize(38, 38)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setStyleSheet("background: #22" + theme_color(color)[1:] + "; border-radius: 10px;")
        box.addWidget(mark)
        names = QVBoxLayout()
        names.setSpacing(2)
        names.setContentsMargins(0, 5, 0, 5)
        self.subtitle = CatalogSubtitle()
        for line in (label(entry.name, "font-weight:600;color:#eaf4ff;"), self.subtitle):
            line.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            names.addWidget(line)
        box.addLayout(names, 1)
        self.toggle = Toggle(entry)
        self.toggle.clicked.connect(on_toggle)
        box.addWidget(self.toggle)


class Header(QWidget):
    """Paint the folded, layered illustration directly at device resolution."""
    @staticmethod
    def text_line(text, style):
        # Give long identifiers and URLs break points in this vertical-only scroll area.
        display = re.sub(r"([!-~]{20})(?=[!-~])", r"\1" + "\u200b", text)
        return label(display, style, wrap=True)

    def __init__(self, a, status, active):
        super().__init__()
        box = QVBoxLayout(self)
        self.kind = a.category
        box.setSpacing(14)
        self.status = label("●  " + status, "font-size:12px;color:" + ("#74d2a9" if active else "#a6b8ce"))
        box.addWidget(self.status)
        box.addWidget(self.text_line(a.name, "font-weight:bold;font-size:20px;color:#eaf4ff;"))
        self.description = None
        # Custom methods store the scenario in the description field.
        if a.description and (a.category == "domain" or a.description != a.when):
            self.description = self.text_line(a.description, "color:#d0dbea;")
            box.addWidget(self.description)
        self._update_margins()

    def _update_margins(self):
        self.show_art = self.width() >= 520
        right = 182 if self.show_art else 22
        # Balance the status and description around the title. Long descriptions
        # grow downwards once the extra space above reaches 24 px.
        top = bottom = 22
        status_height = self.status.sizeHint().height()
        if self.description:
            height = self.description.heightForWidth(self.width() - 22 - right)
            top += min(24, max(0, height - status_height))
            bottom += max(0, status_height - height)
        else:
            bottom += status_height + self.layout().spacing()
        self.layout().setContentsMargins(22, top, right, bottom)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() == event.oldSize().width():
            return
        self._update_margins()
        # Prevent the scroll area's layout from compressing wrapped descriptions.
        self.setMinimumHeight(self.layout().heightForWidth(self.width()))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        accent = QColor(theme_color("#66ddda"))
        bg = QLinearGradient(0, 0, self.width(), 0)
        bg.setColorAt(.28, QColor(theme_color("#101824")))
        bg.setColorAt(1, QColor(theme_color("#17313c")))
        p.fillRect(self.rect(), bg)
        if not self.show_art:
            return
        p.translate(self.width() - 92, self.height() / 2)
        p.setPen(QPen(accent, 1.25))
        p.setOpacity(.32)
        for x in range(-75, 90, 10):
            for y in range(-52, 56, 10):
                p.drawPoint(x, y)
        for x, y in ((-75, -32), (-80, 33), (69, -37), (69, 33)):
            p.drawLine(0, 0, x, y)
            p.drawEllipse(QPointF(x, y), 2, 2)
        p.setOpacity(1)
        for y, alpha in ((20, 54), (0, 127), (-20, 255)):
            p.setBrush(QColor(theme_color("#101824")))
            p.drawPolygon(QPolygonF([QPointF(x, y + dy) for x, dy in
                                    ((-47, 0), (0, -23), (47, 0), (47, 6), (0, 29), (-47, 6))]))
            shade = QColor(accent)
            shade.setAlpha(alpha)
            fill = QLinearGradient(-24, y-12, 32, y+13)
            fill.setColorAt(0, shade.lighter(127))
            fill.setColorAt(1, shade.darker(123))
            p.setBrush(fill)
            p.drawPolygon(QPolygonF([QPointF(x, y + dy) for x, dy in
                                    ((-47, 0), (0, -23), (47, 0), (0, 23))]))
            p.drawLine(0, y+23, 0, y+29)
        p.translate(0, -20)
        p.scale(1, .55)
        p.rotate(32)
        p.setPen(QColor(theme_color("#092426")))
        font = p.font()
        font.setPixelSize(19)
        font.setBold(True)
        p.setFont(font)
        p.drawText(QRectF(-27, -15, 54, 30), Qt.AlignmentFlag.AlignCenter,
                   {"tool": "{ }", "mcp": "∞"}.get(self.kind, "</>"))


class StepRow(QWidget):
    """A numbered step with a drag handle outside the editable text."""

    def __init__(self, text, parent):
        super().__init__(parent)
        self.slide = QPropertyAnimation(self, b"pos", self)
        self.slide.setDuration(180)
        self.slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.number = QPushButton()
        self.number.setObjectName("SkillStepNumber")
        self.number.setFixedSize(29, 29)
        self.number.setAutoDefault(False)
        self.number.setCursor(Qt.CursorShape.PointingHandCursor)
        layout.addWidget(self.number, 0, Qt.AlignmentFlag.AlignTop)
        self.frame = QFrame()
        self.frame.setObjectName("SkillStepFrame")
        inside = QHBoxLayout(self.frame)
        inside.setContentsMargins(5, 5, 3, 5)
        inside.setSpacing(0)
        self.edit = QPlainTextEdit()
        self.edit.setObjectName("SkillStepText")
        self.edit.setPlainText(text)
        self.edit.setPlaceholderText("输入这一步的操作或要求")
        self.edit.setTabChangesFocus(True)
        self.number.clicked.connect(lambda: self.edit.setFocus())
        inside.addWidget(self.edit, 1)
        self.grip = QLabel("⠿")
        self.grip.setObjectName("SkillLibraryMuted")
        self.grip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.grip.setFixedSize(24, 28)
        self.grip.setCursor(Qt.CursorShape.OpenHandCursor)
        self.grip.setToolTip("拖动排序，或在步骤中按 Alt + ↑ / ↓")
        inside.addWidget(self.grip, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.frame, 1)

    def place(self, y, animate=False):
        target = QPoint(0, y)
        if animate and self.slide.state() == QPropertyAnimation.State.Running and self.slide.endValue() == target:
            return
        self.slide.stop()
        if not animate or not self.isVisible():
            self.move(target)
        elif self.pos() != target:
            self.slide.setStartValue(self.pos())
            self.slide.setEndValue(target)
            self.slide.start()


class StepEditor(QWidget):
    """Keep one multiline editor per step, including while reordering."""

    def __init__(self, steps):
        super().__init__()
        self.entries = []
        self.current = 0
        self.dragging = None
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(12)
        header = QHBoxLayout()
        header.addWidget(skill_heading("执行步骤"))
        self.count = label("", "color:#a6b8ce;")
        header.addWidget(self.count)
        header.addStretch()
        self.add_button = action("+", self.add_step)
        self.remove_button = action("−", self.remove_step)
        for button, title in ((self.add_button, "添加步骤"), (self.remove_button, "删除当前步骤")):
            button.setObjectName("SkillStepButton")
            button.setAccessibleName(title)
            button.setToolTip(title)
            button.setAutoDefault(False)
            button.setFixedSize(32, 30)
            header.addWidget(button)
        box.addLayout(header)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("SkillSteps")
        self.scroll.setProperty("keepScrollbarsVisible", True)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # Position fixed-height rows directly so the layout cannot override an in-flight slide.
        self.track = QWidget()
        self.connector = QFrame(self.track)
        self.connector.setObjectName("SkillEditorDivider")
        self.scroll.setWidget(self.track)
        self.track.installEventFilter(self)
        self.scroll.viewport().installEventFilter(self)
        box.addWidget(self.scroll, 1)
        self.row_height = self._height(False)
        self.scroll.setMinimumHeight(self.row_height)
        for text in steps:
            self._append(text)
        self._sync(0)

    @property
    def fields(self):
        return [row.edit for row in self.entries]

    def _height(self, compact):
        spacing = self.fontMetrics().lineSpacing()
        return max(58, spacing * 2 + 22) if compact else max(78, spacing * 3 + 24)

    @property
    def stride(self):
        return self.row_height + 12

    def set_compact(self, compact):
        height = self._height(compact)
        if height == self.row_height:
            return
        self.row_height = height
        self.scroll.setMinimumHeight(height)
        self._position_rows()

    def _append(self, text):
        row = StepRow(text, self.track)
        row.edit.installEventFilter(self)
        row.grip.installEventFilter(self)
        self.entries.append(row)
        row.show()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind == QEvent.Type.Resize and watched is self.track:
            for row in self.entries:
                row.resize(self.track.width(), self.row_height)
        elif kind == QEvent.Type.Resize and self.entries and watched is self.scroll.viewport():
            QTimer.singleShot(0, self, self._reveal_step)
        elif kind == QEvent.Type.FocusIn and isinstance(watched, QPlainTextEdit):
            self._select(self.fields.index(watched))
        elif (kind == QEvent.Type.KeyPress and event.modifiers() == Qt.KeyboardModifier.AltModifier
              and event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down)):
            if not self.dragging:
                self.move_step(self.current + (1 if event.key() == Qt.Key.Key_Down else -1))
            return True
        elif isinstance(watched, QLabel):
            if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                row = next(row for row in self.entries if row.grip is watched)
                self.dragging = row
                self.grab_offset = watched.mapTo(row, event.position().toPoint()).y()
                row.slide.stop()
                row.raise_()
                watched.setCursor(Qt.CursorShape.ClosedHandCursor)
                row.edit.setFocus()
                return True
            if self.dragging and watched is self.dragging.grip and kind in (
                    QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease):
                self._drag(event.globalPosition().toPoint(), kind == QEvent.Type.MouseButtonRelease)
                return True
        return super().eventFilter(watched, event)

    def _drag(self, pointer, released):
        self.scroll.ensureVisible(0, self.track.mapFromGlobal(pointer).y(), 0, 28)
        y = self.track.mapFromGlobal(pointer).y() - self.grab_offset
        y = max(0, min((len(self.entries) - 1) * self.stride, y))
        self.dragging.place(y)
        self.move_step((y + self.stride // 2) // self.stride)
        if released:
            row = self.dragging
            self.dragging = None
            row.grip.setCursor(Qt.CursorShape.OpenHandCursor)
            row.place(self.current * self.stride, animate=True)
            self._reveal_step()

    def _select(self, index):
        self.current = index
        title = f"删除第 {index+1} 步"
        self.remove_button.setToolTip(title)
        self.remove_button.setAccessibleName(title)
        for i, row in enumerate(self.entries):
            for widget in (row.number, row.frame):
                if widget.property("active") != (i == index):
                    widget.setProperty("active", i == index)
                    widget.style().unpolish(widget)
                    widget.style().polish(widget)
                    widget.update()

    def _sync(self, index, *, animate=False):
        for i, row in enumerate(self.entries):
            row.edit.setAccessibleName(f"步骤 {i+1}")
            row.number.setText(f"{i+1:02}")
            row.number.setAccessibleName(f"编辑第 {i+1} 步")
            QWidget.setTabOrder(self.entries[i-1].edit if i else self.remove_button, row.number)
            QWidget.setTabOrder(row.number, row.edit)
        self.count.setText(f"{len(self.entries)} 步")
        self.remove_button.setEnabled(len(self.entries) > 1)
        self._position_rows(animate)
        self._select(index)
        if self.isVisible() and not self.dragging:
            QTimer.singleShot(0, self, self.focus_step)

    def _position_rows(self, animate=False):
        last = self.stride * (len(self.entries) - 1)
        self.connector.setGeometry(14, 14, 1, last)
        self.track.setMinimumHeight(last + self.row_height)
        for i, row in enumerate(self.entries):
            row.resize(self.track.width(), self.row_height)
            if row is not self.dragging:
                row.place(i * self.stride, animate)

    def focus_step(self, index=None):
        if index is not None:
            self._select(index)
        self.entries[self.current].edit.setFocus()
        self._reveal_step()

    def _reveal_step(self):
        center = self.current * self.stride + self.row_height // 2
        self.scroll.ensureVisible(0, center, 0, self.row_height // 2)

    def move_step(self, target):
        if target == self.current or not 0 <= target < len(self.entries):
            return
        row = self.entries.pop(self.current)
        self.entries.insert(target, row)
        row.raise_()
        self._sync(target, animate=True)

    def add_step(self):
        self._append("")
        self._sync(len(self.entries) - 1)

    def remove_step(self):
        if len(self.entries) == 1:
            return
        row = self.entries.pop(self.current)
        row.edit.removeEventFilter(self)
        row.slide.stop()
        row.hide()
        row.deleteLater()
        self._sync(min(self.current, len(self.entries) - 1))


class ProfileEditor(QDialog):
    """Edit custom skills or read-only endpoint profiles."""

    def __init__(self, parent, kind, catalog, original=None):
        super().__init__(parent)
        self.kind, self.original, self.catalog = kind, original, catalog
        self.setWindowTitle(("编辑" if original and original.custom else "新建") +
                            {"method": "技能", "tool": "工具", "mcp": "MCP 服务"}[kind])
        self.error = label("", "color:#fb967f;", wrap=True)
        title = original.name + ("" if original.custom else " · 副本") if original else ""
        initial = (original.when or original.description) if original else ""
        if kind == "method":
            self._build_skill(title, initial)
        else:
            self._build_endpoint(title, initial)

    def _build_endpoint(self, title, initial):
        original = self.original
        self.resize(500, 480)
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 20, 22, 20)
        box.setSpacing(9)

        def field(caption, text="", multi=False):
            box.addWidget(skill_heading(caption))
            w = QPlainTextEdit() if multi else QLineEdit()
            if multi:
                w.setPlainText(text)
                w.setMinimumHeight(88)
            else:
                w.setText(text)
            box.addWidget(w)
            return w

        self.name = field("名称", title)
        self.name.setMaxLength(48)
        self.desc = field("用途", initial)
        tool = self.kind == "tool"
        self.endpoint = field("只读 GET 接口" if tool else "远程 MCP 地址", original.address if original else "")
        self.endpoint.setPlaceholderText("https://example.org/" + ("mcp" if not tool else "search"))
        box.addWidget(label("自定义接口仅保存配置，不发送请求。请勿输入密钥或私人地址。", "color:#a6b8ce;"))
        if tool:
            steps = original.steps.split("|") if original else ["q", "JSON"]
            self.params = field("允许发送的参数", steps[0])
            self.output = field("期望返回", steps[1])
        else:
            self.steps = field("只读工具名称 · 每行一个",
                               original.steps.replace("|", "\n") if original else "", True)
        box.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("保存")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        box.addWidget(buttons)

    def _build_skill(self, title, initial):
        self.setObjectName("SkillEditor")
        self.pending = None
        original = self.original
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        body = QHBoxLayout()
        body.setSpacing(0)
        box.addLayout(body, 1)
        self.form = QWidget()
        form = QVBoxLayout(self.form)
        form.setContentsMargins(22, 22, 22, 18)
        form.setSpacing(10)
        body.addWidget(self.form, 3)

        header = QHBoxLayout()
        header.addWidget(skill_heading("技能名称"))
        header.addStretch()
        self.limit = label("0 / 48", "color:#a6b8ce;")
        header.addWidget(self.limit)
        form.addLayout(header)
        self.name = QLineEdit()
        self.name.setAccessibleName("技能名称")
        self.name.setPlaceholderText("例如，论文复现检查")
        self.name.setMaxLength(48)
        self.name.textChanged.connect(lambda text: self.limit.setText(f"{len(text)} / 48"))
        self.name.setText(title)
        form.addWidget(self.name)
        form.addSpacing(2)
        form.addWidget(skill_heading("适用场景"))
        self.desc = QPlainTextEdit()
        self.desc.setAccessibleName("适用场景")
        self.desc.setPlainText(initial)
        self.desc.setTabChangesFocus(True)
        self.desc.setFixedHeight(max(68, self.fontMetrics().lineSpacing() * 2 + 28))
        self.desc.setPlaceholderText("研究 Agent 在什么情况下使用这项技能？")
        form.addWidget(self.desc)
        form.addSpacing(6)
        divider = QFrame()
        divider.setObjectName("SkillEditorDivider")
        divider.setFixedHeight(1)
        form.addWidget(divider)
        form.addSpacing(2)
        self.steps = StepEditor(original.steps.split("|") if original else [""])
        form.addWidget(self.steps, 1)

        self.picker = DependencyPicker(self.catalog, set(original.deps.split()) if original else set())
        self.deps = self.picker.checks
        body.addWidget(self.picker, 2)
        self.summary = QFrame()
        self.summary.setObjectName("SkillSummary")
        summary = QVBoxLayout(self.summary)
        summary.setContentsMargins(0, 10, 0, 0)
        summary.setSpacing(6)
        line = QHBoxLayout()
        line.addWidget(skill_heading("关联工具与服务"))
        line.addStretch()
        self.manage = action("管理关联  ›", self._manage)
        self.manage.setAutoDefault(False)
        line.addWidget(self.manage)
        summary.addLayout(line)
        self.chips = QHBoxLayout()
        summary.addLayout(self.chips)
        summary.addWidget(label("关联后仍需单独授权，测试调用使用内置样例。", "color:#a6b8ce;", wrap=True))
        form.addWidget(self.summary)
        self.picker.changed.connect(self._update_summary)

        self.error.setContentsMargins(22, 4, 22, 6)
        self.error.hide()
        box.addWidget(self.error)
        bottom = QFrame()
        bottom.setObjectName("SkillEditorFooter")
        footer = QHBoxLayout(bottom)
        footer.setContentsMargins(18, 13, 20, 13)
        self.enable = CompactSwitch("保存后全局启用")
        if original:
            self.enable.setChecked(effective(original, self.parentWidget().scopes()[:1])["enabled"])
        footer.addWidget(self.enable)
        footer.addStretch()
        self.save_button = action("保存技能", self.accept, primary=True)
        for button in (action("取消", self.reject), self.save_button):
            button.setAutoDefault(False)
            button.setMinimumWidth(76)
            footer.addWidget(button)
        box.addWidget(bottom)
        screen = self.screen().availableGeometry()
        height = 662 + max(0, self.fontMetrics().lineSpacing() - 18) * 9
        self.resize(min(840, screen.width()), min(height, screen.height() - 72))
        self._layout_skill()

    def _update_summary(self):
        if self.summary.isHidden():
            return
        while self.chips.count():
            old = self.chips.takeAt(0).widget()
            if old:
                old.hide()
                old.deleteLater()
        selected = self.picker.selected()
        if not selected:
            self.chips.addWidget(label("暂未关联", "color:#a6b8ce;"))
        chip_count = min(3, len(selected))
        width = (self.width() - 84) // max(1, chip_count) - 56
        for key in selected[:chip_count]:
            item = self.catalog[key]
            title = item.name + (" · 未接入" if item.preview else "")
            short = self.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, max(20, width))
            chip = action(short.replace("&", "&&") + "  ×", lambda checked, k=key: self.deps[k].setChecked(False))
            chip.setAccessibleName("取消关联 " + title)
            chip.setToolTip("取消关联 " + title)
            chip.setAutoDefault(False)
            chip.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            self.chips.addWidget(chip, 1)
        if len(selected) > 3:
            self.chips.addWidget(label(f"+{len(selected)-3}"))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.kind == "method" and hasattr(self, "summary"):
            self._layout_skill()

    def _layout_skill(self):
        compact = self.width() < 800
        self.steps.set_compact(compact)
        if not compact:
            self.pending = None
        selecting = self.pending is not None
        self.form.setVisible(not selecting)
        self.picker.setVisible(not compact or selecting)
        self.summary.setVisible(compact and not selecting)
        self.enable.setVisible(not selecting)
        self.save_button.setText("完成" if selecting else "保存技能")
        self._update_summary()

    def _manage(self):
        self.pending = set(self.picker.selected())
        self.error.hide()
        self._layout_skill()
        self.picker.search.setFocus()

    def reject(self):
        if self.kind == "method" and self.pending is not None:
            for key, check in self.deps.items():
                check.setChecked(key in self.pending)
            self.pending = None
            self._layout_skill()
            return
        super().reject()

    def _invalid(self, message):
        self.error.setText(message)
        self.error.show()

    def accept(self):
        original = self.original
        key = original.id if original and original.custom else "user." + uuid4().hex
        deps = []
        if self.kind == "method":
            if self.pending is not None:
                self.pending = None
                self._layout_skill()
                return
            deps = self.picker.selected()
            parts = [edit.toPlainText().strip() for edit in self.steps.fields]
            if "" in parts:
                index = parts.index("")
                self._invalid(f"请填写第 {index+1} 步，或删除这个步骤。")
                self.steps.focus_step(index)
                return
        elif self.kind == "tool":
            parts = [self.params.text().strip(), self.output.text().strip(), "只发送列出的参数"]
        else:
            parts = [s.strip() for s in self.steps.toPlainText().splitlines() if s.strip()]
        if not all(parts) or any("|" in v for v in parts):
            self._invalid("请完整填写字段，步骤中请勿使用分隔符 |")
            return
        description = self.desc.toPlainText() if self.kind == "method" else self.desc.text()
        if self.kind == "method" and len(description.strip()) > 1024:
            self._invalid("技能适用场景最多 1024 个字符")
            return
        a = Entry(key, self.kind, self.name.text().strip(), "我的创建",
                  {"method": "edit", "tool": "settings", "mcp": "link"}[self.kind],
                  False, description.strip(), "|".join(parts), " ".join(deps),
                  "" if self.kind == "method" else self.endpoint.text().strip())
        try:
            validate_profile(a)
            if any(other.id != key and a.name == other.name for other in self.catalog.values()):
                raise ValueError("该名称已存在，请换一个名称。")
        except ValueError as exc:
            self._invalid(str(exc))
            return
        self.entry = a
        super().accept()
