"""Topic-scoped knowledge base, library picker and unlink confirmation."""
from pathlib import Path

from PySide6.QtCore import QPointF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QStyle, QStyleOptionButton, QToolButton, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from lumileaf.ui.dropdown import Dropdown
from lumileaf.ui.elided_label import ElidedLabel
from lumileaf.ui.row_hover import RowHoverDelegate
from lumileaf.ui.theme import theme_color
from lumileaf.ui.typography import pixels
from lumileaf.ui.work_rail import menu_symbol_icon


class ResearchCheckBox(QCheckBox):
    def __init__(self, text):
        super().__init__(text)
        self.setObjectName("ResearchCheckBox")

    def hitButton(self, point):
        return self.rect().contains(point)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.isChecked():
            return
        option = QStyleOptionButton()
        self.initStyleOption(option)
        rect = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(theme_color("#092426")), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        x, y = rect.center().x(), rect.center().y()
        painter.drawLine(QPointF(x - 4, y), QPointF(x - 1, y + 3))
        painter.drawLine(QPointF(x - 1, y + 3), QPointF(x + 5, y - 4))
        painter.end()


def label(text, style="Muted"):
    widget = QLabel()
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setText(text)
    widget.setObjectName(style)
    return widget


def search_field(hint):
    field = QLineEdit()
    field.setObjectName("KnowledgeSearch")
    field.setPlaceholderText(hint)
    field.setAccessibleName(hint)
    field.setClearButtonEnabled(True)
    field.addAction(menu_symbol_icon("search"), QLineEdit.ActionPosition.LeadingPosition)
    return field


class SourceDelegate(RowHoverDelegate):
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        # The embedded row renders the title. Keep it in the model for accessibility.
        option.text = ""


class SourceRow(QWidget):
    def __init__(self, source, details):
        super().__init__()
        paper = source["kind"] == "paper"
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 6, 10, 6)
        layout.setSpacing(10)
        suffix = Path(source["title"]).suffix[1:].upper()
        kind = "PDF" if paper else {"MARKDOWN": "MD", "MERMAID": "MMD"}.get(suffix, suffix or "TXT")
        badge = label(kind, "KnowledgePDF" if paper else "KnowledgeFile")
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedSize(pixels(48), pixels(38))
        layout.addWidget(badge)
        body = QVBoxLayout()
        body.setSpacing(3)
        for text, style in ((source["title"], "KnowledgeName"), (details, "KnowledgeMeta")):
            line = ElidedLabel()
            line.setObjectName(style)
            line.set_full_text(" ".join(text.split()))
            body.addWidget(line)
        layout.addLayout(body, 1)
        self.open = QPushButton("阅读" if paper else "预览")
        self.open.setObjectName("KnowledgeOpen")
        self.open.setToolTip("在阅读模式打开 PDF" if paper else "在右侧预览文本")
        self.remove = QToolButton()
        self.remove.setObjectName("KnowledgeRemove")
        self.remove.setIcon(menu_symbol_icon("trash"))
        self.remove.setIconSize(QSize(17, 17))
        self.remove.setToolTip("从知识库移出")
        for control in (self.open, self.remove):
            control.setAccessibleName(f"{control.toolTip()} · {source['title']}")
            control.setCursor(Qt.CursorShape.PointingHandCursor)
            layout.addWidget(control)


class KnowledgePage(QWidget):
    remove_requested = Signal(object)

    def __init__(self):
        super().__init__()
        self.topic_id = None
        self.running = False
        self.rows_ready = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 10, 8, 0)
        layout.setSpacing(14)
        self.header = QHBoxLayout()
        summary = QVBoxLayout()
        summary.setSpacing(4)
        self.title = ElidedLabel()
        self.title.setObjectName("KnowledgeTitle")
        summary.addWidget(self.title)
        self.count = ElidedLabel()
        self.count.setObjectName("Muted")
        summary.addWidget(self.count)
        self.header.addLayout(summary, 1)
        imports = QHBoxLayout()
        imports.setSpacing(8)
        self.from_library = QPushButton("从论文库导入")
        self.from_library.setIcon(menu_symbol_icon("library"))
        self.from_local = QPushButton("＋ 本地导入")
        self.from_local.setObjectName("Primary")
        self.from_local.setToolTip("可多选 PDF、Word、Excel、Markdown 和文本等文件。单个文件限 32 MB，提取文本限 2 MB。")
        imports.addWidget(self.from_library)
        imports.addWidget(self.from_local)
        self.header.addLayout(imports)
        layout.addLayout(self.header)
        filters = QHBoxLayout()
        self.search = search_field("搜索标题或文件名")
        filters.addWidget(self.search, 1)
        self.kind = Dropdown()
        self.kind.setAccessibleName("文档类型")
        self.kind.addItems(["全部类型", "PDF", "其他文档"])
        filters.addWidget(self.kind)
        layout.addLayout(filters)
        self.sources = QListWidget()
        self.sources.setObjectName("ResearchSourceList")
        self.sources.setAccessibleName("课题知识库文档")
        self.sources.setItemDelegate(SourceDelegate(self.sources))
        self.sources.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sources.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        layout.addWidget(self.sources, 1)
        self.empty = QWidget()
        empty = QVBoxLayout(self.empty)
        empty.setSpacing(12)
        empty.addStretch(1)
        self.symbol = QLabel()
        self.empty_title = label("", "KnowledgeTitle")
        self.hint = label("")
        self.hint.setWordWrap(True)
        for line in (self.symbol, self.empty_title, self.hint):
            line.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.addWidget(line)
        self.create_topic = QPushButton("＋ 新建课题")
        self.create_topic.setObjectName("Primary")
        self.clear = QPushButton("清除筛选")
        self.clear.clicked.connect(self.reset_filters)
        empty.addWidget(self.create_topic, 0, Qt.AlignmentFlag.AlignCenter)
        empty.addWidget(self.clear, 0, Qt.AlignmentFlag.AlignCenter)
        empty.addStretch(2)
        layout.addWidget(self.empty, 1)
        self.search.textChanged.connect(self.filter_sources)
        self.kind.currentIndexChanged.connect(self.filter_sources)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        direction = QHBoxLayout.Direction
        self.header.setDirection(direction.TopToBottom if self.width() < pixels(490) else direction.LeftToRight)

    def reset_filters(self):
        self.search.clear()
        self.kind.setCurrentIndex(0)

    def bind(self, space):
        topic_id = space["id"] if space else None
        sources = space["sources"] if space else []
        if self.topic_id != topic_id or not sources:
            self.reset_filters()
        self.topic_id = topic_id
        self.sources.clear()
        self.title.set_full_text(space["name"] if space else "")
        for widget in (self.title, self.count, self.from_local, self.from_library):
            widget.setVisible(space is not None)
        self.rows_ready = False
        for source in sources:
            item = QListWidgetItem(source["title"], self.sources)
            item.setData(Qt.ItemDataRole.UserRole, source["kind"])
            item.setSizeHint(QSize(0, pixels(68)))
        self.filter_sources()

    def populate_rows(self, space, library):
        # Switching conversations should not build widgets or query the library for a hidden tab.
        if self.rows_ready or not space:
            return
        sources = space["sources"]
        papers = {}
        if any(source["kind"] == "paper" for source in sources):
            groups = {g["id"]: g["name"] for g in library.list_groups()}
            if groups:
                papers = {p["id"]: groups.get(p["group_id"], "未分组") for p in library.list_metadata()}
        for number, source in enumerate(sources, 1):
            if source["kind"] == "paper":
                details = "论文库"
                if source["id"] in papers:
                    details += "  ·  " + papers[source["id"]]
            else:
                text = source["text"]
                details = f"{len(text):,} 字符  ·  " + " ".join(text[:120].split())
            item = self.sources.item(number - 1)
            row = SourceRow(source, f"#{number:02}   ·   {details}")
            row.open.clicked.connect(lambda checked=False, entry=item: self.sources.itemActivated.emit(entry))
            row.remove.clicked.connect(lambda checked=False, entry=item: self.remove_requested.emit(entry))
            row.remove.setEnabled(not self.running)
            self.sources.setItemWidget(item, row)
        self.rows_ready = True

    def set_running(self, running):
        if running == self.running:
            return
        self.running = running
        if self.rows_ready:
            for index in range(self.sources.count()):
                self.sources.itemWidget(self.sources.item(index)).remove.setEnabled(not running)
        self.filter_sources()

    def filter_sources(self):
        words = self.search.text().casefold().split()
        kind = (None, "paper", "text")[self.kind.currentIndex()]
        total = self.sources.count()
        found = 0
        for index in range(total):
            item = self.sources.item(index)
            match = (not kind or item.data(Qt.ItemDataRole.UserRole) == kind) and all(
                word in item.text().casefold() for word in words)
            item.setHidden(not match)
            found += int(match)
        result = str(total) if found == total else f"{found} / {total}"
        scope = "研究运行中，暂时无法移出" if self.running else "本课题的会话共享"
        self.count.set_full_text(f"{result} 份文档  ·  {scope}")
        self.sources.setVisible(bool(found))
        self.search.setVisible(bool(total))
        self.kind.setVisible(bool(total))
        self.empty.setVisible(not found)
        if found:
            return
        self.create_topic.setVisible(self.topic_id is None)
        self.clear.setVisible(bool(total))
        self.symbol.setPixmap(menu_symbol_icon("search" if total else "library", color="#66ddda", size=44).pixmap(44, 44))
        if self.topic_id is None:
            title, hint = "还没有课题", "新建或选择一个课题，即可管理它的知识库。"
        elif total:
            title, hint = "没有匹配的文档", "换个关键词，或清除类型筛选。"
        else:
            title, hint = "还没有文档", "从论文库选择论文，或从本地导入 PDF、Word、Excel、Markdown 等文件。"
        self.empty_title.setText(title)
        self.hint.setText(hint)


class PaperPicker(QDialog):
    def __init__(self, parent, library, linked, topic):
        super().__init__(parent)
        self.setWindowTitle("从论文库导入")
        self.resize(560, 460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 18)
        layout.setSpacing(12)
        layout.addWidget(label("选择论文", "KnowledgeTitle"))
        target = ElidedLabel()
        target.setObjectName("Muted")
        target.set_full_text(f"导入到「{topic}」  ·  仅显示未导入的论文")
        layout.addWidget(target)
        self.search = search_field("搜索论文标题")
        layout.addWidget(self.search)
        self.tree = QTreeWidget()
        self.tree.setObjectName("KnowledgePicker")
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(16)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(self.tree, 1)
        self.empty = label("没有可添加的论文")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty, 1)
        groups = library.list_groups()
        by_group = {group["id"]: [] for group in groups}
        ungrouped = []
        for paper in library.list_metadata():
            if paper["id"] not in linked:
                by_group.get(paper["group_id"], ungrouped).append(paper)
        sections = [(group["name"], by_group[group["id"]]) for group in groups]
        sections.append(("未分组", ungrouped))
        self.choices = []
        for title, papers in sections:
            if not papers:
                continue
            group = QTreeWidgetItem(self.tree, [f"{title}（{len(papers)}）"])
            group.setIcon(0, menu_symbol_icon("folder"))
            group.setExpanded(True)
            for paper in papers:
                item = QTreeWidgetItem(group)
                item.setData(0, Qt.ItemDataRole.UserRole, paper["title"].casefold())
                check = ResearchCheckBox(paper["title"].replace("&", "&&"))
                check.setToolTip(paper["title"])
                check.toggled.connect(self.update_count)
                self.tree.setItemWidget(item, 0, check)
                self.choices.append((check, paper))
        actions = QHBoxLayout()
        self.count = label("")
        actions.addWidget(self.count, 1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        self.confirm = QPushButton("导入所选")
        self.confirm.setObjectName("Primary")
        self.confirm.clicked.connect(self.accept)
        self.confirm.setDefault(True)
        actions.addWidget(cancel)
        actions.addWidget(self.confirm)
        layout.addLayout(actions)
        self.search.textChanged.connect(self.filter_papers)
        self.search.setVisible(bool(self.choices))
        self.filter_papers()
        self.update_count()

    def update_count(self):
        count = sum(check.isChecked() for check, _ in self.choices)
        self.count.setText(f"已选 {count} 篇")
        self.confirm.setEnabled(bool(count))

    def filter_papers(self):
        words = self.search.text().casefold().split()
        visible = False
        for i in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(i)
            matches = 0
            for j in range(group.childCount()):
                item = group.child(j)
                title = item.data(0, Qt.ItemDataRole.UserRole)
                match = all(word in title for word in words)
                item.setHidden(not match)
                matches += int(match)
            group.setHidden(not matches)
            if words:
                group.setExpanded(True)
            visible |= bool(matches)
        self.tree.setVisible(visible)
        self.empty.setVisible(not visible)
        if self.choices:
            self.empty.setText("没有匹配的论文")


def confirm_removal(parent, topic, title):
    dialog = QDialog(parent)
    dialog.setWindowTitle("从知识库移出")
    dialog.resize(440, 210)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(22, 20, 22, 20)
    layout.setSpacing(12)
    layout.addWidget(label("从知识库移出这份文档？", "KnowledgeTitle"))
    name = label(title, "KnowledgeName")
    name.setWordWrap(True)
    layout.addWidget(name)
    hint = label(f"移出后，「{topic}」的所有会话都将无法检索这份文档。本地原件、论文库副本和历史研究记录都会保留。")
    hint.setWordWrap(True)
    layout.addWidget(hint)
    layout.addStretch()
    actions = QHBoxLayout()
    actions.addStretch()
    cancel = QPushButton("取消")
    cancel.clicked.connect(dialog.reject)
    cancel.setDefault(True)
    confirm = QPushButton("确认移出")
    confirm.setObjectName("KnowledgeConfirm")
    confirm.setIcon(menu_symbol_icon("trash", color="#efb0b3"))
    confirm.clicked.connect(dialog.accept)
    actions.addWidget(cancel)
    actions.addWidget(confirm)
    layout.addLayout(actions)
    accepted = dialog.exec()
    dialog.deleteLater()
    return accepted
