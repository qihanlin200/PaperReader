"""Native, theme-aware controls for the research library."""
import re
from uuid import uuid4

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPointF, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
    QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)

from lumileaf.research_agent.agent_skills import STAGES
from lumileaf.research_agent.capabilities import Entry, effective, validate_profile
from lumileaf.research_agent.domain_registry import stage_body
from .capability_icons import artwork, catalog_artwork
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
    def __init__(self, size=12):
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setStyleSheet(theme_css(
            f"QLabel {{background:transparent; border:none; font-size:{size}px; color:#a6b8ce;}}"))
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
        pixmap, tile = catalog_artwork(entry)
        mark = label("")
        mark.setPixmap(pixmap)
        mark.setFixedSize(38, 38)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setStyleSheet("background: #22" + tile[1:] + "; border-radius: 10px;")
        box.addWidget(mark)
        names = QVBoxLayout()
        names.setSpacing(3)
        names.setContentsMargins(0, 5, 0, 5)
        self.subtitle = CatalogSubtitle(size=13)
        self.title = label(entry.name, "font-size:15px;font-weight:600;color:#eaf4ff;", wrap=True)
        for line in (self.title, self.subtitle):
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
        category = {"tool": "工具", "mcp": "MCP 服务", "domain": "领域技能", "method": "技能"}[a.category]
        source = a.source
        if source == a.name:
            source = "本地运行" if a.id.startswith("local.") else "在线服务"
        self.status = self.text_line(f"●  {status}      {category}   /   {source}",
                                     "font-size:12px;color:" + ("#74d2a9" if active else "#a6b8ce"))
        box.addWidget(self.status)
        box.addWidget(self.text_line(a.name, "font-weight:700;font-size:26px;color:#eaf4ff;"))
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
        status_height = self.status.heightForWidth(self.width() - 22 - right)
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


class RelatedTools(QWidget):
    """Wrap complete tool names to the next line when the details pane narrows."""
    def __init__(self):
        super().__init__()
        self.chips = []

    def add_chip(self, button, caption):
        button.setParent(self)
        button.setAccessibleName(caption)
        self.chips.append((button, caption))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        x = y = line_height = 0
        for button, caption in self.chips:
            fm = button.fontMetrics()
            width = min(self.width(), fm.horizontalAdvance(caption) + 32)
            height = button.sizeHint().expandedTo(button.minimumSize()).height()
            if x and x + width > self.width():
                x, y, line_height = 0, y + line_height + 8, 0
            text = fm.elidedText(caption, Qt.TextElideMode.ElideRight, max(0, width - 28))
            button.setText(text.replace("&", "&&"))
            button.setGeometry(x, y, width, height)
            line_height = max(line_height, height)
            x += width + 10
        self.setFixedHeight(y + line_height)


def chart_example():
    """Illustrative data only. The test button runs the actual SVG renderer."""
    pane = QWidget()
    layout = QVBoxLayout(pane)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(12)
    header = QHBoxLayout()
    header.addWidget(skill_heading("图表示例"))
    header.addStretch()
    header.addWidget(label("准确率   ·   示例数据", "font-size:12px;color:#a6b8ce;"))
    layout.addLayout(header)
    for name, value, color in (("基线模型", 62, "#638b9e"), ("加入检索", 78, "#469caa"), ("加入复核", 89, "#66ddda")):
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(label(name, "font-size:13px;color:#d0dbea;"))
        bar = QProgressBar()
        bar.setAccessibleName(name + "示例准确率")
        bar.setRange(0, 100)
        bar.setValue(value)
        bar.setTextVisible(False)
        bar.setFixedHeight(12)
        bar.setStyleSheet(theme_css(
            "QProgressBar {border:none; background:#243447; border-radius:5px;}"
            "QProgressBar::chunk {border-radius:5px; background:" + color + ";}"))
        row.addWidget(bar, 1)
        row.addWidget(label(f"{value}%", "font-weight:600;font-size:13px;color:#eaf4ff;"))
        layout.addLayout(row)
    return pane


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
        self.count.setText(f"共 {len(self.entries)} 步")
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


class StageEditor(QScrollArea):
    """Five independent instructions, with the workflow controls below them."""

    def __init__(self, original):
        super().__init__()
        self.setObjectName("SkillSteps")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setProperty("keepScrollbarsVisible", True)
        panel = QWidget()
        self.setWidget(panel)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.fields = {}
        self.headers = {}
        self.settings = {}
        self.profile = dict(original.workflow or {}) if original else {}
        values = (original.stages if original else None) or {}
        for number, (key, title) in enumerate(STAGES.items(), 1):
            frame = QFrame()
            frame.setObjectName("SkillStepFrame")
            box = QVBoxLayout(frame)
            box.setSpacing(0)
            box.setContentsMargins(1, 1, 1, 1)
            header = QPushButton()
            header.setObjectName("SkillStageHeader")
            header.setAccessibleName(title)
            header.setAutoDefault(False)
            header.setCheckable(True)
            header.setCursor(Qt.CursorShape.PointingHandCursor)
            line = QHBoxLayout(header)
            line.setContentsMargins(10, 6, 10, 6)
            line.setSpacing(10)
            badge = QLabel(f"{number:02}")
            badge.setObjectName("SkillStageIndex")
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setFixedSize(24, 24)
            preview = CatalogSubtitle()
            arrow = label("⌄", "font-size:16px;color:#a6b8ce;")
            for part in (badge, label(title, "font-weight:bold;"), preview, arrow):
                part.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                line.addWidget(part, int(part is preview))
            header.setFixedHeight(max(39, self.fontMetrics().height() + 16))
            box.addWidget(header)
            edit = QPlainTextEdit()
            edit.setObjectName("SkillStepText")
            edit.setStyleSheet("QPlainTextEdit#SkillStepText {padding-left:39px; padding-right:10px;}")
            edit.setAccessibleName(title + "阶段指令")
            edit.setPlaceholderText(f"填写{title}阶段的指令")
            edit.setPlainText(values.get(key, ""))
            edit.setTabChangesFocus(True)
            edit.setFixedHeight(max(59, self.fontMetrics().lineSpacing() * 3 + 8))
            box.addWidget(edit)
            edit.hide()
            preview.set_summary(edit.toPlainText() or "填写阶段指令")
            self.fields[key] = edit
            self.headers[key] = header
            header.toggled.connect(lambda checked, k=key, p=preview, a=arrow, b=badge:
                                   self._toggle(k, checked, p, a, b))
            layout.addWidget(frame)
        self.headers["plan"].setChecked(True)

        self.advanced = QPushButton("高级设置  ⌄")
        self.advanced.setObjectName("SkillStageOptions")
        self.advanced.setIcon(menu_symbol_icon("settings", color="#a6b8ce", size=16))
        self.advanced.setCursor(Qt.CursorShape.PointingHandCursor)
        self.advanced.setCheckable(True)
        self.advanced.setAutoDefault(False)
        layout.addWidget(self.advanced, 0, Qt.AlignmentFlag.AlignLeft)
        options = QWidget()
        row = QHBoxLayout(options)
        row.setContentsMargins(1, 0, 1, 4)
        for key, title, default, low, high in (("min_tasks", "最少子任务", 2, 1, 5),
                                                ("max_tasks", "最多子任务", 3, 1, 5),
                                                ("max_supplements", "最多补查次数", 1, 0, 3)):
            column = QVBoxLayout()
            column.addWidget(label(title, "color:#a6b8ce;font-size:12px;"))
            field = QSpinBox()
            field.setAccessibleName(title)
            field.setRange(low, high)
            field.setValue(self.profile.get(key, default))
            self.settings[key] = field
            column.addWidget(field)
            row.addLayout(column, 1)
        layout.addWidget(options)
        options.hide()
        self.advanced.toggled.connect(options.setVisible)
        self.advanced.toggled.connect(lambda on: self.advanced.setText("高级设置  " + ("⌃" if on else "⌄")))
        self.advanced.toggled.connect(lambda on: self._reveal(options) if on else None)
        layout.addStretch()

    def _reveal(self, widget):
        QTimer.singleShot(0, self, lambda: self.ensureWidgetVisible(widget, 0, 5))

    def _toggle(self, key, checked, preview, arrow, badge):
        if checked:
            for other, header in self.headers.items():
                if key != other:
                    header.setChecked(False)
        edit = self.fields[key]
        edit.setVisible(checked)
        preview.set_summary("" if checked else edit.toPlainText() or "填写阶段指令")
        arrow.setText("⌃" if checked else "⌄")
        frame = edit.parentWidget()
        frame.layout().setContentsMargins(1, 1, 1, 6 if checked else 1)
        for widget in (frame, badge):
            widget.setProperty("active", checked)
            widget.style().unpolish(widget)
            widget.style().polish(widget)
            widget.update()
        if checked:
            self._reveal(frame)

    def values(self):
        instructions = {key: field.toPlainText().strip() for key, field in self.fields.items()}
        for key, text in instructions.items():
            if not text:
                self.headers[key].setChecked(True)
                self.fields[key].setFocus()
                self._reveal(self.fields[key])
                raise ValueError(f"请填写「{STAGES[key]}」阶段的指令。")
        workflow = dict(self.profile, **{key: field.value() for key, field in self.settings.items()})
        if workflow["min_tasks"] > workflow["max_tasks"]:
            self.advanced.setChecked(True)
            self.settings["max_tasks"].setFocus()
            raise ValueError("最少子任务不能多于最多子任务。")
        return stage_body(instructions), workflow


class ProfileEditor(QDialog):
    """Edit custom skills or read-only endpoint profiles."""

    def __init__(self, parent, kind, catalog, original=None):
        super().__init__(parent)
        self.kind, self.original, self.catalog = kind, original, catalog
        self.setWindowTitle(("编辑" if original and original.custom else "新建") +
                            {"method": "技能", "tool": "工具", "mcp": "MCP 服务"}[kind])
        self.error = label("", "color:#fb967f;", wrap=True)
        title = original.name + ("" if original.custom else " Copy") if original else ""
        initial = (original.when or original.description) if original else ""
        if kind == "method":
            self._build_skill(title, initial)
        elif kind == "tool":
            self._build_tool(title, initial)
        else:
            self._build_endpoint(title, initial)

    def _build_tool(self, title, initial):
        from lumileaf.research_agent.openapi_tools import NO_PARAMS
        from .openapi_views import PayloadView
        from .typography import pixels

        original = self.original
        operation = original.operation if original else None
        self.tool_key = original.id if original else "user." + uuid4().hex
        height = max(40, pixels(24) + 16)
        self.setObjectName("GetToolEditor")
        self.setSizeGripEnabled(True)
        self.setStyleSheet(theme_css("""
            QDialog#GetToolEditor QScrollArea, QWidget#ToolFields { background:transparent; border:none; }
            QDialog#GetToolEditor QLineEdit, QDialog#GetToolEditor QComboBox {
                background:#101c2a; color:#e4ebf5; border:1px solid #36516a; border-radius:7px;
                padding:0 10px; min-height:%dpx; max-height:%dpx;
            }
            QDialog#GetToolEditor QComboBox { padding-right:36px; }
            QDialog#GetToolEditor QComboBox::drop-down { border:none; background:transparent; }
            QDialog#GetToolEditor QLineEdit:focus, QDialog#GetToolEditor QComboBox:focus,
            QDialog#GetToolEditor QComboBox:hover { border-color:#66ddda; }
        """ % (height - 2, height - 2)))
        page = QVBoxLayout(self)
        page.setContentsMargins(24, 22, 24, 18)
        page.setSpacing(16)
        body = QHBoxLayout()
        body.setSpacing(18)
        page.addLayout(body, 1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        form_widget = QWidget()
        form_widget.setObjectName("ToolFields")
        form = QVBoxLayout(form_widget)
        form.setContentsMargins(0, 0, 8, 0)
        form.setSpacing(14)
        area.setWidget(form_widget)
        body.addWidget(area, 10)
        self.preview = PayloadView("OpenAPI 定义")
        self.preview.editor.setAccessibleName("OpenAPI JSON 预览")
        body.addWidget(self.preview, 12)

        def field(parent, caption, widget, hint=""):
            group = QVBoxLayout()
            group.setSpacing(7)
            heading = QHBoxLayout()
            heading.addWidget(skill_heading(caption))
            if hint:
                heading.addStretch()
                heading.addWidget(label(hint, "color:#a6b8ce;"))
            group.addLayout(heading)
            widget.setAccessibleName(caption)
            group.addWidget(widget)
            parent.addLayout(group)
            return widget

        self.name = field(form, "工具名称", QLineEdit(title))
        self.name.setMaxLength(48)
        self.name.setPlaceholderText("英文名称，例如 Paper Search")
        self.desc = field(form, "用途", QLineEdit(initial))
        self.desc.setPlaceholderText("用中文说明研究 Agent 在什么情况下使用此工具")
        self.endpoint = field(form, "接口地址", QLineEdit(original.address if original else ""), "公网 HTTPS")
        self.endpoint.setPlaceholderText("https://example.org/search")
        self.endpoint.setTextMargins(pixels(34) + 16, 0, 0, 0)
        method = label("GET", "color:#66ddda; background:#10363e; font-weight:bold; border-radius:4px;")
        method.setParent(self.endpoint)
        method.setAlignment(Qt.AlignmentFlag.AlignCenter)
        method.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        method.setGeometry(9, 8, pixels(34) + 9, height - 16)
        steps = original.steps.split("|") if original else ["q", "JSON"]
        self.params = field(form, "允许发送的参数", QLineEdit("" if steps[0] == NO_PARAMS else steps[0]), "逗号分隔")
        self.params.setPlaceholderText("例如，q, limit, page")
        form.addWidget(label("在地址中用 {id} 标记路径参数，无参数时可留空。",
                             "color:#a6b8ce;", wrap=True))
        controls = QHBoxLayout()
        controls.setSpacing(14)
        form.addLayout(controls)
        auth = operation["auth"] if operation else {}
        index = 0 if not auth else 1 if auth["type"] == "bearer" else 2 if auth["in"] == "header" else 3
        self.auth = field(controls, "认证方式", combo(["无需认证", "Bearer Token", "API Key · 请求头",
                                                       "API Key · 查询参数"], index))
        formats = {"JSON": "application/json", "纯文本": "text/plain", "XML": "application/xml",
                   "CSV": "text/csv", "HTML": "text/html", "YAML": "application/yaml"}
        self.output = field(controls, "返回格式", Dropdown())
        for caption, mime in formats.items():
            self.output.addItem(caption, mime)
        saved = operation["mime"] if operation else steps[1]
        saved = formats.get(saved.upper(), "text/plain" if saved.lower() in ("text", "文本") else saved)
        if saved not in formats.values():
            self.output.addItem(saved, saved)
        self.output.setCurrentIndex(self.output.findData(saved))
        for i, control in enumerate((self.auth, self.output)):
            control.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            controls.setStretch(i, 4 if i == 0 else 3)
        key_row = QWidget()
        key_form = QVBoxLayout(key_row)
        key_form.setContentsMargins(0, 0, 0, 0)
        self.key_field = field(key_form, "认证字段名", QLineEdit(auth.get("name", "X-API-Key")), "请勿填写密钥")
        form.addWidget(key_row)
        self.auth.currentIndexChanged.connect(lambda i: key_row.setVisible(i >= 2))
        key_row.setVisible(index >= 2)
        form.addStretch(1)
        self.error.hide()
        page.addWidget(self.error)
        footer = QHBoxLayout()
        footer.addWidget(label("保存后默认停用。密钥可在工具详情中单独配置。", "color:#a6b8ce;", wrap=True), 1)
        self.preview_button = action("预览 JSON", self.preview.open_full)
        self.preview_button.setAutoDefault(False)
        footer.addWidget(self.preview_button)
        footer.addWidget(action("取消", self.reject))
        footer.addWidget(action("保存工具", self.accept, primary=True))
        page.addLayout(footer)
        screen = self.screen().availableGeometry()
        self.preview_width = 520 + pixels(360)
        width = min(800 + pixels(320), int(screen.width() * .94))
        self.resize(width if width >= self.preview_width else min(width, pixels(600)),
                    min(636, int(screen.height() * .88)))
        self.setMinimumSize(min(280 + pixels(180), self.width()), min(420, self.height()))
        self.refresh_preview = QTimer(self)
        self.refresh_preview.setSingleShot(True)
        self.refresh_preview.timeout.connect(self._preview_tool)

        def schedule_preview():
            self.preview_button.setEnabled(False)
            self.preview.copy.setEnabled(False)
            self.preview.zoom.setEnabled(False)
            self.refresh_preview.start(120)

        for w in (self.name, self.desc, self.endpoint, self.params, self.key_field):
            w.textChanged.connect(schedule_preview)
        for w in (self.auth, self.output):
            w.currentIndexChanged.connect(self._preview_tool)
        self._preview_tool()

    def _tool_entry(self):
        from lumileaf.research_agent.openapi_tools import make_entry, manual
        index = self.auth.currentIndex()
        auth = ({} if not index else {"type": "bearer"} if index == 1 else
                {"type": "apiKey", "name": self.key_field.text().strip(), "in": "header" if index == 2 else "query"})
        spec = manual(self.endpoint.text().strip(), self.params.text().strip(), self.output.currentData(),
                      auth, self.original.operation if self.original else None)
        if not self.original or not self.original.operation:
            spec["operationId"] = "get_" + self.tool_key.split(".")[-1]
        return make_entry(self.name.text().strip(), self.desc.text().strip(), spec, key=self.tool_key)

    def _preview_tool(self):
        from lumileaf.research_agent.openapi_tools import export_document
        self.refresh_preview.stop()
        self.error.hide()
        self.preview_button.setEnabled(False)
        try:
            if not all(w.text().strip() for w in (self.name, self.desc, self.endpoint)):
                self.preview.display("", status="JSON", hint="填写工具名称、用途和接口地址后，\n这里会显示可导出的 OpenAPI 定义。")
                return
            self.preview.display(export_document(self._tool_entry()), status="JSON")
            self.preview_button.setEnabled(True)
        except ValueError as exc:
            self.preview.display("", status="JSON", hint=str(exc))

    def _build_endpoint(self, title, initial):
        original = self.original
        self.resize(540, 480)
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
        self.name.setPlaceholderText("英文名称，例如 Paper Index")
        self.desc = field("用途", initial)
        self.desc.setPlaceholderText("用中文说明服务用途")
        self.endpoint = field("远程 MCP 地址", original.address if original else "")
        self.endpoint.setPlaceholderText("https://example.org/mcp")
        box.addWidget(label("自定义 MCP 仅保存配置，不发送请求。请勿输入密钥或私人地址。", "color:#a6b8ce;"))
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
        self.name.setPlaceholderText("英文名称，例如 Reproduction Check")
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
        self.desc.setPlaceholderText("用中文说明研究 Agent 在什么情况下使用这项技能")
        form.addWidget(self.desc)
        form.addSpacing(6)
        divider = QFrame()
        divider.setObjectName("SkillEditorDivider")
        divider.setFixedHeight(1)
        form.addWidget(divider)
        form.addSpacing(2)
        mode = QHBoxLayout()
        mode.addWidget(skill_heading("执行指令"))
        mode.addStretch()
        switch = QFrame()
        switch.setObjectName("SkillPickerTabs")
        tabs = QHBoxLayout(switch)
        tabs.setContentsMargins(3, 3, 3, 3)
        tabs.setSpacing(3)
        self.modes = []
        for text, icon in (("顺序步骤", "text"), ("分阶段编排", "flow")):
            button = QPushButton(text)
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setAutoDefault(False)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setIcon(menu_symbol_icon(icon, size=32))
            button.toggled.connect(lambda on, b=button, symbol=icon: b.setIcon(
                menu_symbol_icon(symbol, color="#66ddda" if on else "#a6b8ce", size=32)))
            button.setMinimumWidth(button.sizeHint().width() + 10)
            self.modes.append(button)
            tabs.addWidget(button)
        mode.addWidget(switch)
        form.addLayout(mode)
        staged = original is not None and original.workflow is not None
        self.steps = StepEditor(original.steps.split("|") if original and not staged else [""])
        form.addWidget(self.steps, 1)
        self.stages = StageEditor(original)
        form.addWidget(self.stages, 1)
        self.modes[1].toggled.connect(self._switch_mode)
        self.modes[int(staged)].setChecked(True)
        self._switch_mode(staged)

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
        height = 706 + max(0, self.fontMetrics().lineSpacing() - 18) * 9
        self.resize(min(840, screen.width()), min(height, screen.height() - 72))
        self._layout_skill()

    def _switch_mode(self, staged):
        self.error.hide()
        self.steps.setVisible(not staged)
        self.stages.setVisible(staged)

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
        if self.kind == "tool" and hasattr(self, "preview_width"):
            compact = self.width() < self.preview_width
            self.preview.setVisible(not compact)
            self.preview_button.setVisible(compact)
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
        workflow = None
        if self.kind == "method":
            if self.pending is not None:
                self.pending = None
                self._layout_skill()
                return
            deps = self.picker.selected()
            if self.modes[1].isChecked():
                try:
                    body, workflow = self.stages.values()
                except ValueError as exc:
                    self._invalid(str(exc))
                    return
                parts = [body]
            else:
                parts = [edit.toPlainText().strip() for edit in self.steps.fields]
            if "" in parts:
                index = parts.index("")
                self._invalid(f"请填写第 {index+1} 步，或删除这个步骤。")
                self.steps.focus_step(index)
                return
        elif self.kind == "tool":
            self.refresh_preview.stop()
            try:
                a = self._tool_entry()
            except ValueError as exc:
                self._invalid(str(exc))
                return
            return self._save_entry(a, a.id)
        else:
            parts = [s.strip() for s in self.steps.toPlainText().splitlines() if s.strip()]
        if not all(parts) or (workflow is None and any("|" in v for v in parts)):
            self._invalid("请完整填写字段，步骤中请勿使用分隔符 |")
            return
        description = self.desc.toPlainText() if self.kind == "method" else self.desc.text()
        if self.kind == "method" and len(description.strip()) > 1024:
            self._invalid("技能适用场景最多 1024 个字符")
            return
        a = Entry(key, self.kind, self.name.text().strip(), "我的创建",
                  {"method": "edit", "tool": "settings", "mcp": "link"}[self.kind],
                  False, description.strip(), "|".join(parts), " ".join(deps),
                  "" if self.kind == "method" else self.endpoint.text().strip(), workflow=workflow)
        self._save_entry(a, key)

    def _save_entry(self, a, key):
        try:
            validate_profile(a)
            if any(other.id != key and a.name == other.name for other in self.catalog.values()):
                raise ValueError("该名称已存在，请换一个名称。")
        except ValueError as exc:
            self._invalid(str(exc))
            return
        self.entry = a
        super().accept()
