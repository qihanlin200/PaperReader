"""Research space, conversation and on-demand source details."""
from copy import deepcopy
from datetime import datetime
from html import escape
from hashlib import sha256
import json
import re
from pathlib import Path
import shutil
from uuid import uuid4

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QRunnable, QSignalBlocker, QSize, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox, QTabBar,
    QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QTabWidget, QTreeWidget, QTreeWidgetItem, QStyle, QStyleOptionButton, QVBoxLayout, QWidget,
)

from paperreader.services.themes import get_theme
from paperreader.logger import get_logger
from paperreader.services.lazy import fitz, keyring
from paperreader.research_agent.catalog import is_catalog_question
from paperreader.research_agent import capabilities
from paperreader.research_agent.interactions import accept_reply, quick_reply, receive, snapshot_question
from paperreader.research_agent.evidence_context import citations, quality_text
from paperreader.research_agent.execution_path import execution_path, trace_payload
from paperreader.research_agent.outcome import outcome_sections
from paperreader.ui.research_path import ExecutionPathView
from paperreader.research_agent.service import execute_run, prepare_run
from paperreader.research_agent.storage import (ResearchStore, identify_evidence, in_session,
                                                current_session, name_session, retry_index, atomic_write)
from paperreader.research_agent.policy import Allowance, read_policy, resolve, permitted_sources, policy_guard
from paperreader.research_agent import CITATION, RunLimit, expand_mindmap, space_title
from paperreader.services.research_pdf import PDFDownloadBlocked, download_citation_pdf
from paperreader.ui.research_report import ReportPage, ResearchReportBrowser, report_note
from paperreader.ui.dropdown import Dropdown
from paperreader.ui.composer import QuestionEdit
from paperreader.ui.pdf import ContinuousPDF
from paperreader.ui.math_render import markdown_html
from paperreader.research_agent.skills import answer_cards
from paperreader.research_agent.answer_layout import layout_blocks, split_closing_summary, validate_layout
from paperreader.ui.research_cards import card as research_card
from paperreader.ui.research_cards import ResearchCards, ResearchConclusions, conclusion_markdown, draw_mindmap, link, plain, position
from paperreader.ui.research_evidence import EvidenceMatrix
from paperreader.ui.research_overview import ClarificationList, EvidenceOverview, SubtaskOverview, WrappedOverviewLabel
from paperreader.ui.research_history import ResearchHistory
from paperreader.ui.research_mindmap import MindmapCanvas
from paperreader.ui.research_progress import ResearchProgress
from paperreader.ui.research_trace import ResearchTrace
from paperreader.ui.theme import current_theme, theme_color
from paperreader.ui.row_hover import RowHoverDelegate
from paperreader.ui.work_rail import WorkRailButton, menu_symbol_icon


log = get_logger(__name__)


class DiscussionScroll(QScrollArea):
    def __init__(self):
        super().__init__()
        self.anchor = None
        self.reveal = QTimer(self)
        self.reveal.setSingleShot(True)
        self.reveal.timeout.connect(self.reveal_message)
        bar = self.verticalScrollBar()
        bar.rangeChanged.connect(self.schedule_reveal)
        bar.actionTriggered.connect(self.stop_following)
        bar.sliderPressed.connect(self.stop_following)

    def follow_message(self, widget, *, bottom=False):
        self.anchor = (widget, bottom, None)
        self.schedule_reveal()

    def follow_report_section(self):
        # Keep the same place in the visible card as earlier tables reflow.
        self.stop_following()
        offset = self.verticalScrollBar().value()
        if not offset:
            return
        for section in self.widget().findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if section.isVisible() and section.y() <= offset + 24 and section.geometry().bottom() >= offset + 12:
                fraction = max(0, offset + 12 - section.y()) / section.height()
                self.anchor = (section, False, fraction)
                self.schedule_reveal()
                break

    def stop_following(self):
        self.anchor = None
        self.reveal.stop()

    def schedule_reveal(self):
        if self.anchor:
            self.reveal.start(0)

    def reveal_message(self):
        if not self.anchor or not self.isVisible():
            return
        target, bottom, fraction = self.anchor
        top = target.mapTo(self.widget(), target.rect().topLeft()).y()
        # Keep the question and the start of a long reply visible as the layout grows.
        offset = top + target.height() - self.viewport().height() + 16 if bottom else top - 12
        if fraction is not None:
            offset += round(target.height() * fraction)
        self.verticalScrollBar().setValue(max(0, offset))

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Wheel:
            self.wheelEvent(event)
            return event.isAccepted()
        return super().eventFilter(watched, event)

    def wheelEvent(self, event):
        bar = self.verticalScrollBar()
        pixels = event.pixelDelta().y()
        if event.pixelDelta().isNull():
            angle = event.angleDelta().y()
            pixels = round(angle * QApplication.wheelScrollLines() * bar.singleStep() / 120)
        if pixels:
            self.stop_following()
            bar.setValue(bar.value() - pixels)
        # QScrollArea's default wheel handler redispatches to a scrollbar.
        # Handle the event here so propagation cannot re-enter a card's filter.
        event.accept()


class DiscussionQuestion(WrappedOverviewLabel):
    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setWidth(0)
        return hint

    def sizeHint(self):
        hint = super().sizeHint()
        metrics = self.fontMetrics()
        width = max((metrics.horizontalAdvance(line) for line in self.text().splitlines()), default=0)
        margins = self.contentsMargins()
        width += margins.left() + margins.right() + 2 * self.margin() + 2
        width = min(self.maximumWidth(), width)
        hint.setWidth(width)
        hint.setHeight(self.heightForWidth(width))
        return hint


class DiscussionAvatar(QLabel):
    def __init__(self, *, user=False):
        super().__init__()
        self.user = user
        self.setObjectName("ResearchUserAvatar" if user else "ResearchAgentAvatar")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedSize(34, 34)
        if user:
            self.setAccessibleName("我的头像")
        self.refresh_avatar()

    def refresh_avatar(self):
        theme = get_theme(current_theme())
        avatar = theme.user_avatar if self.user else theme.avatar
        size = QSize(30, 30)
        if self.user:
            pixmap = QIcon(str(avatar)).pixmap(size, self.devicePixelRatioF()) if avatar else QPixmap()
            if pixmap.isNull():
                self.setText("我")
                return
            rounded = QPixmap(pixmap.size())
            rounded.setDevicePixelRatio(pixmap.devicePixelRatio())
            rounded.fill(Qt.GlobalColor.transparent)
            painter = QPainter(rounded)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(QPointF(), rounded.deviceIndependentSize()), 8, 8)
            painter.setClipPath(clip)
            painter.drawPixmap(0, 0, pixmap)
            painter.end()
            self.setPixmap(rounded)
        else:
            icon = QIcon(str(avatar)) if avatar else menu_symbol_icon("research", color="#66ddda")
            self.setPixmap(icon.pixmap(size, self.devicePixelRatioF()))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.DevicePixelRatioChange):
            self.refresh_avatar()


class DiscussionMindmap(QWidget):
    def __init__(self):
        super().__init__()
        self.mindmap = None
        self.image = None
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def set_mindmap(self, mindmap):
        if self.mindmap != mindmap:
            self.mindmap = mindmap
            self.refresh_image()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.StyleChange and hasattr(self, "mindmap"):
            self.refresh_image()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.refresh_image()

    def refresh_image(self):
        if self.mindmap is not None and self.width() > 0:
            self.image = draw_mindmap(self.mindmap, min(760, self.width()))
            self.setFixedHeight(self.image.height() // 2)
            self.update()

    def paintEvent(self, event):
        if self.image is None:
            return
        width = self.image.width() / 2
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(QRectF((self.width() - width) / 2, 0, width, self.height()), self.image)
        painter.end()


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


class ResearchEvents(QObject):
    update = Signal(str, object)


class CheckpointJob(QRunnable):
    def __init__(self, write):
        super().__init__()
        self.write = write
        self.events = ResearchEvents()

    def run(self):
        try:
            self.write()
        except OSError:
            self.events.update.emit("error", "研究进度保存失败，请检查存储空间。")


class ResearchJob(QRunnable):
    def __init__(self, args):
        super().__init__()
        self.args = args
        self.events = ResearchEvents()

    def run(self):
        execute_run(*self.args, self.events.update.emit, include_model_details=True)


class SideQuestionJob(QRunnable):
    def __init__(self, run, message, config, key, limit):
        super().__init__()
        self.events = ResearchEvents()
        self.owner = run["id"], message["id"], run["epoch"], len(run["trace"]) - 1
        self.args = snapshot_question(run, message), config, key, limit

    def run(self):
        details = {}
        answer = quick_reply(*self.args, emit=details.__setitem__)
        self.events.update.emit("side_reply", (*self.owner, answer, details))


class MindmapJob(QRunnable):
    def __init__(self, run, config, key, limit):
        super().__init__()
        self.run_record = run
        self.config, self.key, self.limit = config, key, limit
        self.events = ResearchEvents()

    def run(self):
        try:
            result = expand_mindmap(self.run_record["answer"], self.config, self.key, self.limit)
            error = ""
        except Exception:
            log.error("研究脑图生成失败", exc_info=True)
            result = None
            error = "完整脑图生成失败，可重试。"
        self.events.update.emit("mindmap", (self.run_record, result, error))


class ResearchPDFJob(QRunnable):
    def __init__(self, token, source, local, load, *, report_progress=False):
        super().__init__()
        self.token = token
        self.source = source
        self.local = local
        self.load = load
        self.report_progress = report_progress
        self.events = ResearchEvents()

    def run(self):
        try:
            if self.report_progress:
                data = self.load(lambda size, total: self.events.update.emit(
                    "progress", (self.token, size, total)))
            else:
                data = self.load()
        except PDFDownloadBlocked:
            log.warning("研究论文 PDF 下载受限")
            data = "blocked"
        except Exception:
            log.error("研究论文 PDF 下载失败", exc_info=True)
            data = None
        self.events.update.emit("pdf", (self.token, self.source, self.local, data))


def button(label, callback, style="Quiet"):
    widget = QPushButton(label)
    widget.setObjectName(style)
    widget.clicked.connect(callback)
    return widget


def heading(label):
    widget = QLabel(label)
    widget.setObjectName("PanelTitle")
    return widget


class ResearchTopicTree(QTreeWidget):
    """Only top-level rows index the project array, even when a session is selected."""
    def __init__(self):
        super().__init__()
        self.setObjectName("ResearchTopicList")
        self.setAccessibleName("课题与会话")
        self.setHeaderHidden(True)
        self.setColumnCount(2)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.setColumnWidth(1, 32)
        self.setIndentation(18)
        self.setExpandsOnDoubleClick(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def currentRow(self):
        item = self.currentItem()
        return self.indexOfTopLevelItem(item.parent() or item) if item else -1

    def setCurrentRow(self, row):
        self.setCurrentItem(self.topLevelItem(row))


class ResearchWorkspace(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.path = window.library.root / "research-spaces.json"
        self.store = ResearchStore(self.path)
        self.spaces = self.store.load()
        self.active = None
        self.detail_run = None
        self.previewed_source_id = None
        self.expanded_trace = set()
        self.drafts = {}
        self.visible_space = None
        self.visible_session = None
        self.preference_path = self.path.with_name("research-preferences.txt")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 8, 0)
        self.split = QSplitter()
        self.split.setChildrenCollapsible(False)
        layout.addWidget(self.split)
        left, left_layout = self.pane("LibraryPanel")
        left.setMinimumWidth(220)
        left_layout.setContentsMargins(8, 10, 12, 10)
        row = QHBoxLayout()
        row.addWidget(heading("研究空间"), 1)
        self.memory = QPushButton("记忆")
        self.memory.setObjectName("Quiet")
        menu = QMenu(self.memory)
        for scope in ("会话记忆", "课题记忆", "个人偏好"):
            menu.addAction(scope, lambda checked=False, name=scope: self.edit_memory(name))
        self.memory.setMenu(menu)
        row.addWidget(self.memory)
        add = button("＋", self.create_space)
        add.setAccessibleName("新建课题")
        add.setToolTip("新建课题")
        row.addWidget(add)
        left_layout.addLayout(row)
        self.topic_search = QLineEdit()
        self.topic_search.setPlaceholderText("搜索课题…")
        left_layout.addWidget(self.topic_search)
        self.space_list = ResearchTopicTree()
        self.space_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.space_list.customContextMenuRequested.connect(self.topic_menu)
        self.space_list.itemDoubleClicked.connect(self.rename_session)
        self.topic_search.textChanged.connect(self.filter_spaces)
        left_layout.addWidget(self.space_list, 1)
        for space in self.spaces:
            self.add_space_item(space["name"])

        self.knowledge = QWidget()
        knowledge = QVBoxLayout(self.knowledge)
        knowledge.setContentsMargins(0, 8, 0, 0)
        row = QHBoxLayout()
        row.addWidget(heading("知识库"), 1)
        import_button = QPushButton("＋")
        import_button.setObjectName("Quiet")
        import_button.setAccessibleName("导入知识库资料")
        import_menu = QMenu(import_button)
        import_menu.addAction(menu_symbol_icon("library"), "从论文库导入", self.import_papers)
        import_menu.addAction(menu_symbol_icon("document"), "从本地导入", self.import_local)
        import_button.setMenu(import_menu)
        row.addWidget(import_button)
        knowledge.addLayout(row)
        self.sources = QListWidget()
        self.sources.setObjectName("ResearchSourceList")
        self.sources.setItemDelegate(RowHoverDelegate(self.sources))
        self.sources.itemDoubleClicked.connect(self.preview_source)
        self.sources.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.sources.customContextMenuRequested.connect(self.source_menu)
        knowledge.addWidget(self.sources, 1)
        left_layout.addWidget(self.knowledge, 2)
        left_layout.addStretch()

        center, work = self.pane("ResearchWorkbench")
        center.setMinimumWidth(320)
        work.setSpacing(8)
        self.work_tabs = QTabBar()
        self.work_tabs.setObjectName("ResearchTabs")
        self.work_tabs.setExpanding(False)
        self.work_tabs.setUsesScrollButtons(True)
        for symbol, label in (("discussion", "研究讨论"), ("matrix", "引用矩阵"),
                              ("flow", "思维脑图"), ("document", "研究报告"), ("trace", "执行记录")):
            self.work_tabs.addTab(menu_symbol_icon(symbol), label)
        tab_row = QHBoxLayout()
        tab_row.addWidget(self.work_tabs, 1)
        self.sidebar_toggle = WorkRailButton("sidebar-hide", "收起右侧栏")
        self.sidebar_toggle.setFixedSize(36, 36)
        self.sidebar_toggle.setCheckable(True)
        self.sidebar_toggle.toggled.connect(self.set_sidebar_collapsed)
        tab_row.addWidget(self.sidebar_toggle)
        work.addLayout(tab_row)
        self.discussion_space = DiscussionScroll()
        self.discussion_space.setObjectName("ResearchDiscussionScroll")
        self.discussion_space.setWidgetResizable(True)
        self.discussion_space.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        conversation = QWidget()
        self.turn_layout = QVBoxLayout(conversation)
        self.turn_layout.setContentsMargins(18, 20, 18, 16)
        self.turn_layout.setSpacing(24)
        self.turn_layout.addStretch()
        self.turn_rows = {}
        self.discussion_limit = 2
        self.path_scroll = QTimer(self)
        self.path_scroll.setSingleShot(True)
        self.path_scroll.timeout.connect(self.reveal_task)
        self.discussion_loader = QTimer(self)
        self.discussion_loader.setSingleShot(True)
        self.discussion_loader.setInterval(16)
        self.discussion_loader.timeout.connect(self.load_next_discussion_turn)
        self.expanded_turn = None
        self.open_paths = set()
        self.open_claims = set()
        self.map_turn = None
        self.report_turn = None
        self.discussion_space.setWidget(conversation)
        discussion_panel = self.turn_details = QWidget()
        discussion_panel.setParent(conversation)
        discussion_panel.hide()
        discussion_panel.setObjectName("ResearchDiscussionPanel")
        discussion = QGridLayout(discussion_panel)
        discussion.setContentsMargins(0, 0, 0, 0)
        discussion.setSpacing(8)
        discussion.setColumnStretch(0, 1)
        discussion.setColumnStretch(1, 1)
        discussion.setRowStretch(4, 1)
        work.addWidget(self.discussion_space, 1)
        self.task_header = QWidget()
        self.task_header.setObjectName("ResearchOverview")
        task_layout = QVBoxLayout(self.task_header)
        task_layout.setContentsMargins(14, 10, 14, 8)
        task_row = QHBoxLayout()
        task_row.setSpacing(10)
        self.task_trace = QLabel()
        self.task_trace.setTextFormat(Qt.TextFormat.RichText)
        self.task_trace.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.task_trace.linkActivated.connect(lambda target: self.open_detail(QUrl(target)))
        target = QLabel()
        target.setPixmap(menu_symbol_icon("target").pixmap(20, 20))
        task_row.addWidget(target)
        task_row.addWidget(heading("研究任务"), 1)
        task_row.addWidget(self.task_trace, 0, Qt.AlignmentFlag.AlignVCenter)
        self.status = QLabel()
        self.status.setObjectName("ResearchStatus")
        task_row.addWidget(self.status)
        self.task_percentage = QLabel()
        self.task_percentage.setObjectName("ResearchPercentage")
        task_row.addWidget(self.task_percentage)
        task_layout.addLayout(task_row)
        self.task_title = heading("")
        self.task_title.setObjectName("ResearchTaskTitle")
        self.task_title.setTextFormat(Qt.TextFormat.PlainText)
        self.task_title.setWordWrap(True)
        self.task_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                                Qt.TextInteractionFlag.TextSelectableByKeyboard)
        task_layout.addWidget(self.task_title)
        self.task_subtitle = QLabel()
        self.task_subtitle.setObjectName("ResearchTaskSubtitle")
        self.task_subtitle.setTextFormat(Qt.TextFormat.PlainText)
        self.task_subtitle.setWordWrap(True)
        self.task_subtitle.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                                   Qt.TextInteractionFlag.TextSelectableByKeyboard)
        task_layout.addWidget(self.task_subtitle)
        self.review_info = WrappedOverviewLabel()
        self.review_info.setWordWrap(True)
        self.review_info.setTextFormat(Qt.TextFormat.RichText)
        self.review_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction |
                                                 Qt.TextInteractionFlag.TextSelectableByMouse)
        self.review_info.linkActivated.connect(lambda target: self.open_detail(QUrl(target)))
        self.review_info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        task_layout.addWidget(self.review_info)
        self.task_steps = ResearchProgress()
        task_layout.addWidget(self.task_steps)
        self.path_view = ExecutionPathView()
        self.path_view.vertical_wheel.connect(self.discussion_space.wheelEvent)
        self.graph = self.path_view.graph
        self.graph.selected.connect(self.select_graph_node)
        task_layout.addWidget(self.path_view)
        self.path_detail = WrappedOverviewLabel()
        self.path_detail.setObjectName("ResearchTaskSubtitle")
        self.path_detail.setTextFormat(Qt.TextFormat.PlainText)
        self.path_detail.setWordWrap(True)
        self.path_detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        task_layout.addWidget(self.path_detail)
        self.task_actions = QLabel()
        self.task_actions.setTextFormat(Qt.TextFormat.RichText)
        self.task_actions.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.task_actions.linkActivated.connect(lambda target: self.open_detail(QUrl(target)))
        task_layout.addWidget(self.task_actions)
        discussion.addWidget(self.task_header, 0, 0, 1, 2)
        self.subtask_overview = SubtaskOverview(self.discussion_space, self.open_detail)
        self.evidence_overview = EvidenceOverview(self.discussion_space, self.open_detail,
                                                  lambda: self.work_tabs.setCurrentIndex(1))
        discussion.addWidget(self.subtask_overview, 1, 0)
        discussion.addWidget(self.evidence_overview, 1, 1)
        self.discussion_mindmap = DiscussionMindmap()
        self.discussion_mindmap_card = self.discussion_card("flow", "思维脑图", self.discussion_mindmap)
        self.full_map_button = button("打开完整脑图 ↗", self.open_full_mindmap)
        self.discussion_mindmap_card.layout().itemAt(0).layout().addWidget(self.full_map_button)
        discussion.addWidget(self.discussion_mindmap_card, 2, 0, 1, 2)
        self.discussion_summary = QLabel()
        self.discussion_summary.setWordWrap(True)
        self.discussion_summary.setTextFormat(Qt.TextFormat.RichText)
        self.discussion_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.discussion_summary.linkActivated.connect(lambda url: self.open_detail(QUrl(url)))
        self.discussion_summary_card = self.discussion_card("target", "任务总结", self.discussion_summary)
        discussion.addWidget(self.discussion_summary_card, 3, 0, 1, 2)
        for child in discussion_panel.findChildren(QWidget):
            if child is not self.path_view and not self.path_view.isAncestorOf(child):
                child.installEventFilter(self.discussion_space)
        self.chat = ResearchHistory()
        self.chat.anchorClicked.connect(self.open_detail)
        self.work_tabs.currentChanged.connect(lambda _: self.render_chat())
        self.work_tabs.tabBarClicked.connect(self.reset_turn_tab)
        work.addWidget(self.chat, 1)
        self.evidence_matrix = EvidenceMatrix()
        self.evidence_matrix.anchorClicked.connect(self.open_detail)
        work.addWidget(self.evidence_matrix, 1)
        self.report_panel = QWidget()
        report_layout = QVBoxLayout(self.report_panel)
        report_layout.setContentsMargins(0, 0, 0, 0)
        toolbar = QHBoxLayout()
        toolbar.addWidget(button("‹ 返回", lambda: self.reset_turn_tab(3)))
        toolbar.addStretch()
        toolbar.addWidget(button("查看 Trace", lambda: self.report_action("research-trace")))
        toolbar.addWidget(button("导出报告", lambda: self.report_action("research-export")))
        report_layout.addLayout(toolbar)
        self.report_scroll = DiscussionScroll()
        self.report_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.report_scroll.setWidgetResizable(True)
        report_layout.addWidget(self.report_scroll, 1)
        self.report_snapshot = None
        work.addWidget(self.report_panel, 1)
        self.map_history = ResearchHistory("查看脑图 ›", "research-map", "暂无思维脑图。")
        self.report_history = ResearchHistory("查看报告 ›", "research-report", "暂无研究报告。")
        for history in (self.map_history, self.report_history):
            history.anchorClicked.connect(self.open_detail)
            work.addWidget(history, 1)
        self.full_map_run = None
        self.full_map_pending = {}
        self.full_map_error = {}
        self.full_map_panel = QWidget()
        map_layout = QVBoxLayout(self.full_map_panel)
        map_layout.setContentsMargins(0, 0, 0, 0)
        map_header = QHBoxLayout()
        map_header.addWidget(button("‹ 返回", lambda: self.reset_turn_tab(2)))
        self.full_map_status = QLabel()
        self.full_map_status.setWordWrap(True)
        map_header.addWidget(self.full_map_status, 1)
        self.full_map_retry = button("重试生成", self.open_full_mindmap)
        map_header.addWidget(self.full_map_retry)
        map_layout.addLayout(map_header)
        self.full_map_canvas = MindmapCanvas()
        for label, callback in (("−", lambda: self.full_map_canvas.zoom(1 / 1.2)),
                                ("＋", lambda: self.full_map_canvas.zoom(1.2)),
                                ("居中", self.full_map_canvas.reset_view)):
            map_header.addWidget(button(label, callback))
        map_layout.addWidget(self.full_map_canvas, 1)
        work.addWidget(self.full_map_panel, 1)
        self.composer = QuestionEdit(footer_height=32)
        self.composer.footer_layout.setContentsMargins(4, 2, 4, 2)
        self.composer.setObjectName("ResearchComposer")
        self.composer.setPlaceholderText("向研究 Agent 提问，或让它继续研究…")
        self.composer.setMaximumHeight(150)
        self.composer.submitRequested.connect(self.start)
        self.send = button("发送 ↑", self.send_or_stop, "Primary")
        self.models = Dropdown()
        self.models.setObjectName("ResearchModelPicker")
        self.models.setAccessibleName("研究使用的模型")
        self.models.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.models.setMinimumContentsLength(8)
        self.models.setMaximumWidth(220)
        self.refresh_models()
        self.composer.footer_layout.addWidget(self.models)
        self.deep_search = QPushButton("深度搜索")
        self.deep_search.setToolTip("允许按需检索论文和网页，仍遵守课题权限和本轮资料范围")
        self.research_mode = QPushButton("研究模式")
        self.research_mode.toggled.connect(self.update_composer_hint)
        self.research_mode.setToolTip("直接启动研究工作流。关闭深度搜索时只使用本地资料")
        for toggle in (self.deep_search, self.research_mode):
            toggle.setObjectName("ResearchSearchToggle")
            toggle.setCheckable(True)
            self.composer.footer_layout.addWidget(toggle)
        self.composer.footer_layout.addStretch()
        for control in (self.models, self.deep_search, self.research_mode, self.send):
            control.setFixedHeight(28)
        self.composer.footer_layout.addWidget(self.send)
        work.addWidget(self.composer)

        self.detail_slot = QStackedWidget()
        self.detail_slot.setMinimumWidth(265)
        self.split.addWidget(self.detail_slot)
        self.detail = QWidget()
        self.detail.setObjectName("ChatPanel")
        self.detail_slot.addWidget(self.detail)
        details = QVBoxLayout(self.detail)
        details.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.tabBar().setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabs.tabBar().customContextMenuRequested.connect(self.detail_tab_menu)
        self.content = ResearchConclusions()
        self.subtask_timer = QTimer(self)
        self.subtask_timer.setSingleShot(True)
        self.subtask_timer.setInterval(16)
        self.subtask_timer.timeout.connect(self.render_subtask)
        self.subtask_cache = None
        self.content.anchorClicked.connect(self.open_pdf)
        self.trace = ResearchTrace()
        self.trace_refresh = QTimer(self)
        self.progress_refresh = QTimer(self)
        self.progress_refresh.setSingleShot(True)
        self.progress_refresh.timeout.connect(self.refresh_progress)
        self.trace_refresh.setSingleShot(True)
        self.trace_refresh.setInterval(16)
        self.trace_refresh.timeout.connect(self.refresh_pending_trace)
        self.trace_save = QTimer(self)
        self.trace_save.setSingleShot(True)
        self.trace_save.setInterval(400)
        self.trace_save.timeout.connect(self.save_checkpoint)
        self.trace.pulse.connect(self.graph.animate)
        self.trace.node_requested.connect(self.select_trace_node)
        self.trace.mode_changed.connect(self.switch_trace_mode)
        self.trace.toggle_requested.connect(self.toggle_trace)
        self.trace.model_requested.connect(self.open_model_call)
        self.trace.export_requested.connect(self.export_trace)
        self.tabs.addTab(self.trace, menu_symbol_icon("pulse"), "执行追踪")
        self.tabs.addTab(self.content, menu_symbol_icon("document"), "引用")
        self.pdf_panel = QWidget()
        pdf_layout = QVBoxLayout(self.pdf_panel)
        pdf_layout.setContentsMargins(2, 4, 2, 2)
        self.pdf_status = QLabel()
        self.pdf_status.setTextFormat(Qt.TextFormat.PlainText)
        self.pdf_status.setWordWrap(True)
        pdf_layout.addWidget(self.pdf_status)
        self.pdf_view = ContinuousPDF()
        pdf_layout.addWidget(self.pdf_view, 1)
        self.pdf_document = None
        self.pdf_request = None
        self.pdf_downloader = None
        self.pdf_source = None
        self.pdf_download_only = False
        self.pdf_view.hide()
        details.addWidget(self.tabs)
        self.download_status = QLabel()
        self.download_status.setTextFormat(Qt.TextFormat.PlainText)
        self.download_status.setWordWrap(True)
        self.download_status.setContentsMargins(8, 4, 8, 5)
        self.download_status.hide()
        details.addWidget(self.download_status)
        self.tabs.currentChanged.connect(self.refresh_detail_tab)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([260, 680, 340])
        self.close_detail()
        self.space_list.currentItemChanged.connect(self.select_topic_item)
        if self.space_list.topLevelItemCount():
            self.space_list.setCurrentRow(0)
        else:
            self.switch_space()

    def refresh_models(self):
        selected = self.models.currentData()
        self.models.clear()
        for profile in self.window.profile_config["profiles"]:
            if profile["model"].strip():
                self.models.addItem(profile["model"], profile["id"])
                self.models.setItemData(self.models.count() - 1, profile["name"], Qt.ItemDataRole.ToolTipRole)
        index = self.models.findData(selected)
        self.models.setCurrentIndex(max(0, index))
        self.models.setPlaceholderText("请配置模型")

    def detail_tab_menu(self, point):
        bar = self.tabs.tabBar()
        index = bar.tabAt(point)
        if index < 0:
            return
        menu = QMenu(bar)
        menu.addAction("关闭页签", lambda: self.close_detail_tab(index))
        menu.exec(bar.mapToGlobal(point))

    def close_detail_tab(self, index):
        pane = self.tabs.widget(index)
        if pane is self.pdf_panel:
            self.clear_pdf()
        elif pane is not None and pane.property("traceModel"):
            self.tabs.removeTab(index)
            pane.deleteLater()
        elif pane is not None:
            self.tabs.setTabVisible(index, False)
        if not any(self.tabs.isTabVisible(i) for i in range(self.tabs.count())):
            self.close_detail()

    def set_sidebar_collapsed(self, collapsed):
        if self.report_scroll.isVisible() and self.report_scroll.widget():
            self.report_scroll.follow_report_section()
        self.detail_slot.setVisible(not collapsed)
        label = "展开右侧栏" if collapsed else "收起右侧栏"
        self.sidebar_toggle.setAccessibleName(label)
        self.sidebar_toggle.setToolTip(label)
        self.sidebar_toggle.symbol = "sidebar-show" if collapsed else "sidebar-hide"
        self.sidebar_toggle.update()

    def select_detail_tab(self, pane):
        index = self.tabs.indexOf(pane)
        if index >= 0:
            self.tabs.setTabVisible(index, True)
            self.tabs.setCurrentWidget(pane)

    def close_detail(self):
        self.previewed_source_id = None
        for index in reversed(range(self.tabs.count())):
            pane = self.tabs.widget(index)
            if pane.property("traceModel"):
                self.tabs.removeTab(index)
                pane.deleteLater()
        self.clear_pdf()
        self.download_status.hide()
        self.detail_slot.setCurrentWidget(self.detail)
        self.trace.show_events("", "", [])
        self.content.show_cards([], "请选择证据。")

    def clear_pdf(self):
        self.pdf_request = None
        if self.pdf_downloader is not None:
            self.pdf_downloader.cancel()
            self.pdf_downloader.hide()
        if self.pdf_document is not None:
            self.pdf_view.clear_document()
            self.pdf_document.close()
            self.pdf_document = None
        index = self.tabs.indexOf(self.pdf_panel)
        if index >= 0:
            self.tabs.removeTab(index)

    def pane(self, style):
        panel = QWidget()
        panel.setObjectName(style)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 10, 12, 10)
        self.split.addWidget(panel)
        return panel, layout

    def add_space_item(self, name):
        tree = self.space_list
        space = self.spaces[tree.topLevelItemCount()]
        current_session(space)
        topic = QTreeWidgetItem(tree, [name])
        topic.setIcon(0, menu_symbol_icon("research-topic"))
        topic.setToolTip(0, name)
        add = button("＋", lambda: self.create_session(space), "ResearchAddSession")
        add.setAccessibleName("新建会话")
        add.setToolTip(f"在「{name}」下新建会话")
        tree.setItemWidget(topic, 1, add)
        for session in space["sessions"]:
            self.add_session_item(topic, session)
        topic.setExpanded(False)

    def add_session_item(self, topic, session):
        child = QTreeWidgetItem(topic, [session["name"]])
        child.setFirstColumnSpanned(True)
        child.setIcon(0, menu_symbol_icon("discussion"))
        child.setToolTip(0, session["name"] + " · 双击重命名")

    def refresh_space_icons(self):
        icon = menu_symbol_icon("research-topic")
        discussion = menu_symbol_icon("discussion")
        for row in range(self.space_list.topLevelItemCount()):
            item = self.space_list.topLevelItem(row)
            item.setIcon(0, icon)
            for index in range(item.childCount()):
                item.child(index).setIcon(0, discussion)

    def filter_spaces(self, text):
        words = text.casefold().split()
        for row in range(self.space_list.topLevelItemCount()):
            item = self.space_list.topLevelItem(row)
            item.setHidden(not all(word in item.text(0).casefold() for word in words))

    def save_checkpoint(self):
        if not self.active:
            return
        write = self.store.checkpoint(self.active[1])
        if write is None:
            self.save()
            return
        job = CheckpointJob(write)
        job.events.update.connect(self.checkpoint_error, Qt.ConnectionType.QueuedConnection)
        self.window.pool.start(job)

    @Slot(str, object)
    def checkpoint_error(self, kind, message):
        self.window.statusBar().showMessage(message)

    def save(self):
        if hasattr(self, "trace_save"):
            self.trace_save.stop()
        try:
            self.store.save(self.spaces)
        except OSError:
            self.window.statusBar().showMessage("研究数据保存失败，请检查存储空间。")
            return False
        return True

    def selected(self):
        row = self.space_list.currentRow()
        return self.spaces[row] if row >= 0 else None

    def ask_topic_name(self, title, initial=""):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.setMinimumWidth(380)
        dialog.resize(440, dialog.sizeHint().height())
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("会话名称" if "会话" in title else "课题名称"))
        name = QLineEdit(initial)
        name.setPlaceholderText("例如：比较论文中的研究方法")
        layout.addWidget(name)
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        actions.accepted.connect(dialog.accept)
        actions.rejected.connect(dialog.reject)
        confirm = actions.button(QDialogButtonBox.StandardButton.Ok)
        confirm.setText("保存" if initial else "创建")
        confirm.setEnabled(bool(initial.strip()))
        name.textChanged.connect(lambda text: confirm.setEnabled(bool(text.strip())))
        layout.addWidget(actions)
        return name.text().strip() if dialog.exec() else ""

    def create_space(self):
        title = self.ask_topic_name("新建课题")
        if title:
            self.spaces.append(dict(id=uuid4().hex, name=title, sources=[], runs=[]))
            if not self.save():
                self.spaces.pop()
                return
            self.topic_search.clear()
            self.add_space_item(title)
            self.space_list.setCurrentRow(len(self.spaces) - 1)

    def topic_menu(self, point):
        item = self.space_list.itemAt(point)
        if item is None:
            return
        menu = QMenu(self.space_list)
        if item.parent():
            menu.addAction(menu_symbol_icon("edit"), "修改会话名称", lambda: self.rename_session(item))
            menu.exec(self.space_list.viewport().mapToGlobal(point))
            return
        space = self.spaces[self.space_list.indexOfTopLevelItem(item)]
        menu.addAction("新建会话", lambda: self.create_session(space))
        menu.addAction(menu_symbol_icon("edit"), "修改课题名称", lambda: self.rename_space(item, space))
        clear = menu.addAction(menu_symbol_icon("eraser"), "清空分析内容", lambda: self.clear_analysis(space))
        clear.setEnabled(bool(space["runs"]) and (not self.active or self.active[0] is not space))
        remove = menu.addAction(menu_symbol_icon("trash"), "删除课题", lambda: self.delete_space(space))
        remove.setEnabled(not self.active or self.active[0] is not space)
        menu.exec(self.space_list.viewport().mapToGlobal(point))

    def rename_space(self, item, space):
        previous = space["name"]
        title = self.ask_topic_name("修改课题名称", previous)
        if title and title != previous:
            space["name"] = title
            if not self.save():
                space["name"] = previous
                return
            item.setText(0, title)
            item.setToolTip(0, title)
            self.space_list.itemWidget(item, 1).setToolTip(f"在「{title}」下新建会话")
            self.filter_spaces(self.topic_search.text())

    def clear_analysis(self, space):
        if not space["runs"] or (self.active and self.active[0] is space):
            return
        dialog = QMessageBox(self)
        dialog.setWindowTitle("清空分析内容")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(f"清空「{space['name']}」的研究记录和已下载的论文缓存？课题、知识库和阅读列表中的论文将保留。")
        dialog.setIconPixmap(menu_symbol_icon("eraser", color="#66ddda", size=44).pixmap(44, 44))
        confirm = dialog.addButton("清空", QMessageBox.ButtonRole.DestructiveRole)
        cancel = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.exec()
        if dialog.clickedButton() is not confirm:
            return
        runs = space["runs"]
        space["runs"] = []
        sessions = space["sessions"]
        space["sessions"] = deepcopy(sessions)
        for session in space["sessions"]:
            if session.get("title_source") == "question":
                session.pop("title_source")
                session["name"] = "新会话"
        if not self.save():
            space["runs"] = runs
            space["sessions"] = sessions
            return
        self.refresh_sessions()
        if self.visible_space is space:
            self.composer.clear()
            self.evidence_matrix.set_groups([])
            self.full_map_canvas.set_mindmap(None)
            self.switch_space()
        self.drafts = {k: v for k, v in self.drafts.items() if k[0] != space["id"]}
        ids = {run["id"] for run in runs}
        for identifier in ids:
            limit = self.full_map_pending.get(identifier)
            if limit:
                limit.stop.set()
            self.full_map_error.pop(identifier, None)
        self.remove_download_cache(dict(space, runs=runs))
        self.window.statusBar().showMessage("已清空分析内容，知识库已保留。", 4000)

    def delete_space(self, space=None):
        space = self.selected() if space is None else space
        if space is None or (self.active and self.active[0] is space):
            return
        dialog = QMessageBox(self)
        dialog.setWindowTitle("删除课题")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(f"删除「{space['name']}」及其研究记录和已下载的论文缓存？阅读列表中的论文将保留。")
        dialog.setIconPixmap(menu_symbol_icon("question", color="#66ddda", size=44).pixmap(44, 44))
        dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        dialog.setDefaultButton(QMessageBox.StandardButton.No)
        if dialog.exec() != QMessageBox.StandardButton.Yes:
            return
        row = self.spaces.index(space)
        self.spaces.pop(row)
        if not self.save():
            self.spaces.insert(row, space)
            return
        if self.visible_space is space:
            self.close_detail()
        for run in space["runs"]:
            limit = self.full_map_pending.get(run["id"])
            if limit:
                limit.stop.set()
        self.remove_download_cache(space)
        with QSignalBlocker(self.space_list):
            self.space_list.takeTopLevelItem(row)
            if self.visible_space is space and self.spaces:
                self.space_list.setCurrentRow(min(row, len(self.spaces)-1))
        self.drafts = {k: v for k, v in self.drafts.items() if k[0] != space["id"]}
        self.switch_space()

    def download_directory(self, space):
        return self.window.library.root / "research-downloads" / sha256(space["id"].encode()).hexdigest()

    def download_path(self, source, *, existing=False):
        filename = sha256(source["id"].encode()).hexdigest() + ".pdf"
        path = self.download_directory(self.selected()) / filename
        if existing and not path.is_file():
            return path.parent.parent / filename
        return path

    def remove_download_cache(self, space):
        def academic_ids(topic):
            return {item["id"] for run in topic["runs"] for item in run["evidence"]
                    if item["kind"] == "academic"}

        directory = self.download_directory(space)
        try:
            if directory.exists():
                shutil.rmtree(directory)
            remaining = set().union(*(academic_ids(topic) for topic in self.spaces))
            for identifier in academic_ids(space) - remaining:
                filename = sha256(identifier.encode()).hexdigest() + ".pdf"
                (directory.parent / filename).unlink(missing_ok=True)
        except OSError:
            self.window.statusBar().showMessage("部分论文缓存未能删除。")

    def edit_memory(self, scope):
        space = self.selected()
        if not space:
            return
        personal = scope == "个人偏好"
        owner = current_session(space) if scope == "会话记忆" else space
        try:
            previous = self.preferences() if personal else owner.get("memory", "")
        except (OSError, UnicodeError):
            self.window.error("无法读取个人偏好。")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(scope)
        dialog.resize(420, 230)
        layout = QVBoxLayout(dialog)
        help_text = {"会话记忆": "只用于当前会话", "课题记忆": "同一课题的会话共享",
                     "个人偏好": "跨课题使用，仅影响讲解方式"}[scope]
        limit = 600 if personal else 1200
        note = QLabel(f"{help_text}。保存后从下一轮起随提问发送给模型，请勿填写密钥。清空并保存可移除。最多 {limit} 字。")
        note.setWordWrap(True)
        layout.addWidget(note)
        editor = QPlainTextEdit()
        editor.setPlainText(previous)
        layout.addWidget(editor)
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        actions.accepted.connect(dialog.accept)
        actions.rejected.connect(dialog.reject)
        editor.textChanged.connect(lambda: actions.button(QDialogButtonBox.StandardButton.Save).setEnabled(
            len(editor.toPlainText()) <= limit))
        layout.addWidget(actions)
        if dialog.exec():
            value = editor.toPlainText().strip()
            if personal:
                try:
                    atomic_write(self.preference_path, value)
                except OSError:
                    self.window.error("个人偏好保存失败。")
            else:
                owner["memory"] = value
                if not self.save():
                    owner["memory"] = previous

    def preferences(self):
        return self.preference_path.read_text(encoding="utf-8")[:600] if self.preference_path.exists() else ""

    def create_session(self, space):
        previous = space["session_id"]
        session = dict(id=uuid4().hex, name="新会话")
        space["session_id"] = session["id"]
        space["sessions"].append(session)
        if not self.save():
            space["sessions"].pop()
            space["session_id"] = previous
            return
        topic = self.space_list.topLevelItem(self.spaces.index(space))
        self.add_session_item(topic, session)
        with QSignalBlocker(self.space_list):
            self.space_list.setCurrentItem(topic.child(topic.childCount()-1))
        self.switch_space()
        self.work_tabs.setCurrentIndex(0)
        self.composer.setFocus()

    def rename_session(self, item):
        topic = item.parent()
        if topic is None:
            return
        space = self.spaces[self.space_list.indexOfTopLevelItem(topic)]
        session = space["sessions"][topic.indexOfChild(item)]
        previous = dict(session)
        title = self.ask_topic_name("修改会话名称", session["name"])
        if title:
            session.update(name=title, title_source="manual")
            if not self.save():
                session.clear()
                session.update(previous)
            self.refresh_sessions()

    def select_topic_item(self, item):
        if item is None:
            return
        space = self.selected()
        if item.parent():
            session = space["sessions"][item.parent().indexOfChild(item)]
            previous = space["session_id"]
            if previous != session["id"]:
                space["session_id"] = session["id"]
                if not self.save():
                    space["session_id"] = previous
                    with QSignalBlocker(self.space_list):
                        self.space_list.setCurrentRow(self.spaces.index(self.visible_space))
                    self.refresh_sessions(reveal=True)
                    return
        self.switch_space()

    def refresh_sessions(self, *, reveal=False):
        tree = self.space_list
        self.memory.setEnabled(tree.currentRow() >= 0)
        with QSignalBlocker(tree):
            for row, space in enumerate(self.spaces):
                topic = tree.topLevelItem(row)
                for index, session in enumerate(space["sessions"]):
                    child = topic.child(index)
                    running = self.active and self.active[0] is space and self.active[1].get("session_id") == session["id"]
                    child.setText(0, ("◉ " if running else "") + session["name"])
                    child.setToolTip(0, session["name"] + " · 双击重命名")
                    if reveal and row == tree.currentRow() and session["id"] == space["session_id"]:
                        topic.setExpanded(True)
                        tree.setCurrentItem(child)
                        tree.scrollToItem(child)

    def switch_space(self):
        self.discussion_space.stop_following()
        self.path_scroll.stop()
        self.discussion_loader.stop()
        self.discussion_limit = 2
        self.expanded_turn = self.map_turn = self.report_turn = None
        self.report_snapshot = None
        self.full_map_run = None
        self.subtask_timer.stop()
        self.subtask_cache = None
        if self.visible_space and self.visible_space in self.spaces:
            self.drafts[(self.visible_space["id"], self.visible_session)] = (
                self.composer.toPlainText(), self.deep_search.isChecked(), self.research_mode.isChecked())
            for identifier, (*_, card) in self.turn_rows.items():
                choices = card.clarification
                if choices:
                    self.drafts[(self.visible_space["id"], self.visible_session, identifier)] = (
                        choices.selected, choices.entry.text())
        self.visible_space = self.selected()
        self.refresh_sessions(reveal=True)
        self.visible_session = self.visible_space["session_id"] if self.visible_space else None
        key = (self.visible_space["id"], self.visible_session) if self.visible_space else None
        text, deep, research = self.drafts.get(key, ("", False, False))
        self.composer.setPlainText(text)
        self.deep_search.setChecked(deep)
        self.research_mode.setChecked(research)
        self.detail_run = None
        self.discussion_space.verticalScrollBar().setValue(0)
        self.close_detail()
        self.refresh_sources()
        self.render()
        if self.visible_space:
            latest = next((run for run in reversed(self.visible_space["runs"])
                           if in_session(self.visible_space, run)), None)
            if latest:
                self.show_detail((latest, None, None), self.trace, reveal=False)

    def refresh_sources(self):
        space = self.selected()
        self.knowledge.setVisible(space is not None)
        self.sources.clear()
        if space:
            for source in space["sources"]:
                if current_theme() == "naruto":
                    icon = "paper"
                else:
                    icon = "document" if source["kind"] == "paper" else "text"
                item = QListWidgetItem(menu_symbol_icon(icon), source["title"], self.sources)
                item.setToolTip(source["title"])

    def source_menu(self, point):
        item = self.sources.itemAt(point)
        if item is None or self.selected() is None:
            return
        self.sources.setCurrentItem(item)
        menu = self.build_source_menu(item)
        menu.exec(self.sources.viewport().mapToGlobal(point))
        menu.deleteLater()

    def build_source_menu(self, item):
        index = self.sources.row(item)
        menu = QMenu(self.sources)
        remove = menu.addAction("从知识库移出", lambda: self.remove_source(index))
        remove.setToolTip("只移出当前课题的知识库；本地文件、论文库和历史记录保留")
        remove.setEnabled(not self.active or self.active[0] is not self.selected())
        return menu

    def remove_source(self, index):
        space = self.selected()
        if space is None or (self.active and self.active[0] is space):
            return False
        if not 0 <= index < len(space["sources"]):
            return False
        source = space["sources"].pop(index)
        if not self.save():
            space["sources"].insert(index, source)
            return False
        if self.previewed_source_id == source["id"]:
            self.close_detail()
        self.refresh_sources()
        self.render()
        self.window.statusBar().showMessage(f"已将「{source['title']}」从当前课题知识库移出；本地文件保留。", 5000)
        return True

    def import_papers(self):
        space = self.selected()
        if not space:
            return
        linked = {source["id"] for source in space["sources"]}
        dialog = QDialog(self)
        dialog.setWindowTitle("从论文库导入")
        dialog.resize(520, 380)
        layout = QVBoxLayout(dialog)
        choices = QTreeWidget()
        choices.setHeaderHidden(True)
        layout.addWidget(choices)
        groups = self.window.library.list_groups()
        by_group = {group["id"]: [] for group in groups}
        ungrouped = []
        for paper in self.window.library.list_metadata():
            if paper["id"] not in linked:
                by_group.get(paper["group_id"], ungrouped).append(paper)
        sections = [(group["name"], by_group[group["id"]]) for group in groups]
        sections.append(("未分组" if groups else "", ungrouped))
        checkboxes = []
        for title, papers in sections:
            parent = choices.invisibleRootItem()
            if title:
                parent = QTreeWidgetItem(choices, [f"{title}（{len(papers)}）"])
                parent.setIcon(0, menu_symbol_icon("folder"))
                parent.setExpanded(True)
            for paper in papers:
                item = QTreeWidgetItem(parent)
                check = ResearchCheckBox(paper["title"])
                check.setToolTip(paper["title"])
                choices.setItemWidget(item, 0, check)
                checkboxes.append((check, paper))
        if not checkboxes:
            layout.addWidget(QLabel("没有可添加的论文。"))
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        actions.accepted.connect(dialog.accept)
        actions.rejected.connect(dialog.reject)
        layout.addWidget(actions)
        if dialog.exec():
            previous = len(space["sources"])
            space["sources"].extend(dict(kind="paper", id=paper["id"], title=paper["title"])
                                    for check, paper in checkboxes if check.isChecked())
            if len(space["sources"]) != previous and not self.save():
                del space["sources"][previous:]
            self.refresh_sources()
            self.render()

    def import_local(self):
        from paperreader.services.research_import import read_knowledge_file

        space = self.selected()
        if not space:
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self, "从本地导入", "",
            "知识库文件 (*.docx *.xlsx *.xls *.txt *.pdf *.md *.markdown *.json *.rst *.csv *.tsv *.log *.html *.htm *.bib *.mmd *.mermaid)")
        failures = []
        sources = list(space["sources"])
        for name in paths:
            path = Path(name)
            try:
                data = read_knowledge_file(path)
                if isinstance(data, bytes):
                    paper = self.window.library.import_pdf(data, path.stem)
                    source = dict(kind="paper", id=paper["id"], title=paper["title"])
                    if any(entry["id"] == source["id"] for entry in sources):
                        continue
                    self.window.reload(self.window.paper["id"] if self.window.paper else None, reopen=False)
                else:
                    if any(entry.get("text") == data and entry["title"] == path.name for entry in sources):
                        continue
                    source = dict(kind="text", id=uuid4().hex, title=path.name, text=data)
                sources.append(source)
            except Exception as exc:
                failures.append(f"{path.name}：{exc}")
        if sources != space["sources"]:
            previous = space["sources"]
            space["sources"] = sources
            if not self.save():
                space["sources"] = previous
            self.refresh_sources()
            self.render()
        if failures:
            self.window.error("\n".join(failures))

    def preview_source(self, item):
        self.subtask_cache = None
        source = self.selected()["sources"][self.sources.row(item)]
        self.detail_run = None
        if source["kind"] == "paper":
            self.previewed_source_id = None
            self.window.open_research_paper(source["id"])
        else:
            self.previewed_source_id = source["id"]
            self.sidebar_toggle.setChecked(False)
            self.trace.show_events("", "", [])
            self.content.show_text(source["title"], source["text"], "文本")
            self.select_detail_tab(self.content)
            self.detail_slot.setCurrentWidget(self.detail)

    def intervene(self):
        space, run, limit = self.active
        text = self.composer.toPlainText().strip()
        if (not text or self.selected() is not space or not self.is_research(run)
                or space.get("session_id", "default") != run.get("session_id", "default")
                or limit.stop.is_set()):
            return
        message = receive(run, text, limit)
        self.composer.clear()
        self.append_trace(run, "研究中消息 · " + message.get("reply", "已接收追问"),
                          run["workflow"].get("path_step"))
        if "reply" not in message:
            job = SideQuestionJob(run, message, *self._active_model, limit)
            job.events.update.connect(self.on_event, Qt.ConnectionType.QueuedConnection)
            self.window.pool.start(job)
        self.save()
        self.show_sent_message(run, side=True)

    def show_sent_message(self, run, *, side=False):
        self.path_scroll.stop()
        self.work_tabs.setCurrentIndex(0)
        self.render()
        row, reply, *_ = self.turn_rows[run["id"]]
        self.discussion_space.follow_message(reply if side else row, bottom=side)

    def submit_clarification(self, identifier, text):
        space = self.selected()
        if self.active or not space or not text.strip():
            return
        latest = next((r for r in reversed(space["runs"]) if in_session(space, r)), None)
        if latest and latest["id"] == identifier and latest["status"] == "等待补充":
            self.start(clarification=text)

    def start(self, *, resume=None, clarification=None):
        space = self.selected()
        if self.active and resume is None:
            if not self.active_here():
                self.window.statusBar().showMessage("其他会话正在研究，当前草稿已保留。", 4000)
                return
            self.intervene()
            return
        if self.active or (resume is not None and not space):
            return
        typed_retry = (resume is None and clarification is None
                       and self.composer.toPlainText().strip() in ("重试", "重新尝试"))
        if typed_retry or (resume is not None and space["runs"][resume]["question"] in ("重试", "重新尝试")):
            resume = retry_index(space, resume) if space else None
            if resume is None:
                self.window.statusBar().showMessage("本会话没有可重试的上一轮任务。", 4000)
                return
        old = space["runs"][resume] if resume is not None else None
        if old and old["status"] in ("已完成", "运行中", "等待补充"):
            return
        question = old["question"] if old else clarification or self.composer.toPlainText().strip()
        if not question:
            return
        profile_id = self.models.currentData()
        profile = next((item for item in self.window.profile_config["profiles"] if item["id"] == profile_id),
                       self.window.config)
        config = dict(profile)
        force_research = old.get("force_research", False) if old else self.research_mode.isChecked()
        catalog = not force_research and is_catalog_question(question)
        if not catalog and not config.get("model", "").strip():
            self.window.error("请在系统设置中配置研究使用的模型。")
            return
        paper_search = (old.get("paper_search", old.get("academic", False))
                        if old else self.deep_search.isChecked())
        web_search = old.get("web_search", False) if old else self.deep_search.isChecked()
        try:
            key = "" if catalog else keyring.get_password("PaperReader", config.get("key_account", "api")) or ""
        except Exception:
            self.window.error("无法读取模型密钥。")
            return
        if space is None and self.spaces:
            self.topic_search.clear()
            self.space_list.setCurrentRow(len(self.spaces) - 1)
            space = self.selected()
        if space is None:
            space = dict(id=uuid4().hex, name=space_title(question), sources=[], runs=[])
            self.spaces.append(space)
            self.add_space_item(space["name"])
            self.space_list.setCurrentRow(len(self.spaces) - 1)
            self.deep_search.setChecked(web_search or paper_search)
            self.research_mode.setChecked(force_research)
            self.composer.setPlainText(question)
        try:
            policy = resolve(read_policy(self.window.library.root, space["id"]),
                             space.get("research_policy", {}), old.get("policy", {}) if old else {})
            target = (space["id"], space.get("session_id", "default"))
            pending = getattr(getattr(self.window, "skill_library", None), "turns", {})
            turn = deepcopy(pending.get(target, {}))
            settings = capabilities.runtime_settings(
                capabilities.load_profiles(self.window.library.root), space["id"], turn)

            def confirm(item):
                return QMessageBox.question(
                    self, "本轮工具授权", f"允许本轮研究使用「{item.name}」？\n{item.description}\n"
                    "拒绝后本轮将跳过此工具。",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

            policy = capabilities.authorize_run(settings, policy, permitted_sources(space["sources"], policy),
                                                paper_search, web_search, confirm, catalog=catalog)
            permitted = permitted_sources(space["sources"], policy)
            if catalog:
                sources = [dict(id=item["id"], title=item["title"]) for item in permitted]
            else:
                sources = deepcopy(permitted)
                for source in sources:
                    if source["kind"] == "paper":
                        source["path"] = str(self.window.library.pdf_path(source))
            run = prepare_run(
                space, sources, question, config, old=old, policy=policy, defer_versions=True,
                capability_version=capabilities.version(settings),
                preferences="" if catalog else self.preferences(),
                paper_search=paper_search, web_search=web_search, force_research=force_research,
                engine=old.get("search_engine", "bing") if old else
                self.window.profile_config.get("brightdata_engine", "bing"))
        except (OSError, ValueError) as exc:
            self.window.error(f"无法启动研究。{exc}")
            return
        self.append_trace(run, "开始处理提问", "plan")
        session = current_session(space)
        previous_title = dict(session)
        name_session(session, run["question"])
        space["runs"].append(run)
        if not self.save():
            space["runs"].pop()
            session.clear()
            session.update(previous_title)
            return
        self.expanded_turn = run["id"] if self.is_research(run) else None
        self.discussion_limit = max(self.discussion_limit, len(space["runs"]))
        limit = RunLimit()
        pending.pop(target, None)
        limit.capabilities = settings
        limit.authorized = capabilities.live_guard(
            self.window.library.root, space["id"], turn, settings,
            policy_guard(self.window.library.root, space["id"], run["policy"]))
        self.active = (space, run, limit)
        self._active_model = config, key
        self.refresh_sessions()
        job = ResearchJob((deepcopy(run), sources, config, key, self.window.profile_config["theme"], limit))
        job.events.update.connect(self.on_event, Qt.ConnectionType.QueuedConnection)
        if clarification is None and (resume is None or typed_retry):
            self.composer.clear()
        self.detail_run = (run, None, None)
        self.select_detail_tab(self.trace)
        self.detail_slot.setCurrentWidget(self.detail)
        self.show_sent_message(run)
        self.window.pool.start(job)

    @staticmethod
    def append_trace(run, message, node_id=None):
        if node_id:
            run.setdefault("trace_nodes", {})[str(len(run["trace"]))] = node_id
        run["trace"].append([datetime.now().isoformat(timespec="seconds"), message])

    def active_here(self):
        return bool(self.active and self.selected() is self.active[0] and in_session(*self.active[:2]))

    def send_or_stop(self):
        if self.active_here():
            self.stop_run()
        else:
            self.start()

    def stop_run(self):
        if self.active:
            self.active[2].stop.set()
            self.render()

    @Slot(str, object)
    def on_event(self, kind, value):
        if self.active is None:
            return
        space, run, limit = self.active
        node_id = anchor = None
        if kind == "run_event":
            node_id = value.get("node_id")
            anchor = value.get("trace_sequence")
            if (value["project_id"] != space["id"] or value["run_id"] != run["id"]
                    or any(value.get(k, run.get(k)) != run.get(k) for k in ("session_id", "task_id", "epoch"))
                    or value["sequence"] <= run.get("event_sequence", 0)):
                return
            run["event_sequence"] = value["sequence"]
            kind, value = value["kind"], value["value"]
        if limit and limit.stop.is_set() and kind != "done":
            return
        if kind == "side_reply":
            owner, message, epoch, index, answer, details = value
            if owner == run["id"] and accept_reply(run, message, epoch, answer):
                for key, field in (("trace_model", "trace_models"), ("trace_usage", "trace_usage")):
                    if key in details:
                        run.setdefault(field, {})[str(index)] = details[key]
                self.save()
                self.render()
            return
        if kind == "chunk":
            run["stream_answer"] = run.get("stream_answer", "") + value
            run["stream_dirty"] = True
            if not self.trace_refresh.isActive():
                self.trace_refresh.start()
            if not self.trace_save.isActive():
                self.trace_save.start()
            return
        if kind == "source_versions":
            run["scope"] = value
            return
        if kind == "workflow":
            was_research = self.is_research(run)
            old_goal = (run.get("workflow") or {}).get("goal")
            run["workflow"], run["evidence"] = value
            if (not was_research and self.is_research(run) and self.active_here()
                    and self.expanded_turn is None):
                self.expanded_turn = run["id"]
        elif kind == "checkpoint":
            run["evidence"] = value
            run["scanned"] += 1
        elif kind == "academic":
            run["evidence"] = value
            run["academic_done"] = True
        elif kind == "trace":
            if anchor is not None:
                run.setdefault("trace_anchors", {})[str(anchor)] = len(run["trace"])
            self.append_trace(run, value, node_id)
        elif kind in ("trace_model", "trace_usage"):
            index = run.get("trace_anchors", {}).get(str(anchor))
            if anchor is None:
                owner = run.get("trace_nodes", {})
                index = next((i for i in reversed(range(len(run["trace"])))
                              if not node_id or owner.get(str(i)) == node_id), None)
            if index is not None:
                field = "trace_models" if kind == "trace_model" else "trace_usage"
                run.setdefault(field, {})[str(index)] = value
        elif kind == "answer_layout":
            run["answer_layout"] = value
        elif kind == "answer_cards":
            run["answer_cards"] = value
        elif kind == "full_mindmap":
            run["full_mindmap"] = value
        elif kind == "done":
            self.progress_refresh.stop()
            status, answer = value
            if limit.stop.is_set():
                status, answer = "已停止", ""
                if limit.revoked:
                    self.append_trace(run, "研究权限已收窄或设置不可读 · 已停止后续调用", node_id)
                for field in ("answer_layout", "answer_cards", "full_mindmap", "stream_answer"):
                    run.pop(field, None)
                state = run.get("workflow") or {}
                for field in ("approval", "publication", "mindmap"):
                    state.pop(field, None)
                state["phase"] = status
            if hasattr(limit, "allowance"):
                run.setdefault("workflow", {})["usage"] = limit.allowance.snapshot()
            run["status"] = status
            run.pop("trace_anchors", None)
            if status in ("已停止", "失败", "达到时间上限") and run.get("workflow"):
                for task in run["workflow"]["tasks"]:
                    if task["status"] == "执行中":
                        task["status"] = status
            run["answer"] = answer or run["answer"] or run.get("stream_answer", "")
            run.pop("stream_answer", None)
            run.pop("stream_dirty", None)
            self.append_trace(run, status, node_id)
            for message in run.get("interactions", []):
                message.setdefault("reply", "本轮研究已结束，追问未完成。")
            self._active_model = None
            self.active = None
            self.refresh_sessions()
        if kind in ("workflow", "checkpoint", "academic"):
            identify_evidence(run)
            # Batch intermediate snapshots with the trace. End-of-run and user
            # actions still flush immediately through save().
            if not self.trace_save.isActive():
                self.trace_save.start()
            if self.active_here():
                # Keep the graph synchronous with the agent. File checkpoints
                # arrive in bursts; defer the neighbouring panels to one frame.
                if (kind == "workflow" and was_research and self.is_research(run)
                        and self.work_tabs.currentIndex() == 0 and self.expanded_turn == run["id"]
                        and self.path_view.run_id == run["id"] and old_goal == run["workflow"].get("goal")
                        and run["workflow"].get("path_step")):
                    self.update_graph(run, execution_path(run))
                    if not self.progress_refresh.isActive():
                        self.progress_refresh.start(0)
                    if not self.trace_refresh.isActive():
                        self.trace_refresh.start()
                else:
                    self.render()
            return
        if kind in ("trace", "trace_usage", "trace_model"):
            if not self.trace_save.isActive():
                self.trace_save.start()
            if not self.trace_refresh.isActive():
                self.trace_refresh.start()
        else:
            self.save()
            if self.active_here() or kind == "done":
                self.render()

    def refresh_progress(self):
        if not self.active_here():
            return
        space, run, _ = self.active
        if self.expanded_turn == run["id"] and self.work_tabs.currentIndex() == 0:
            index = space["runs"].index(run)
            self.update_task_header(run, index, graph_current=True)
            self.render_turn_details(run, index)
        if (self.detail_run and self.detail_run[0] is run
                and self.detail_slot.currentWidget() is self.detail and self.tabs.currentWidget() is not self.trace):
            self.render_detail()

    def refresh_pending_trace(self):
        if self.active:
            space, run, _ = self.active
            if run.pop("stream_dirty", False) and self.active_here():
                self.render()
                return
            if (not self.progress_refresh.isActive() and self.expanded_turn == run["id"]
                    and self.active_here() and self.work_tabs.currentIndex() == 0):
                self.update_subtasks(run, space["runs"].index(run))
        if (self.detail_run and self.detail_slot.currentWidget() is self.detail
                and self.tabs.currentWidget() is self.trace):
            self.render_trace(self.detail_run[0])

    def reset_turn_tab(self, index):
        if index == 2:
            self.map_turn = None
        elif index == 3:
            self.report_turn = self.report_snapshot = None
        else:
            return
        if self.work_tabs.currentIndex() == index:
            self.render_chat()

    def update_composer_hint(self):
        if self.active_here() and self.is_research(self.active[1]):
            hint = "回车追问，或输入「查看进度」「暂停研究」「继续研究」「结束并总结」"
        elif self.research_mode.isChecked():
            hint = "输入研究问题，发送后直接开始研究…"
        else:
            hint = "向研究 Agent 提问，或让它继续研究…"
        self.composer.setPlaceholderText(hint)

    def render(self):
        here = self.active_here()
        busy = self.active and not here
        stopping = here and self.active[2].stop.is_set()
        self.send.setText("正在停止…" if stopping else "停止 ■" if here else "发送 ↑")
        self.send.setEnabled(not stopping and not busy)
        self.deep_search.setEnabled(not here)
        self.research_mode.setEnabled(not here)
        self.update_composer_hint()
        self.send.setToolTip("其他会话正在研究，完成后可发送。" if busy else
                             f"停止运行 {self.active[1]['id'][:8]}" if here else "")
        self.render_chat()
        if self.detail_run and self.detail_slot.currentWidget() is self.detail:
            self.render_detail()

    def compact_path(self, run):
        return (run["status"] in ("已完成", "部分完成") and run["id"] not in self.open_paths
                and bool((run.get("workflow") or {}).get("path_step")))

    def review_markup(self, run, index):
        state = run["workflow"]
        quality = quality_text(state)
        if not quality:
            return ""
        claims = state.get("claims", [])
        lines = [f"<b>{escape(quality)}</b>　·　{len(run['evidence'])} 段证据"]
        goals = state.get("requirements", [])
        if claims or goals:
            opened = run["id"] in self.open_claims
            lines[0] += "　" + link("收起核验 ▴" if opened else "逐项核验 ▾", f"research-claims:{index}")
            if opened:
                for goal in goals:
                    links = " ".join(self.citation_html(index, n, f"【E{n}】") for n in goal["refs"])
                    lines.append(f"<b>目标 {goal['id']} · {escape(goal['status'])}</b>　"
                                 f"{escape(goal['text'])} {links}")
                for claim in claims:
                    if claim.get("resolved_conflict") and state.get("publication"):
                        continue
                    refs = " ".join(self.citation_html(index, n, f"【E{n}】") for n in claim["refs"])
                    lines.append(f"<b>{chr(64+claim['task'])} · {claim['support']}</b>　"
                                 f"{escape(claim['claim'])} {refs}")
        if state.get("gap"):
            lines.append("待核验　" + escape(state["gap"]))
        return "<br>".join(lines)

    def update_graph(self, run, layers):
        focus = self.trace.path_focus if self.trace.path_run == run["id"] else None
        limit = self.active[2] if self.active and self.active[1] is run else None
        suspended = bool(limit and (limit.paused.is_set() or limit.stop.is_set()))
        self.path_view.set_path(run["id"], layers, focus, suspended=suspended)

    def update_task_header(self, run, index, *, graph_current=False):
        state = run.get("workflow") if run else None
        discussion = self.work_tabs.currentIndex() == 0
        show_task = run is not None
        self.task_header.setVisible(discussion and show_task)
        compact = bool(run and self.compact_path(run))
        self.subtask_overview.setVisible(bool(discussion and not compact and state and state.get("tasks")))
        self.evidence_overview.setVisible(bool(discussion and not compact and run and (run["evidence"] or (state and state.get("tasks")))))
        if not show_task:
            return
        state = state or {}
        phase = state.get("phase", "")
        tasks = state.get("tasks", [])
        finished = sum(task["status"] == "已完成" for task in tasks)
        if phase == "执行":
            stage = 2 if run["evidence"] or finished else 1
            progress = 20 + int(50 * finished / max(1, len(tasks)))
        else:
            stage, progress = {"规划": (0, 0), "总结": (3, 78), "制图": (4, 90),
                               "完成": (5, 100)}.get(phase, (-1, 0))
        goal = state.get("goal") or run["question"]
        mindmap = self.mindmap_for(run)
        title = mindmap["title"] if mindmap else (goal if len(goal) < 60 else space_title(goal))
        self.task_title.setText(title)
        subtitle = goal if goal != title else ""
        self.task_subtitle.setText(subtitle[:160] + ("…" if len(subtitle) > 160 else ""))
        self.task_subtitle.setToolTip(escape(goal))
        self.task_subtitle.setVisible(bool(subtitle))
        layers = execution_path(run)
        self.task_steps.setVisible(not layers)
        markup = self.review_markup(run, index) if layers else ""
        self.review_info.setText(markup)
        self.review_info.setVisible(bool(markup))
        self.path_view.setVisible(bool(layers) and not compact)
        self.path_detail.setVisible(bool(layers) and not compact)
        focus = self.trace.path_focus if self.trace.path_run == run["id"] else None
        node = next((n for layer in layers for n in layer if n["id"] == focus), None)
        if layers:
            if not graph_current:
                self.update_graph(run, layers)
            active = [n["label"] for layer in layers for n in layer if n["status"] == "执行中"]
            if node:
                info = " · ".join((node["agent"], node["title"], node["status"]))
                if node.get("detail"):
                    info += " · " + node["detail"]
                if node.get("reused_from"):
                    info += " · 来自 " + node["reused_from"][:8]
            elif active:
                info = "、".join(active) + " 执行中"
                outstanding = {n["id"] for layer in layers for n in layer
                               if "task" in n and n["status"] in ("待执行", "执行中")}
                blocked = [n["label"] for layer in layers for n in layer
                           if "task" in n and n["status"] == "待执行"
                           and outstanding.intersection(n["depends_on"])]
                if blocked:
                    info += "　·　" + "、".join(blocked) + " 等待上游发现"
            else:
                info = f"本次运行 · {run['status']}"
            self.path_detail.setText(info)
        self.task_steps.set_step(stage)
        self.task_percentage.setText(f"{progress}%" if stage >= 0 else "")
        self.status.setText(run["status"])
        if run["status"] == "运行中":
            self.status.setText("进行中 · " + (ResearchProgress.STAGES[stage] if 0 <= stage < 5 else phase))
        if layers:
            self.task_percentage.setText(f"{finished}/{len(tasks)} 项" if tasks else "")
            if self.active and self.active[1] is run and self.active[2].paused.is_set():
                self.status.setText("已暂停")
            else:
                self.status.setText(run["status"])
        self.task_trace.setText(link("查看 Trace", f"research-trace:{index}"))
        actions = []
        if layers:
            if run["status"] in ("已完成", "部分完成"):
                actions.append(link("展开执行路径 ▾" if compact else "收起执行路径 ▴", f"research-fold:{index}"))
            actions.append(f"Run {escape(run['id'][:8])}")
            if focus and not compact:
                actions.append(link("查看全部", f"research-path:{index}"))
        for i, other in enumerate(self.selected()["runs"] if self.selected() else []):
            if not in_session(self.selected(), other):
                continue
            if run.get("parent") == other["id"]:
                actions.append(link("回看原运行 " + other["id"][:8], f"research-trace:{i}"))
            elif other["status"] == "运行中" and other is not run:
                actions.append(link("回到正在执行", f"research-trace:{i}"))
        if not self.active and run["status"] not in ("已完成", "运行中", "等待补充"):
            actions.append(link("续跑", f"research-resume:{index}"))
        if run["answer"]:
            if not tasks:
                actions.append(link("查看回答", f"research-answer:{index}"))

        self.task_actions.setWordWrap(True)
        self.task_actions.setText(" &nbsp; ".join(actions))
        self.task_actions.setVisible(bool(actions))
        if discussion:
            self.update_subtasks(run, index)
            awaiting_evidence = run["status"] == "运行中" and phase in ("规划", "执行")
            task = node.get("task") if node else None
            refs = node.get("refs") if node else None
            if refs is None and task is not None:
                refs = tasks[task].get("refs", [])
            self.evidence_overview.set_evidence(index, run["evidence"], awaiting_evidence=awaiting_evidence,
                                                refs=refs, branch=node["label"] if refs is not None else "")

    def update_subtasks(self, run, index):
        tasks = run.get("workflow", {}).get("tasks", [])
        latest = run["trace"][-1][1].partition(" · ")[0] if run["trace"] else ""
        activity = latest if latest and latest not in ("任务规划", "执行子任务") else "正在执行子任务"
        if not any(task["status"] == "执行中" for task in tasks):
            activity = ""
        if run.get("workflow", {}).get("path_step"):
            activity = {key: message.partition(" · ")[0]
                        for i, (_, message) in enumerate(run["trace"])
                        if (key := run.get("trace_nodes", {}).get(str(i)))}
        self.subtask_overview.set_tasks(index, tasks, activity)

    @staticmethod
    def mindmap_for(run):
        state = run.get("workflow", {})
        if state.get("requirements") and not state.get("publication"):
            return None
        if state.get("mindmap"):
            return state["mindmap"]
        if state.get("diagram"):
            labels = [task["title"] for task in state.get("tasks", [])] or state["diagram"]
            return dict(title=space_title(state.get("goal") or run["question"])[:18],
                        branches=[dict(label=label[:20], points=[]) for label in labels[:4]])
        return None

    @staticmethod
    def mindmap_card(mindmap):
        return ("研究思维脑图", mindmap, False, f"{len(mindmap['branches'])} 个分支", "", False)

    @staticmethod
    def discussion_card(symbol, title, content):
        panel = QWidget()
        panel.setObjectName("ResearchOverview")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 8, 12, 10)
        row = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(menu_symbol_icon(symbol).pixmap(18, 18))
        row.addWidget(icon)
        row.addWidget(heading(title), 1)
        layout.addLayout(row)
        layout.addWidget(content)
        return panel

    def open_full_mindmap(self):
        if self.work_tabs.currentIndex() == 0:
            self.map_turn = self.expanded_turn
        self.work_tabs.setCurrentIndex(2)
        self.render_chat(retry_map=True)

    def ensure_full_mindmap(self, run, *, retry=False):
        identifier = run["id"]
        if (not self.has_result(run) or run.get("full_mindmap") or identifier in self.full_map_pending
                or (identifier in self.full_map_error and not retry)):
            self.render_full_mindmap()
            return
        config = next((profile for profile in self.window.profile_config["profiles"]
                       if profile["id"] == self.models.currentData()), self.window.config)
        try:
            if not config.get("model", "").strip():
                raise ValueError("请先配置模型。")
            key = keyring.get_password("PaperReader", config.get("key_account", "api")) or ""
        except Exception:
            self.full_map_error[identifier] = "请检查模型配置和 API 密钥后重试。"
            self.render_full_mindmap()
            return
        self.full_map_error.pop(identifier, None)
        limit = RunLimit()
        if run.get("policy"):
            limit.authorized = policy_guard(self.window.library.root, run["project_id"], run["policy"])
            budget = Allowance(run["policy"], run["workflow"].get("usage", {}))
            if not limit.authorized() or budget.snapshot()["model_calls"] >= run["policy"]["max_model_calls"]:
                self.full_map_error[identifier] = "权限已变化或调用额度已用完，无法追加脑图。"
                self.render_full_mindmap()
                return
            limit.allowance = budget
            limit.reserve_review = False
        self.full_map_pending[identifier] = limit
        job = MindmapJob(run, dict(config), key, limit)
        job.events.update.connect(self.finish_full_mindmap, Qt.ConnectionType.QueuedConnection)
        self.window.pool.start(job)
        self.render_full_mindmap()

    @Slot(str, object)
    def finish_full_mindmap(self, _kind, value):
        run, result, error = value
        identifier = run["id"]
        limit = self.full_map_pending.pop(identifier, None)
        if not any(run is item for space in self.spaces for item in space["runs"]):
            return
        if hasattr(limit, "allowance"):
            run["workflow"]["usage"] = limit.allowance.snapshot()
            if not limit.authorized():
                result, error = None, "研究权限已变化，已取消追加脑图。"
            if not result:
                self.save()
        if result:
            run["full_mindmap"] = result
            if not self.save():
                self.full_map_error[identifier] = "脑图已生成，本地保存失败。"
        elif error:
            self.full_map_error[identifier] = error
        if self.full_map_run is run:
            self.render_full_mindmap()

    def render_full_mindmap(self):
        run = self.full_map_run
        if run is None:
            return
        identifier = run["id"]
        pending = identifier in self.full_map_pending
        root = run.get("full_mindmap")
        error = self.full_map_error.get(identifier, "")
        self.full_map_status.setText("正在根据最终结论生成多级脑图…" if pending else error or "完整思维脑图")
        self.full_map_retry.setVisible(bool(error and not root and not pending))
        self.full_map_canvas.set_mindmap(root)

    @staticmethod
    def is_research(run):
        state = run.get("workflow") or {}
        if run.get("force_research") and run.get("status") in ("失败", "已停止", "已中断", "达到时间上限", "达到调用上限"):
            return True
        if "presentation_skill" in state:
            return state["presentation_skill"] == "research_card"
        return state.get("mode") == "research" or bool(state.get("tasks"))

    @staticmethod
    def has_report(run):
        return ResearchWorkspace.is_research(run) and run["status"] not in ("运行中", "等待补充")

    @staticmethod
    def has_result(run):
        state = run.get("workflow") or {}
        return not state.get("requirements") or (
            bool(state.get("publication")) and run["status"] in ("已完成", "部分完成"))

    @staticmethod
    def evidence_groups(space):
        """Show newest runs first, with their saved workflow subtasks beneath them."""
        groups = []
        runs = space.get("runs", []) if space else []

        def run_order(item):
            index, run = item
            trace = run.get("trace") or []
            started = trace[0][0] if trace and isinstance(trace[0], (list, tuple)) and trace[0] else ""
            try:
                return (1, datetime.fromisoformat(started).timestamp(), index)
            except (TypeError, ValueError, OverflowError):
                return (0, index, index)

        for run_index, run in sorted(enumerate(runs), key=run_order, reverse=True):
            if not in_session(space, run):
                continue
            evidence = run.get("evidence") or []
            tasks = (run.get("workflow") or {}).get("tasks") or []
            claimed = set()
            cited = {n for n in citations(run.get("answer", "")) if n <= len(evidence)}
            question = " ".join(run.get("question", "").split())
            trace = run.get("trace") or []
            started = trace[0][0] if trace and isinstance(trace[0], (list, tuple)) and trace[0] else ""
            timestamp = started.replace("T", " ")[:16] if isinstance(started, str) else ""

            def entry(number):
                source = evidence[number - 1]
                kind = source.get("kind", "text")
                label = "已引用 · " if number in cited else ""
                title = f"E{number} · {label}{source.get('title') or '未命名来源'}"
                return (title, source.get("text", "")[:180], position(source),
                        f"research-content:{run_index}-{number}", kind)

            subtasks = []
            for task_index in range(len(tasks) - 1, -1, -1):
                task = tasks[task_index]
                refs = []
                for value in task.get("refs") or []:
                    number = int(value) if isinstance(value, str) and value.isdecimal() else value
                    if type(number) is int and 1 <= number <= len(evidence) and number not in refs:
                        refs.append(number)
                        claimed.add(number)
                entries = [entry(number) for number in sorted(refs, reverse=True)]
                title = task.get("title") or task.get("question") or "未命名任务"
                subtasks.append({"key": (run_index, task_index),
                                 "title": f"子任务 {task_index + 1} · {title}",
                                 "status": task.get("status", ""),
                                 "subtask_number": task_index + 1,
                                 "entries": entries})

            remaining = [number for number in range(len(evidence), 0, -1) if number not in claimed]
            if remaining:
                label = "未归入任务" if tasks else "直接回答"
                subtasks.append({"key": (run_index, "unassigned"), "title": label,
                                 "status": "", "subtask_number": None,
                                 "entries": [entry(number) for number in remaining]})
            groups.append({"key": run.get("id") or ("run", run_index),
                           "run_index": run_index,
                           "title": f"任务 {run_index + 1} · {question[:72] or '未命名任务'}",
                           "subtitle": " · ".join(part for part in
                                                  (timestamp, f"{len(tasks)} 个子任务",
                                                   f"{len(evidence)} 段证据", f"回答引用 {len(cited)} 段") if part),
                           "status": run.get("status", ""),
                           "task_number": run_index + 1,
                           "subtasks": subtasks})
        return groups

    def toggle_turn(self, identifier):
        self.expanded_turn = None if self.expanded_turn == identifier else identifier
        if self.expanded_turn:
            run = next(r for r in self.selected()["runs"] if r["id"] == identifier)
            self.show_detail((run, None, None), self.trace, reveal=False)
        self.render_discussion(self.selected())
        if self.expanded_turn:
            self.path_scroll.start(0)

    def reveal_task(self):
        self.discussion_space.stop_following()
        if self.task_header.isVisible():
            self.discussion_space.ensureWidgetVisible(self.task_header, 0, 12)

    def load_next_discussion_turn(self):
        if self.work_tabs.currentIndex() == 0:
            self.discussion_limit += 1
            self.render_discussion(self.selected())

    def render_discussion(self, space):
        scroll = self.discussion_space.verticalScrollBar()
        position_before_render = scroll.value()
        runs = space["runs"] if space else []
        expanded_row = None
        visible = [(i, run) for i, run in enumerate(runs) if in_session(space, run)]
        identifiers = {run["id"] for _, run in visible}
        for identifier in self.turn_rows.keys() - identifiers:
            self.discussion_space.stop_following()
            row, *_ = self.turn_rows.pop(identifier)
            if self.turn_details.parent() is row:
                row.layout().removeWidget(self.turn_details)
                self.turn_details.setParent(self.discussion_space.widget())
            self.turn_layout.removeWidget(row)
            row.hide()
            row.deleteLater()
        if len(visible) > self.discussion_limit and not self.discussion_loader.isActive():
            self.discussion_loader.start()
        for order, (index, run) in enumerate(visible[:self.discussion_limit]):
            identifier = run["id"]
            if identifier not in self.turn_rows:
                row = QWidget()
                layout = QVBoxLayout(row)
                layout.setContentsMargins(0, 4, 0, 4)
                question = DiscussionQuestion(run["question"])
                question.setObjectName("ResearchQuestionBubble")
                question.setMaximumWidth(720)
                question.setTextFormat(Qt.TextFormat.PlainText)
                question.setWordWrap(True)
                question.setIndent(0)
                question.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                                 Qt.TextInteractionFlag.TextSelectableByKeyboard)
                question_line = QHBoxLayout()
                question_line.setSpacing(12)
                question_line.addStretch()
                question_line.addWidget(question)
                user_avatar = DiscussionAvatar(user=True)
                question_line.addWidget(user_avatar, 0, Qt.AlignmentFlag.AlignTop)
                layout.addLayout(question_line)
                agent = QHBoxLayout()
                agent.setSpacing(12)
                avatar = DiscussionAvatar()
                agent.addWidget(avatar, 0, Qt.AlignmentFlag.AlignTop)
                card = QFrame()
                content = QVBoxLayout(card)
                content.setContentsMargins(12, 10, 12, 10)
                agent.addWidget(card, 1)
                layout.addLayout(agent)
                reply = WrappedOverviewLabel()
                reply.setTextFormat(Qt.TextFormat.RichText)
                reply.setWordWrap(True)
                reply.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
                reply.linkActivated.connect(lambda target: self.open_detail(QUrl(target)))
                content.addWidget(reply)
                card.clarification = None
                card.semantic_layout = QVBoxLayout()
                content.addLayout(card.semantic_layout)
                card.figure_layout = QVBoxLayout()
                content.addLayout(card.figure_layout)
                full_answer = button("查看完整回答", lambda checked=False, i=index:
                                     self.open_detail(QUrl(f"research-answer:{i}")))
                content.addWidget(full_answer, 0, Qt.AlignmentFlag.AlignLeft)
                card.full_answer = full_answer
                toggle = button("", lambda checked=False, ident=identifier: self.toggle_turn(ident))
                trace = button("查看 Trace", lambda checked=False, i=index:
                               self.open_detail(QUrl(f"research-trace:{i}")))
                actions = QHBoxLayout()
                actions.addWidget(toggle)
                actions.addWidget(trace)
                actions.addStretch()
                content.addLayout(actions)
                self.turn_layout.insertWidget(order, row)
                for widget in (row, question, reply, toggle, trace, card, avatar, user_avatar):
                    widget.installEventFilter(self.discussion_space)
                self.turn_rows[identifier] = row, reply, toggle, trace, card
            row, reply, toggle, trace, card = self.turn_rows[identifier]
            research = self.is_research(run)
            expanded = research and identifier == self.expanded_turn
            style = "ResearchResultCard" if research else "ResearchPlainReply"
            if card.objectName() != style:
                card.setObjectName(style)
                card.style().unpolish(card)
                card.style().polish(card)
            toggle.setVisible(research)
            trace.setVisible(research)
            reply.show()
            card.full_answer.hide()
            ask = (run.get("workflow") or {}).get("ask_user")
            pending = ask and not research and run["status"] == "等待补充" and index == visible[-1][0]
            if card.clarification and not pending:
                card.clarification.hide()
                card.clarification.deleteLater()
                card.clarification = None
            if research:
                reply.answer_snapshot = None
                toggle.setText("收起研究卡片 ▴" if expanded else "展开研究卡片 ▾")
                state = run.get("workflow") or {}
                title = state.get("goal") or run["question"]
                mindmap = self.mindmap_for(run) or {}
                topics = [branch["label"] for branch in mindmap.get("branches", [])]
                if not topics:
                    topics = [task["title"] for task in state.get("tasks", [])]
                summary = "、".join(topic[:18] for topic in topics[:3])
                preview = f"研究要点：{plain(summary)}。 " if summary else ""
                status = run["status"]
                if status in ("失败", "未发布", "达到调用上限") and run.get("answer"):
                    preview = plain(run["answer"][:240]) + " "
                status_suffix = f" · {escape(status)}" if status != "已完成" else ""
                if not expanded and state.get("quality"):
                    status_suffix += " · " + escape(quality_text(state))
                streamed = run.get("stream_answer", "")
                side = "".join(
                    f"<p><b>{plain(m['question'])}</b>　·　计划 v{m['version']} "
                    + ("· 临时答复" if m["action"] == "question" else "")
                    + f"<br>{plain(m.get('reply', '已收到，正在核对…'))}</p>"
                    for m in run.get("interactions", []))
                report = link("查看研究报告 ›", f"research-report:{index}") if self.has_report(run) else ""
                reply.setText(f"<b>{plain(title)}</b>{status_suffix}" + ("　" + report if report else "")
                              + (f"<p>{preview}展开卡片查看详细内容。</p>" if not expanded else "")
                              + (markdown_html(streamed, {}, {}, renderer=None) if streamed else "") + side)
            elif run["status"] == "失败":
                connection = any("ConnectError" in event for _, event in run.get("trace", []))
                reason = run.get("answer") or ("连接模型服务失败，请检查网络、DNS、代理和 API 地址。"
                                               if connection else "本轮请求失败，请查看执行追踪。")
                actions = link("查看 Trace", f"research-trace:{index}")
                if not self.active:
                    actions += "　" + link("重试", f"research-resume:{index}")
                reply.setText(plain(reason) + f"<p>{actions}</p>")
            elif ask:
                options = ask.get("options", [])
                message = plain(ask["question"])
                if pending:
                    if card.clarification is None:
                        choices = ClarificationList(options)
                        key = (space.get("id"), space.get("session_id", "default"), identifier)
                        selected, text = self.drafts.pop(key, (None, ""))
                        if selected is not None and selected < len(options):
                            choices.select(selected, True, focus=False)
                        choices.entry.setText(text)
                        choices.submitted.connect(lambda text, ident=identifier: self.submit_clarification(ident, text))
                        card.layout().insertWidget(1, choices)
                        card.clarification = choices
                    card.clarification.setEnabled(not self.active)
                elif options:
                    message += "<br>" + "<br>".join(f"{i}. {plain(option)}" for i, option in enumerate(options, 1))
                reply.setText(message)
            elif (run.get("workflow") or {}).get("mode") == "catalog":
                # File titles are literal text, even when they contain Markdown or citation syntax.
                reply.setText(plain(run["answer"] or "正在读取目录…"))
            else:
                answer = run.get("stream_answer") or run["answer"] or ("正在处理…" if run["status"] == "运行中" else run["status"])
                completed = run["status"] == "已完成"
                snapshot = (answer, index, current_theme(), completed, run.get("answer_layout"),
                            self.discussion_space.viewport().width() >= 680)
                if getattr(reply, "answer_snapshot", None) != snapshot:
                    semantic = completed and self.render_answer_layout(card, run.get("answer_layout"), index)
                    sections = self.answer_card_markup(answer_cards(answer)) if completed and not semantic else ""
                    markup = sections or markdown_html(answer, {}, {}, renderer=None)
                    markup = CITATION.sub(
                        lambda match: self.citation_html(index, int(match[1]), match[0]), markup)
                    reply.setText(markup)
                    reply.answer_snapshot = snapshot
                    # Markdown and section cards render the whole answer. A saved
                    # layout may cover only a preview of the original response.
                    card.answer_is_partial = semantic and self.layout_omits_text(answer, run["answer_layout"]["blocks"])
                    card.has_semantic_layout = bool(semantic)
                reply.setVisible(not card.has_semantic_layout)
                card.full_answer.setVisible(card.answer_is_partial)
            from .tool_output import show_figures
            show_figures(card, run.get("evidence", ()) if run["status"] == "已完成" else ())
            if expanded:
                expanded_row = row
                if self.turn_details.parent() is not row:
                    row.layout().addWidget(self.turn_details)
                self.turn_details.show()
                self.update_task_header(run, index)
                self.render_turn_details(run, index)
        if expanded_row is None:
            self.turn_details.hide()
        self.turn_layout.activate()
        if self.discussion_space.anchor:
            self.discussion_space.schedule_reveal()
        else:
            scroll.setValue(position_before_render)

    @staticmethod
    def layout_omits_text(answer, blocks):
        # Layout generation normalizes headings and can regroup paragraphs.
        expected = layout_blocks(answer, force=True)
        if blocks == expected:
            return False
        shown = "".join("".join(blocks).split())
        return shown not in ("".join(answer.split()), "".join("".join(expected).split()))

    def render_answer_layout(self, card, payload, index, *, scroll_area=None):
        scroll_area = scroll_area or self.discussion_space
        target = card.semantic_layout
        while target.count():
            widget = target.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        if not isinstance(payload, dict):
            return False
        blocks = payload.get("blocks")
        layout = payload.get("layout")
        if (not isinstance(blocks, list) or not all(isinstance(block, str) for block in blocks)
                or not validate_layout(layout, len(blocks), blocks)):
            return False
        final_body, closing = split_closing_summary(blocks[-1])
        blocks = [*blocks[:-1], final_body]

        def render_text(markdown, *, rich_component=False):
            if rich_component or "```mermaid" in markdown:
                browser = ResearchReportBrowser()
                browser.viewport().installEventFilter(scroll_area)
                browser.setOpenLinks(False)
                browser.anchorClicked.connect(self.open_detail)
                browser.set_markdown(CITATION.sub(
                    lambda match: self.citation_markdown(index, int(match[1]), match[0]), markdown))
                return browser
            label = WrappedOverviewLabel()
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            label.setTextFormat(Qt.TextFormat.RichText)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction |
                                          Qt.TextInteractionFlag.TextSelectableByMouse)
            label.linkActivated.connect(lambda url: self.open_detail(QUrl(url)))
            markup = markdown_html(markdown, {}, {}, renderer=None)
            label.setText(CITATION.sub(
                lambda match: self.citation_html(index, int(match[1]), match[0]), markup))
            label.installEventFilter(scroll_area)
            return label

        for group in layout["groups"]:
            component = group["component"]
            if component == "Divider":
                separator = QFrame()
                separator.setObjectName("ResearchLayoutDivider")
                separator.setFixedHeight(1)
                target.addWidget(separator)
                continue
            container = QTabWidget() if component == "Tabs" else QWidget()
            if component != "Tabs":
                horizontal = component == "Row" and scroll_area.viewport().width() >= 680
                children = QHBoxLayout(container) if horizontal else QVBoxLayout(container)
                children.setContentsMargins(0, 0, 0, 0)
                children.setSpacing(12)
            for number, item in enumerate(group["items"], 1):
                bare_text = component == "Text"
                panel = QWidget() if bare_text else QFrame()
                panel.setObjectName(
                    "ResearchLayoutText" if bare_text else
                    "ResearchLayoutCallout" if component == "Callout" else
                    "ResearchLayoutEvidence" if component == "Evidence" else
                    "ResearchLayoutTable" if component == "Table" else
                    "ResearchResultCard")
                panel.setProperty("layoutComponent", component)
                body = QVBoxLayout(panel)
                body.setAlignment(Qt.AlignmentFlag.AlignTop)
                if bare_text:
                    body.setContentsMargins(4, 4, 4, 4)
                else:
                    body.setContentsMargins(12, 12, 12, 12)
                title = item["title"]
                markdown = "\n\n".join(blocks[block] for block in item["blocks"])
                cited_sources = sorted(set(re.findall(r"【E\d+】", markdown)))
                original_heading = re.match(r"^ {0,3}#{1,6}[ \t]+([^\n]+)\n*", markdown)
                if original_heading:
                    title = title.strip() or original_heading[1].strip()
                    markdown = markdown[original_heading.end():]
                if component == "Evidence":
                    source_label = QLabel("证据来源 " + " ".join(cited_sources))
                    source_label.setObjectName("ResearchLayoutSource")
                    source_label.setWordWrap(True)
                    source_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                                         Qt.TextInteractionFlag.TextSelectableByKeyboard)
                    body.addWidget(source_label)
                if component != "Tabs" and (title or component in ("List", "Timeline")):
                    prefix = f"{number}. " if component in ("List", "Timeline") and not original_heading else ""
                    heading_label = heading(prefix + title)
                    heading_label.setTextFormat(Qt.TextFormat.PlainText)
                    heading_label.setWordWrap(True)
                    heading_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
                    heading_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                                          Qt.TextInteractionFlag.TextSelectableByKeyboard)
                    body.addWidget(heading_label)
                body.addWidget(render_text(markdown, rich_component=component in ("Diagram", "Table")))
                if component == "Tabs":
                    container.addTab(panel, title or str(number))
                elif component == "Timeline":
                    stage = QWidget()
                    stage_row = QHBoxLayout(stage)
                    stage_row.setContentsMargins(0, 0, 0, 0)
                    marker = QLabel(str(number))
                    marker.setObjectName("ResearchLayoutStage")
                    marker.setAlignment(Qt.AlignmentFlag.AlignCenter)
                    marker.setFixedSize(26, 26)
                    stage_row.addWidget(marker, 0, Qt.AlignmentFlag.AlignTop)
                    stage_row.addWidget(panel, 1)
                    children.addWidget(stage)
                else:
                    children.addWidget(panel, 1)
            target.addWidget(container)
        if closing:
            summary_card = QFrame()
            summary_card.setObjectName("ResearchResultCard")
            summary_layout = QVBoxLayout(summary_card)
            summary_layout.setContentsMargins(12, 12, 12, 12)
            summary_layout.addWidget(render_text(closing))
            target.addWidget(summary_card)
        return True

    @staticmethod
    def answer_card_markup(components):
        if not isinstance(components, list) or not components:
            return ""
        try:
            nodes = {node["id"]: node for node in components}
            root = nodes["root"]
            if root["component"] != "Column":
                return ""
            cards = []
            for identifier in root["children"]:
                section = nodes[identifier]
                column = nodes[section["child"]]
                title, body = (nodes[key] for key in column["children"])
                if (section["component"], column["component"], title["component"], body["component"]) != (
                        "Card", "Column", "Text", "Text"):
                    return ""
                cards.append(research_card(title["text"], markdown_html(body["text"], {}, {}, renderer=None)))
            return "".join(cards)
        except (KeyError, TypeError, ValueError, AttributeError):
            return ""

    def render_turn_details(self, run, index):
        mindmap = self.mindmap_for(run) if run else None
        self.discussion_mindmap_card.setVisible(bool(mindmap) and not self.compact_path(run))
        self.discussion_mindmap.set_mindmap(mindmap)
        self.full_map_button.setEnabled(bool(run and self.has_result(run) and run.get("answer")))
        show_summary = bool(run and run["status"] not in ("运行中", "等待补充"))
        self.discussion_summary_card.setVisible(show_summary)
        if show_summary:
            status = run["status"]
            answer = run["answer"]
            if status in ("已完成", "部分完成") and answer:
                sentences = []
                for line in answer.splitlines():
                    clean = re.sub(r"^[#>*\-\s]+", "", line).strip()
                    if clean and not line.lstrip().startswith(("#", "`", "|")):
                        sentences.append(clean)
                    if sum(map(len, sentences)) >= 140:
                        break
                summary = " ".join(sentences) or answer
                summary = re.sub(r"[*_`]+", "", summary)
            elif status in ("未发布", "达到调用上限", "失败") and answer:
                summary = answer
            else:
                fallback = {"已停止": "研究运行已手动停止。", "达到时间上限": "研究未能在运行时间上限内完成。",
                            "已中断": "应用退出时研究尚未完成。"}
                summary = next((message for _, message in reversed(run["trace"])
                                if message != status and any(word in message for word in ("失败", "超时", "未完成"))),
                               fallback.get(status, "研究未生成可用结论，可查看执行追踪了解失败阶段。"))
            excerpt = summary[:180].strip() + ("…" if len(summary) > 180 else "")
            report = self.has_report(run)
            self.discussion_summary_card.findChild(QLabel, "PanelTitle").setText("研究报告" if report else "任务总结")
            actions = link("查看研究报告 ›", f"research-report:{index}") if report else ""
            self.discussion_summary.setText(
                f"<p><b>{escape(status)}</b></p><p>{plain(excerpt)}</p>" +
                (f"<p>{actions}</p>" if actions else ""))

    def render_chat(self, *, retry_map=False):
        space = self.selected()
        tab = self.work_tabs.currentIndex()
        full_map = tab == 2
        if tab != 0:
            self.discussion_space.stop_following()
        if full_map:
            self.full_map_run = next((run for run in reversed(space["runs"])
                                      if in_session(space, run) and self.is_research(run) and self.has_result(run) and (run.get("answer") or run.get("full_mindmap"))
                                      and run["id"] == self.map_turn), None) if space else None
        self.full_map_panel.setVisible(full_map and self.full_map_run is not None)
        self.map_history.setVisible(full_map and self.full_map_run is None)
        self.report_history.setVisible(tab == 3 and self.report_turn is None)
        self.chat.setVisible(tab == 4)
        self.evidence_matrix.setVisible(tab == 1)
        self.report_panel.setVisible(tab == 3 and self.report_turn is not None)
        self.discussion_space.setVisible(tab == 0)
        if full_map:
            if self.full_map_run is not None:
                self.ensure_full_mindmap(self.full_map_run, retry=retry_map)
            else:
                self.map_history.set_runs(space["runs"] if space else [],
                                          lambda run: in_session(space, run) and self.is_research(run) and self.has_result(run) and bool(
                                              run.get("full_mindmap") or run.get("answer")))
            return
        if tab == 0:
            self.render_discussion(space)
            return
        if tab == 1:
            self.render_evidence_matrix(space)
            return
        if tab == 4:
            self.chat.set_runs(space["runs"] if space else [], lambda run: in_session(space, run))
            return
        if self.report_turn is None:
            self.report_history.set_runs(space["runs"] if space else [],
                                              lambda run: in_session(space, run) and self.has_report(run))
            return
        for index, run in enumerate(space["runs"] if space else []):
            if run["id"] == self.report_turn and in_session(space, run) and self.has_report(run):
                self.render_outcome(run, index)
                return
        self.reset_turn_tab(3)

    def report_action(self, scheme):
        space = self.selected()
        for index, run in enumerate(space["runs"] if space else []):
            if run["id"] == self.report_turn:
                self.open_detail(QUrl(f"{scheme}:{index}"))
                return

    def note_html(self, index, text):
        return CITATION.sub(lambda m: self.citation_html(index, int(m[1]), m[0]), plain(text))

    def render_evidence_matrix(self, space):
        groups = self.evidence_groups(space)
        for group in groups:
            index = group["run_index"]
            run = space["runs"][index]
            if not self.has_report(run):
                continue
            state = run.get("workflow") or {}
            goals = state.get("requirements", [])
            group["review"] = [(s["title"], self.note_html(index, s["text"]))
                               for s in outcome_sections(run) if s["area"] == "evidence"]
            if goals:
                met = sum(g.get("status") == "已满足" for g in goals)
                group["review_summary"] = f"{met}/{len(goals)} 项验收目标已满足"
        self.evidence_matrix.set_groups(groups)

    def reveal_questions(self):
        page = self.report_scroll.widget()
        if not page or not page.questions.toggle.isChecked():
            return
        # Reveal the first open question without skipping the heading on long lists.
        bar = self.report_scroll.verticalScrollBar()
        top = page.questions.y()
        bottom = top + page.questions.height() + 10
        offset = min(top - 10, bottom - self.report_scroll.viewport().height())
        if offset > bar.value():
            bar.setValue(offset)

    def render_outcome(self, run, index):
        state = run.get("workflow") or {}
        snapshot = (run["id"], index, current_theme(), run["status"], run.get("answer"),
                    run.get("answer_layout"), state.get("publication"))
        if self.report_snapshot == snapshot:
            return
        sections = outcome_sections(run)
        question_count = sum(s["area"] == "questions" for s in sections)
        status = run["status"]
        if state.get("publication"):
            status = quality_text(state) or status
        elif status in ("已完成", "部分完成") and not state.get("requirements"):
            status += " · 历史回答，未记录独立审查"
        page = ReportPage(run["question"], status, question_count, self.open_detail)
        self.report_scroll.stop_following()
        self.report_scroll.setWidget(page)
        page.questions.toggle.toggled.connect(self.report_scroll.stop_following)
        page.questions.toggle.toggled.connect(
            lambda opened: opened and QTimer.singleShot(0, page, self.reveal_questions))
        for n, section in enumerate(sections):
            area, text = section["area"], section["text"]
            if area in ("header", "evidence"):
                continue
            if area == "answer":
                layout = run.get("answer_layout")
                # A cached layout from an earlier draft may contain withheld blocks.
                if (isinstance(layout, dict) and run["status"] == "部分完成"
                        and layout.get("blocks") != layout_blocks(text, force=True)):
                    layout = None
                if not self.render_answer_layout(page, layout, index, scroll_area=self.report_scroll):
                    page.add_markdown(CITATION.sub(
                        lambda m: self.citation_markdown(index, int(m[1]), m[0]), text), self.report_scroll)
                continue
            markup = self.note_html(index, text)
            if area == "questions":
                target = page.questions.items
                markup += "<p>" + link("继续追问 ›", f"research-followup:{index}-{n}") + "</p>"
            else:
                target = page.semantic_layout
                if area == "status":
                    reason = sections[0]["summary"]
                    if reason:
                        markup += "<p>" + plain(reason) + "</p>"
            target.addWidget(report_note(section["title"], markup, self.open_detail))
        if not question_count:
            page.questions.items.addWidget(report_note("", "本轮没有记录待核查的问题。", self.open_detail))
        self.report_scroll.verticalScrollBar().setValue(0)
        self.report_snapshot = snapshot

    def citation_href(self, index, number):
        return f"research-content:{index}-{number}"

    def web_citation_href(self, index, number):
        space = self.selected()
        if space and 0 <= index < len(space["runs"]):
            evidence = space["runs"][index].get("evidence", [])
            if 0 < number <= len(evidence) and evidence[number - 1]["kind"] == "web":
                target = QUrl(evidence[number - 1].get("url", ""))
                if target.scheme() in ("http", "https") and target.host():
                    return f"research-web:{index}-{number}"
        return ""

    def citation_html(self, index, number, label):
        href = self.citation_href(index, number)
        external = self.web_citation_href(index, number)
        return link(label, href) + (" " + link("↗", external) if external else "")

    def citation_markdown(self, index, number, label):
        primary = f"[{label}]({self.citation_href(index, number)})"
        external = self.web_citation_href(index, number)
        return primary + (f" [↗]({external})" if external else "")

    def open_detail(self, url):
        scheme = url.scheme()
        if scheme not in ("research-fold", "research-claims", "research-path", "research-content", "research-trace", "research-export",
                          "research-resume", "research-subtask", "research-conclusion", "research-answer", "research-map",
                          "research-web", "research-report", "research-followup"):
            return
        index, _, reference = url.path().partition("-")
        space = self.selected()
        if not space or not index.isdigit() or int(index) >= len(space["runs"]):
            return
        index = int(index)
        run = space["runs"][index]
        if not in_session(space, run):
            return
        if scheme in ("research-report", "research-conclusion", "research-followup"):
            if not self.has_report(run):
                return
            if scheme != "research-followup":
                self.report_turn = run["id"]
                self.report_snapshot = None
                self.work_tabs.setCurrentIndex(3)
                self.render_chat()
            elif reference.isdigit():
                sections = outcome_sections(run)
                if int(reference) < len(sections) and sections[int(reference)]["question"]:
                    question = sections[int(reference)]["question"]
                    self.work_tabs.setCurrentIndex(0)
                    cursor = self.composer.textCursor()
                    cursor.movePosition(cursor.MoveOperation.End)
                    cursor.insertText(("\n" if self.composer.toPlainText() else "") +
                                      f"关于「{run['question']}」的研究报告，{question}")
                    self.composer.setTextCursor(cursor)
                    self.composer.setFocus()
            return
        if scheme in ("research-fold", "research-claims"):
            opened = self.open_paths if scheme == "research-fold" else self.open_claims
            opened.symmetric_difference_update([run["id"]])
            self.render_discussion(space)
            self.path_scroll.start(0)
            return
        if scheme == "research-web":
            evidence = run.get("evidence", [])
            number = int(reference) if reference.isdigit() else 0
            if 0 < number <= len(evidence) and evidence[number - 1]["kind"] == "web":
                target = QUrl(evidence[number - 1].get("url", ""))
                if target.scheme() in ("http", "https") and target.host():
                    QDesktopServices.openUrl(target)
            return
        if scheme in ("research-trace", "research-path"):
            if self.is_research(run):
                self.expanded_turn = run["id"]
                self.discussion_limit = max(self.discussion_limit, index+1)
                self.work_tabs.setCurrentIndex(0)
            self.open_paths.add(run["id"])
            if scheme == "research-path":
                self.trace.manual = False
                self.trace.path_focus = None
            previous_key = self.trace.path_focus
            previous_id = self.detail_run[0].get("parent") if self.detail_run else None
            self.show_detail((run, None, None), self.trace)
            if previous_id == run["id"] and any(n["id"] == previous_key for layer in execution_path(run) for n in layer):
                self.trace.select_node(previous_key)
                self.render_trace(run)
            if self.is_research(run):
                self.render_discussion(space)
                self.path_scroll.start(0)
            return
        if scheme == "research-map":
            self.map_turn = run["id"]
            self.work_tabs.setCurrentIndex(2)
            self.render_chat()
        elif scheme == "research-export":
            self.export_report(run)
        elif scheme == "research-resume":
            self.start(resume=index)
        elif scheme == "research-subtask":
            tasks = run.get("workflow", {}).get("tasks", [])
            if reference.isdigit() and 0 < int(reference) <= len(tasks):
                self.show_detail((run, None, int(reference) - 1), self.content)
        elif scheme == "research-answer":
            self.show_detail((run, None, "answer"), self.content)
        else:
            self.show_detail((run, int(reference) if reference.isdigit() else None, None), self.content)

    def show_detail(self, selection, pane, *, reveal=True):
        if reveal:
            self.sidebar_toggle.setChecked(False)
        self.previewed_source_id = None
        if self.detail_run != selection:
            self.subtask_cache = None
            self.subtask_timer.stop()
            self.detail_run = selection
        self.detail_slot.setCurrentWidget(self.detail)
        already_current = self.tabs.currentWidget() is pane
        self.select_detail_tab(pane)
        if already_current:
            self.render_detail()

    def refresh_detail_tab(self):
        if self.detail_run and self.detail_slot.currentWidget() is self.detail:
            self.render_detail()

    def switch_trace_mode(self):
        if self.detail_run:
            self.render_trace(self.detail_run[0])
            if self.trace.path_focus:
                self.trace.jump.start(0)

    def select_graph_node(self, key):
        run = next((r for r in self.selected()["runs"] if r["id"] == self.expanded_turn), None)
        if run:
            self.show_detail((run, None, None), self.trace)
            self.select_trace_node(key, toggle=False)

    def select_trace_node(self, key, *, toggle=True):
        if not self.detail_run:
            return
        run = self.detail_run[0]
        self.open_paths.add(run["id"])
        self.trace.select_node(key, toggle=toggle)
        self.render_trace(run)
        self.expanded_turn = run["id"]
        self.discussion_limit = max(self.discussion_limit, self.selected()["runs"].index(run)+1)
        self.work_tabs.setCurrentIndex(0)
        self.render_discussion(self.selected())
        if toggle:
            self.reveal_graph_node(key)

    def reveal_graph_node(self, key):
        self.discussion_space.stop_following()
        node = self.graph.buttons.get(self.graph.aliases.get(key, key))
        if node:
            self.path_view.ensureWidgetVisible(node, 12, 0)
            self.discussion_space.ensureWidgetVisible(self.path_view, 0, 12)

    def toggle_trace(self, index):
        if not self.detail_run:
            return
        run = self.detail_run[0]
        key = (run["id"], index)
        if key in self.expanded_trace:
            self.expanded_trace.remove(key)
        else:
            self.expanded_trace.add(key)
        if index < len(self.trace.rows):
            self.trace.pin(self.trace.rows[index], index)
        else:
            self.trace.pause_following()
        node = run.get("trace_nodes", {}).get(str(index))
        if node and execution_path(run):
            self.select_trace_node(node, toggle=False)
            self.trace.jump.stop()
        else:
            self.render_trace(run)

    def render_trace(self, run):
        events = []
        layers = execution_path(run)
        owners = run.get("trace_nodes", {})
        nodes = {node["id"]: node for layer in layers for node in layer}
        latest = {key: i for i in range(len(run["trace"])) if (key := owners.get(str(i)))}
        last = len(run["trace"]) - 1
        usage_by_event = run.get("trace_usage", {})
        totals = {}
        for recorded in usage_by_event.values():
            for key, value in recorded.items():
                totals[key] = totals.get(key, 0) + value
        for index, (timestamp, message) in enumerate(run["trace"]):
            stage, _, details = message.partition(" · ")
            active = run["status"] == "运行中" and index == last
            node = nodes.get(owners.get(str(index)))
            if node:
                active = node["status"] == "执行中" and latest[node["id"]] == index
            terminal = index == last and not active and run["status"] != "已完成"
            pieces = details.split(" · ") if details else []
            elapsed = ""
            if pieces and pieces[-1].endswith(" 秒"):
                duration = pieces.pop()
                try:
                    seconds = float(duration.removesuffix(" 秒"))
                    elapsed = f"{seconds * 1000:.0f} ms" if seconds < 1 else f"{seconds:g} s"
                except ValueError:
                    elapsed = duration
            symbol = "trace"
            for keyword, candidate in (("核对", "shield"), ("检索", "research"), ("读取", "library"),
                                       ("规划", "clipboard"), ("生成", "flow"), ("总结", "flow")):
                if keyword in stage:
                    symbol = candidate
                    break
            if stage == "生成回答" and pieces:
                stage = "模型分析 · " + pieces.pop(0)
            details = " · ".join(pieces)
            expanded = (run["id"], index) in self.expanded_trace
            usage = usage_by_event.get(str(index), {})
            if index == last and stage in ("已完成", "部分完成", "失败", "未发布", "达到调用上限", "已停止", "达到时间上限"):
                usage = totals
            if node and self.trace.by_time.isChecked():
                stage = node["label"] + " · " + stage
            events.append((stage, timestamp[11:], elapsed, details, expanded, symbol, usage, str(index) in run.get("trace_models", {}), active, terminal))
        self.trace.show_events(f"Run {run['id'][:8]}", run["status"], events,
                               run["trace"][0][0] if events else "", run["trace"][-1][0] if events else "",
                               layers=layers, owners=owners, run_id=run["id"], totals=totals)

    def open_model_call(self, index):
        if not self.detail_run:
            return
        run = self.detail_run[0]
        call = run.get("trace_models", {}).get(str(index))
        if not call:
            return
        identifier = f"{run['id']}:{index}"
        for tab in range(self.tabs.count()):
            pane = self.tabs.widget(tab)
            if pane.property("traceModel") == identifier:
                self.select_detail_tab(pane)
                return
        usage = run.get("trace_usage", {}).get(str(index), {})
        prompt = "\n\n".join(f"[{item['role']}]\n{item['content']}" for item in call["messages"])
        pane = QPlainTextEdit()
        pane.setReadOnly(True)
        pane.setProperty("traceModel", identifier)
        output = call.get("response") or "未收到模型输出"
        error = "\n\n调用异常\n" + call["error"] if call.get("error") else ""
        pane.setPlainText(
            f"模型 {call.get('model', '')}\n"
            f"输入 Token：{usage.get('prompt_tokens', '未返回')}    输出 Token：{usage.get('completion_tokens', '未返回')}"
            f"\n\n请求 Prompt\n{prompt}\n\n模型返回\n{output}{error}")
        self.tabs.addTab(pane, menu_symbol_icon("document"), f"模型调用 {index + 1}")
        self.select_detail_tab(pane)

    def export_trace(self):
        if not self.detail_run:
            return
        run = self.detail_run[0]
        path, _ = QFileDialog.getSaveFileName(
            self, "导出 Trace", f"trace-{run['id'][:8]}.json", "JSON (*.json)")
        if not path:
            return
        payload = trace_payload(run)
        try:
            Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        except OSError as exc:
            self.window.error(f"无法导出 Trace：{exc}")

    def render_detail(self):
        run, reference, subtask = self.detail_run
        if self.tabs.currentWidget() is self.pdf_panel or self.tabs.currentWidget().property("traceModel"):
            return
        if self.tabs.currentWidget() is self.trace:
            self.render_trace(run)
            return
        if subtask == "answer":
            index = self.selected()["runs"].index(run)
            answer = CITATION.sub(lambda match: self.citation_markdown(index, int(match[1]), match[0]), run["answer"])
            self.content.show_cards([("研究 Agent", answer, True, run["status"], "", True)])
            return
        if subtask is not None:
            if self.subtask_cache is self.detail_run:
                return
            if not self.subtask_timer.isActive():
                self.content.show_cards([], "正在加载子任务结果…")
                self.subtask_timer.start()
            return
        entries = []
        for index, source in enumerate(run["evidence"], 1):
            if reference is not None and index != reference:
                continue
            action = ""
            if source.get("mcp") and not source.get("pdf_urls"):
                action = link("打开来源", f"research-browser:{index}")
            elif source["kind"] == "academic":
                actions = [link("在浏览器中打开", f"research-browser:{index}")]
                if self.download_path(source, existing=True).is_file():
                    actions.extend((link("预览", f"research-preview:{index}"),
                                    link("在阅读列表打开", f"research-reader:{index}")))
                else:
                    actions.append(link("下载到本地", f"research-download:{index}"))
                action = "　　".join(actions)
            elif source["kind"] == "web":
                action = link("打开网页", f"research-browser:{index}")
            elif source["kind"] == "paper":
                action = "　　".join((link("预览", f"research-pdf:{index}"),
                                     link("在阅读列表打开", f"research-paper-reader:{index}")))
            excerpt = f"<p>{plain(source['text'])}</p>"
            if source.get("calculated"):
                excerpt += "<p><b>本地工具结果（非原文）</b></p><p>" + plain(source["calculated"]) + "</p>"
            entries.append((f"E{index} · {source['title']}", excerpt,
                            False, position(source), action, reference is not None))
        self.content.show_cards(entries, "暂无可定位证据。")

    def render_subtask(self):
        if not self.detail_run or self.detail_slot.currentWidget() is not self.detail or self.tabs.currentWidget() is not self.content:
            return
        run, _, subtask = self.detail_run
        if not isinstance(subtask, int):
            return
        task = run["workflow"]["tasks"][subtask]
        index = self.selected()["runs"].index(run)
        answer = CITATION.sub(lambda match: self.citation_markdown(index, int(match[1]), match[0]), task["answer"])
        answer = conclusion_markdown(answer)
        self.content.show_cards([(task["title"], answer, True, task["status"], "", True)])
        self.subtask_cache = self.detail_run

    def open_pdf(self, url):
        if url.scheme() in ("research-content", "research-web"):
            self.open_detail(url)
            return
        scheme = url.scheme()
        if scheme not in ("research-pdf", "research-browser", "research-download",
                          "research-preview", "research-reader", "research-paper-reader") or not self.detail_run or not url.path().isdigit():
            return
        evidence = self.detail_run[0]["evidence"]
        index = int(url.path()) - 1
        if not 0 <= index < len(evidence):
            return
        source = evidence[index]
        if source["kind"] == "paper":
            if scheme == "research-pdf":
                self.open_inline_pdf(source, local=True)
            elif scheme == "research-paper-reader":
                self.window.open_research_paper(source["id"], source["page"], source.get("rects", ()))
        elif source["kind"] in ("academic", "web"):
            if scheme == "research-browser":
                target = QUrl(source["url"])
                if target.scheme() in ("http", "https") and target.host():
                    QDesktopServices.openUrl(target)
            elif scheme == "research-download":
                self.begin_download(source)
            elif scheme == "research-preview":
                self.open_inline_pdf(source)
            elif scheme == "research-reader":
                try:
                    data = self.download_path(source, existing=True).read_bytes()
                    paper = self.window.library.import_pdf(data, source["title"], source["url"])
                    self.window.open_research_paper(paper["id"])
                except (OSError, RuntimeError, ValueError) as exc:
                    self.window.error(f"无法导入阅读列表：{exc}")

    def set_download_status(self, message):
        self.download_status.setText(message)
        self.download_status.show()

    def begin_download(self, source):
        if self.pdf_download_only and (self.pdf_request is not None or
                                       (self.pdf_downloader and self.pdf_downloader.current is not None)):
            return
        if self.download_path(source, existing=True).is_file():
            self.download_ready()
            return
        target = QUrl(source["url"])
        if target.scheme() != "https" or not target.host():
            self.set_download_status("下载失败，论文链接无效。")
            return
        self.clear_pdf()
        self.pdf_download_only = True
        self.pdf_source = dict(source)
        self.pdf_target = self.download_path(source)
        try:
            self.pdf_target.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            self.set_download_status("下载失败，无法创建本地缓存目录。")
            return
        self.set_download_status("正在查找 PDF 下载地址…")
        if (source["id"].lower().startswith(("10.2139/ssrn.", "10.20944/preprints"))
                or target.host() in ("www.preprints.org", "preprints.org", "papers.ssrn.com")):
            self.start_browser_download(source)
            return
        token = self.pdf_request = object()
        job = ResearchPDFJob(token, source, False, lambda progress: download_citation_pdf(
            source, progress=progress), report_progress=True)
        job.events.update.connect(self.finish_inline_pdf, Qt.ConnectionType.QueuedConnection)
        self.window.pool.start(job)

    def open_inline_pdf(self, source, *, local=False):
        self.sidebar_toggle.setChecked(False)
        self.clear_pdf()
        self.pdf_download_only = False
        self.pdf_status.setText("正在加载 PDF…")
        self.pdf_status.show()
        self.pdf_view.hide()
        self.tabs.addTab(self.pdf_panel, menu_symbol_icon("document"), "PDF")
        self.tabs.setCurrentWidget(self.pdf_panel)
        self.detail_slot.setCurrentWidget(self.detail)
        token = self.pdf_request = object()
        path = self.window.library.pdf_path(source) if local else self.download_path(source, existing=True)
        job = ResearchPDFJob(token, source, local, path.read_bytes)
        job.events.update.connect(self.finish_inline_pdf, Qt.ConnectionType.QueuedConnection)
        self.window.pool.start(job)

    @Slot(str, object)
    def finish_inline_pdf(self, kind, result):
        if kind == "progress":
            token, size, total = result
            if token is self.pdf_request:
                message = f"正在下载 PDF · {size / 1048576:.1f} MB"
                if total:
                    message += f" / {total / 1048576:.1f} MB"
                self.set_download_status(message)
            return
        token, source, local, data = result
        if token is not self.pdf_request:
            return
        self.pdf_request = None
        document = None
        if isinstance(data, bytes) and data:
            try:
                document = fitz.open(stream=data, filetype="pdf")
                if document.needs_pass or not len(document):
                    raise ValueError("PDF 无法阅读")
                if self.pdf_download_only:
                    document.close()
                    document = None
                    self.pdf_target.parent.mkdir(parents=True, exist_ok=True)
                    temp = self.pdf_target.with_name(uuid4().hex + ".part")
                    try:
                        temp.write_bytes(data)
                        temp.replace(self.pdf_target)
                    except OSError:
                        self.set_download_status("下载失败，无法保存 PDF。")
                        return
                    finally:
                        temp.unlink(missing_ok=True)
                    self.download_ready()
                    return
                self.pdf_view.set_follow_theme(self.window.profile_config["pdf_follow_theme"])
                width = max(100, self.pdf_panel.width() - 34)
                self.pdf_view.scale = width / document[0].rect.width
                self.pdf_view.load(document, source.get("page", 0))
                self.pdf_document = document
                self.pdf_view.show()
                self.pdf_status.hide()
                if local and source.get("rects"):
                    self.pdf_view.show_citation(source["page"], source["rects"])
                return
            except (OSError, RuntimeError, ValueError):
                self.pdf_view.clear_document()
                if document is not None:
                    document.close()
                self.pdf_document = None
        if self.pdf_download_only:
            self.start_browser_download(source)
        else:
            self.pdf_status.setText("原文 PDF 无法读取。")

    def start_browser_download(self, source):
        if self.pdf_downloader is None:
            from paperreader.ui.research_download import ResearchDownload
            self.pdf_downloader = ResearchDownload(self.window.library.root, self.pdf_panel)
            self.pdf_downloader.hide()
            self.pdf_downloader.ready.connect(self.browser_pdf_ready)
            self.pdf_downloader.status_changed.connect(self.set_download_status)
            self.pdf_downloader.failed.connect(self.set_download_status)
        self.pdf_downloader.start(source, self.pdf_target)

    @Slot(object)
    def browser_pdf_ready(self, path):
        source = self.pdf_source
        if (source is None or Path(path) != self.pdf_target
                or self.detail_slot.currentWidget() is not self.detail):
            return
        self.download_ready()

    def download_ready(self):
        self.clear_pdf()
        self.select_detail_tab(self.content)
        self.refresh_detail_tab()
        self.set_download_status("PDF 已下载到本地。")

    def export_report(self, run):
        space = self.selected()
        if not space or not in_session(space, run) or not self.has_report(run):
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出研究报告", "research.md", "Markdown (*.md)")
        if not path:
            return
        sections = [f"# {space['name']}"]
        sections.append(f"## {run['question']}\n\n{run['status']}")
        state = run.get("workflow", {})
        publication = state.get("publication")
        if publication:
            checks = ["### 目标核验", "全部通过" if publication["verdict"] == "PASS" else "限定交付"]
            for goal in state["requirements"]:
                refs = "".join(f"【E{n}】" for n in goal["refs"])
                checks.append(f"- {goal['text']} · {goal['status']} {refs}")
            sections.append("\n".join(checks))
        elif state.get("quality") and not state.get("requirements"):
            checks = ["### 主张核验", quality_text(state)]
            for claim in state.get("claims", []):
                refs = "".join(f"【E{n}】" for n in claim["refs"])
                checks.append(f"- {chr(64+claim['task'])} · {claim['support']} · {claim['claim']} {refs}")
            if state.get("gap"):
                checks.append("待核验　" + state["gap"])
            sections.append("\n".join(checks))
        if state.get("requirements") or run["status"] not in ("已完成", "部分完成"):
            for section in outcome_sections(run)[1:]:
                if publication and section["title"] == "验收条件":
                    continue
                sections.append(f"### {section['title']}\n\n{section['text']}")
                if section["question"]:
                    sections.append("建议追问 · " + section["question"])
        elif run.get("answer"):
            sections.append(f"### 回答\n\n{run['answer']}")
        mindmap = self.mindmap_for(run)
        if mindmap:
            outline = ["### 研究思维脑图", mindmap["title"]]
            for branch in mindmap["branches"]:
                outline.append(f"- {branch['label']}")
                outline.extend(f"  - {point}" for point in branch["points"])
            sections.append("\n".join(outline))
        if run["status"] not in ("已完成", "部分完成"):
            sections.append(f"### 运行说明\n\n{state.get('withheld') or run.get('answer') or run['status']}")
        sections.append("### 证据")
        for index, source in enumerate(run["evidence"], 1):
            if publication and index not in publication["cited"]:
                continue
            if source["kind"] in ("academic", "web"):
                position = f"{source.get('level', '题录')} · {source['url']}"
            elif source["kind"] == "paper":
                position = f"PDF 第 {source['page'] + 1} 页"
            else:
                position = "题名" if source.get("level") == "题名" else f"第 {source['line']} 行"
            sections.append(f"- 【E{index}】{source['title']} · {position}\n\n{source['text']}")
            if source.get("calculated"):
                sections.append("本地工具结果（非原文）\n\n" + source["calculated"])
        try:
            Path(path).write_text("\n\n".join(sections) + "\n", encoding="utf-8")
        except OSError as exc:
            self.window.error(str(exc))
