"""Tool and MCP selection for the skill editor. Selection never changes grants."""

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from lumileaf.research_agent.capabilities import MCP_SERVER
from .capability_labels import matches as matches_entry, search_key
from .theme import theme_color
from .work_rail import menu_symbol_icon


def _icon(symbol, color="#a6b8ce"):
    icon = QLabel()
    pixmap = menu_symbol_icon(symbol, color=color, size=34).pixmap(34, 34)
    pixmap.setDevicePixelRatio(2)
    icon.setPixmap(pixmap)
    return icon


class _Choice(QCheckBox):
    """Keep long custom names inside the panel and make the whole row clickable."""

    def __init__(self, item):
        super().__init__(item.name)
        self.item = item
        self.setObjectName("SkillChoice")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(item.name + (" · 未接入" if item.preview else ""))
        self.setToolTip(item.name + "\n" + item.description)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        space = self.width() - 44
        if self.item.preview:
            space -= self.fontMetrics().horizontalAdvance("未接入") + 8
        title = self.fontMetrics().elidedText(self.item.name, Qt.TextElideMode.ElideRight, max(0, space))
        self.setText(title.replace("&", "&&"))

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.item.preview:
            painter = QPainter(self)
            painter.setPen(QColor(theme_color("#a6b8ce")))
            painter.drawText(self.rect().adjusted(0, 0, -8, 0),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "未接入")


class DependencyPicker(QFrame):
    changed = Signal()
    categories = {"tool": "工具", "mcp": "MCP 服务"}

    def __init__(self, catalog, selected):
        super().__init__()
        self.setObjectName("SkillPicker")
        self.category = "tool"
        self.queries = dict.fromkeys(self.categories, "")
        self.tabs = {}
        box = QVBoxLayout(self)
        box.setContentsMargins(16, 22, 16, 16)
        box.setSpacing(11)
        title = QHBoxLayout()
        title.addWidget(_icon("matrix", "#66ddda"))
        heading = QLabel("关联工具与服务")
        heading.setObjectName("SkillSectionTitle")
        title.addWidget(heading)
        title.addStretch()
        self.count = QLabel()
        self.count.setObjectName("SkillLibrarySection")
        title.addWidget(self.count)
        box.addLayout(title)

        switch = QFrame()
        switch.setObjectName("SkillPickerTabs")
        tabs = QHBoxLayout(switch)
        tabs.setContentsMargins(3, 3, 3, 3)
        tabs.setSpacing(3)
        for key, name in self.categories.items():
            button = QPushButton(name)
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setAutoDefault(False)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            button.clicked.connect(lambda checked, k=key: self.show_group(k))
            self.tabs[key] = button
            tabs.addWidget(button, 1)
        box.addWidget(switch)

        self.search = QLineEdit()
        self.search.setObjectName("SkillDependencySearch")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(menu_symbol_icon("search", size=32), QLineEdit.ActionPosition.LeadingPosition)
        self.search.installEventFilter(self)
        self.search.textChanged.connect(self.filter_items)
        box.addWidget(self.search)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("SkillDependencies")
        self.scroll.setProperty("keepScrollbarsVisible", True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidgetResizable(True)
        content = QWidget()
        choices = QVBoxLayout(content)
        choices.setContentsMargins(0, 0, 0, 0)
        choices.setSpacing(2)
        self.checks = {}
        for item in catalog.values():
            if item.category in self.categories and item.id != MCP_SERVER:
                check = _Choice(item)
                check.setChecked(item.id in selected)
                check.toggled.connect(self._update_count)
                self.checks[item.id] = check
        # Keep real tools above simulations without changing the stored dependency order.
        for check in sorted(self.checks.values(), key=lambda c: c.item.preview):
            choices.addWidget(check)
        self.empty = QLabel()
        self.empty.setObjectName("SkillLibraryMuted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setMinimumHeight(80)
        choices.addWidget(self.empty)
        choices.addStretch()
        self.scroll.setWidget(content)
        box.addWidget(self.scroll, 1)
        divider = QFrame()
        divider.setObjectName("SkillEditorDivider")
        divider.setFixedHeight(1)
        box.addWidget(divider)
        note = QHBoxLayout()
        note.addWidget(_icon("shield"), 0, Qt.AlignmentFlag.AlignTop)
        message = QLabel("关联后仍需单独授权")
        message.setObjectName("SkillLibraryMuted")
        message.setWordWrap(True)
        note.addWidget(message, 1)
        box.addLayout(note)
        self.show_group("tool")
        self._update_count()

    def eventFilter(self, watched, event):
        if (watched is self.search and event.type() == QEvent.Type.KeyPress
                and event.key() == Qt.Key.Key_Escape and self.search.text()):
            self.search.clear()
            return True
        return super().eventFilter(watched, event)

    def show_group(self, category):
        self.category = category
        self.tabs[category].setChecked(True)
        title = "搜索" + self.categories[category]
        self.search.setPlaceholderText(title)
        self.search.setAccessibleName(title)
        query = self.queries[category]
        if self.search.text() == query:
            self.filter_items(query)
        else:
            self.search.setText(query)

    def filter_items(self, text):
        self.queries[self.category] = text
        term = search_key(text)
        matches = 0
        totals = dict.fromkeys(self.categories, 0)
        for check in self.checks.values():
            item = check.item
            totals[item.category] += 1
            show = item.category == self.category and matches_entry(item, term)
            check.setVisible(show)
            matches += show
        for key, button in self.tabs.items():
            count = f"{matches}/" if key == self.category and term else ""
            button.setText(f"{self.categories[key]}  {count}{totals[key]}")
        self.empty.setText("未找到匹配的" + self.categories[self.category])
        self.empty.setVisible(not matches)
        self.scroll.verticalScrollBar().setValue(0)

    def selected(self):
        return [key for key, check in self.checks.items() if check.isChecked()]

    def _update_count(self):
        self.count.setText(f"已选 {len(self.selected())} 项")
        self.changed.emit()
