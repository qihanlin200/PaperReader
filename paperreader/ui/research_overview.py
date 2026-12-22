"""Cards for the research discussion overview."""
from PySide6.QtCore import QEvent, Qt, QUrl, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from paperreader.ui.work_rail import menu_symbol_icon


class WrappedOverviewLabel(QLabel):
    def update_wrapped_height(self):
        # A previous long answer must not constrain a shorter replacement.
        self.setMinimumHeight(0)
        if self.wordWrap() and self.width() > 0:
            self.setMinimumHeight(max(0, self.heightForWidth(self.width())))
        self.updateGeometry()

    def setText(self, text):
        if self.text() == text:
            return
        super().setText(text)
        self.update_wrapped_height()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.update_wrapped_height()


def label(value, style="", *, wrap=False):
    widget = WrappedOverviewLabel(value) if wrap else QLabel(value)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setObjectName(style)
    widget.setWordWrap(wrap)
    widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    if wrap:
        widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
    return widget


def divider():
    line = QFrame()
    line.setObjectName("ResearchOverviewDivider")
    line.setFixedHeight(1)
    return line


class OverviewCard(QFrame):
    def __init__(self, title, symbol, wheel_filter):
        super().__init__()
        self.setObjectName("ResearchOverview")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.snapshot = None
        self.wheel_filter = wheel_filter
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        header = QHBoxLayout()
        self.symbol = symbol
        self.icon = QLabel()
        self.refresh_icon()
        header.addWidget(self.icon)
        header.addWidget(label(title, "ResearchOverviewTitle"), 1)
        self.count = label("", "ResearchOverviewAccent")
        header.addWidget(self.count)
        layout.addLayout(header)
        self.body = QVBoxLayout()
        self.body.setSpacing(8)
        layout.addLayout(self.body)
        layout.addStretch()

    def refresh_icon(self):
        self.icon.setPixmap(menu_symbol_icon(self.symbol, color="#66ddda").pixmap(22, 22))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.StyleChange and hasattr(self, "icon"):
            self.refresh_icon()

    def replace(self, snapshot):
        if snapshot == self.snapshot:
            return False
        self.snapshot = snapshot
        while self.body.count():
            widget = self.body.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        return True

    def add(self, widget):
        self.body.addWidget(widget)
        widget.installEventFilter(self.wheel_filter)
        for child in widget.findChildren(QWidget):
            child.installEventFilter(self.wheel_filter)


class OverviewButton(QPushButton):
    """Size the clickable surface using its wrapped labels."""
    def __init__(self):
        super().__init__()
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def sizeHint(self):
        return self.layout().sizeHint() if self.layout() else super().sizeHint()

    def minimumSizeHint(self):
        return self.layout().minimumSize() if self.layout() else super().minimumSizeHint()

    def heightForWidth(self, width):
        layout = self.layout()
        if layout and layout.hasHeightForWidth():
            return layout.totalHeightForWidth(width)
        return self.sizeHint().height()


def clickable(style, accessible, callback):
    button = OverviewButton()
    button.setObjectName(style)
    button.setAccessibleName(accessible)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.clicked.connect(callback)
    return button


class ClarificationList(QWidget):
    submitted = Signal(str)

    def __init__(self, options):
        super().__init__()
        self.options = tuple(options)
        self.rows = []
        self.selected = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(6)
        for index, option in enumerate(options):
            row = clickable("ClarificationOption", option, lambda checked, i=index: self.select(i, checked))
            row.setCheckable(True)
            line = QHBoxLayout(row)
            line.setContentsMargins(10, 9, 12, 9)
            line.setSpacing(10)
            number = label(str(index + 1), "ClarificationNumber")
            number.setAlignment(Qt.AlignmentFlag.AlignCenter)
            line.addWidget(number, 0, Qt.AlignmentFlag.AlignVCenter)
            line.addWidget(label(option, wrap=True), 1)
            mark = label("", "ResearchOverviewAccent")
            mark.setMinimumWidth(20)
            mark.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            line.addWidget(mark)
            self.rows.append((row, mark))
            layout.addWidget(row)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.entry = QLineEdit()
        self.entry.setAccessibleName("自定义追问")
        self.entry.setPlaceholderText("输入你的问题…")
        self.entry.setMinimumWidth(0)
        self.entry.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.send = QPushButton("发送 ↑")
        self.send.setObjectName("Primary")
        self.send.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
        self.send.setAccessibleName("发送追问")
        self.send.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send.setEnabled(False)
        self.send.clicked.connect(self.submit)
        self.entry.returnPressed.connect(self.submit)
        self.entry.textChanged.connect(self.update_send)
        bottom.addWidget(self.entry, 1)
        bottom.addWidget(self.send)
        layout.addLayout(bottom)

    def select(self, index, checked, *, focus=True):
        self.selected = index if checked else None
        for i, (row, mark) in enumerate(self.rows):
            row.setChecked(i == self.selected)
            mark.setText("✓" if i == self.selected else "")
        self.entry.setPlaceholderText("可补充细节…" if checked else "输入你的问题…")
        self.update_send()
        if focus:
            self.entry.setFocus()

    def update_send(self):
        self.send.setEnabled(self.selected is not None or bool(self.entry.text().strip()))

    def submit(self):
        if self.send.isEnabled():
            choice = self.options[self.selected] if self.selected is not None else ""
            self.submitted.emit("\n".join(filter(None, (choice, self.entry.text().strip()))))


class SubtaskOverview(OverviewCard):
    def __init__(self, wheel_filter, open_detail):
        super().__init__("子任务", "group", wheel_filter)
        self.open_detail = open_detail

    def set_tasks(self, index, tasks, activity):
        # Only the task list determines the widget tree. Progress updates and
        # trace messages change the existing labels without replacing buttons.
        if self.replace((index, tuple(t["title"] for t in tasks))):
            for number, task in enumerate(tasks, 1):
                self.add(SubtaskButton(index, number, task["title"], self.open_detail))
        finished = sum(task["status"] == "已完成" for task in tasks)
        self.count.setText(f"{finished}/{len(tasks)} 已完成")
        for pos, task in enumerate(tasks):
            current = activity.get(f"task-{pos+1}", "正在执行子任务") if isinstance(activity, dict) else activity
            self.body.itemAt(pos).widget().bind(task, current)


class SubtaskButton(OverviewButton):
    def __init__(self, index, number, title, open_detail):
        super().__init__()
        self.title = title
        self.snapshot = None
        target = QUrl(f"research-subtask:{index}-{number}")
        self.clicked.connect(lambda: open_detail(target))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(9, 9, 9, 9)
        layout.setSpacing(7)
        row = QHBoxLayout()
        row.setSpacing(7)
        self.marker = label("")
        self.marker.setFixedSize(18, 18)
        self.marker.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.marker, 0, Qt.AlignmentFlag.AlignTop)
        content = QVBoxLayout()
        content.setSpacing(4)
        content.addWidget(label(f"{number:02d}  {title}", "ResearchTaskName", wrap=True))
        self.detail = label("", "ResearchOverviewMuted", wrap=True)
        content.addWidget(self.detail)
        row.addLayout(content, 1)
        self.badge = label("")
        row.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(label("›", "ResearchOverviewMuted"))
        layout.addLayout(row)
        self.line = divider()
        layout.addWidget(self.line)
        self.footer = QWidget()
        footer = QHBoxLayout(self.footer)
        footer.setContentsMargins(0, 0, 0, 0)
        footer.addWidget(label("◌", "ResearchOverviewAccent"))
        self.activity = label("", "ResearchOverviewMuted", wrap=True)
        footer.addWidget(self.activity, 1)
        footer.addWidget(label("查看详情 ›", "ResearchOverviewAccent"))
        layout.addWidget(self.footer)

    @staticmethod
    def _style(widget, name):
        if widget.objectName() != name:
            widget.setObjectName(name)
            if widget.testAttribute(Qt.WidgetAttribute.WA_WState_Polished):
                widget.style().unpolish(widget)
                widget.style().polish(widget)
                widget.update()

    def bind(self, task, current):
        status = task["status"]
        running = status == "执行中"
        refs = len(task.get("refs", []))
        detail = (task.get("question") if running else "") or (f"{refs} 条证据" if refs else "")
        if running:
            self.activity.setText(current)
        if self.snapshot == (status, detail):
            return
        self.snapshot = status, detail
        self.setAccessibleName(f"{self.title}，{status}")
        self._style(self, "ResearchSubtaskRunning" if running else "ResearchSubtaskRow")
        self.marker.setText({"已完成": "✓", "执行中": "◉", "待执行": "○"}.get(status, "!"))
        self._style(self.marker, "ResearchTaskMark" if status == "已完成" else
                    "ResearchOverviewAccent" if running else "ResearchOverviewMuted")
        self.detail.setText(detail)
        self.detail.setVisible(bool(detail))
        self.badge.setText(status)
        self._style(self.badge, "ResearchOverviewAccent" if status == "已完成" else
                    "ResearchTaskActiveBadge" if running else "ResearchTaskBadge")
        self.line.setVisible(running)
        self.footer.setVisible(running)


class EvidenceOverview(OverviewCard):
    def __init__(self, wheel_filter, open_detail, open_matrix):
        super().__init__("证据要点", "clipboard", wheel_filter)
        self.open_detail = open_detail
        self.open_matrix = open_matrix

    def set_evidence(self, index, sources, *, awaiting_evidence=False, refs=None, branch=""):
        numbers = range(1, len(sources)+1) if refs is None else [i for i in refs if 0 < i <= len(sources)]
        entries = [(i, sources[i-1]["title"], " ".join(sources[i-1]["text"].split())) for i in numbers[:3]]
        if not self.replace((index, entries, len(numbers), awaiting_evidence and not entries, branch)):
            return
        self.count.setText(f"分支 {branch}" if branch else "")
        if not entries:
            self.add(label("等待取证" if awaiting_evidence else "本轮未找到可引用的证据", "ResearchOverviewMuted", wrap=True))
            return
        for number, title, excerpt in entries:
            self.add(divider())
            target = QUrl(f"research-content:{index}-{number}")
            card = clickable("ResearchEvidencePoint", title, lambda _, url=target: self.open_detail(url))
            layout = QHBoxLayout(card)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(label("●", "ResearchOverviewAccent"), 0, Qt.AlignmentFlag.AlignTop)
            summary = excerpt[:96] + ("…" if len(excerpt) > 96 else "")
            excerpt_label = label(summary or title, wrap=True)
            layout.addWidget(excerpt_label, 1)
            card.setMinimumHeight(excerpt_label.fontMetrics().lineSpacing() + 8)
            self.add(card)
        self.add(divider())
        footer = clickable("ResearchEvidencePoint", "查看引用矩阵", self.open_matrix)
        layout = QHBoxLayout(footer)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(label(f"共 {len(numbers)} 条证据要点", "ResearchOverviewMuted"), 1)
        layout.addWidget(label("›", "ResearchOverviewAccent"))
        self.add(footer)
