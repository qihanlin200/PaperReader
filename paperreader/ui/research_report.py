"""Research report content with full-width tables and content-sized height."""
import re

from PySide6.QtCore import QTimer, Qt, QUrl
from PySide6.QtGui import QTextLength, QTextTable
from PySide6.QtWidgets import QFrame, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget
from paperreader.ui.markdown import MarkdownBrowser
from paperreader.ui.research_cards import ResearchConclusions, report_spacing
from paperreader.ui.research_overview import OverviewButton, WrappedOverviewLabel, label
from paperreader.ui.work_rail import menu_symbol_icon


class ReportFold(QWidget):
    def __init__(self, title, symbol, summary):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.toggle = OverviewButton()
        self.toggle.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.toggle.setObjectName("ResearchReportFold")
        self.toggle.setAccessibleName(title)
        self.toggle.setCheckable(True)
        self.toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        row = QHBoxLayout(self.toggle)
        row.setContentsMargins(10, 10, 12, 10)
        icon = label("")
        icon.setPixmap(menu_symbol_icon(symbol, color="#66ddda").pixmap(18, 18))
        row.addWidget(icon)
        row.addWidget(label(title, "PanelTitle"), 1)
        row.addWidget(label(summary, "ResearchOverviewMuted"))
        arrow = label("▾", "ResearchOverviewMuted")
        row.addWidget(arrow)
        layout.addWidget(self.toggle)
        self.content = QWidget()
        self.items = QVBoxLayout(self.content)
        self.items.setContentsMargins(6, 2, 6, 8)
        self.items.setSpacing(10)
        layout.addWidget(self.content)
        self.content.hide()
        self.toggle.toggled.connect(self.content.setVisible)
        self.toggle.toggled.connect(lambda opened: arrow.setText("▴" if opened else "▾"))


def report_note(title, markup, open_detail):
    frame = QFrame()
    frame.setObjectName("ResearchResultCard")
    body = QVBoxLayout(frame)
    body.setContentsMargins(12, 10, 12, 10)
    if title:
        body.addWidget(label(title, "PanelTitle", wrap=True))
    text = WrappedOverviewLabel()
    text.setTextFormat(Qt.TextFormat.RichText)
    text.setWordWrap(True)
    text.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
    text.linkActivated.connect(lambda url: open_detail(QUrl(url)))
    text.setText(markup)
    body.addWidget(text)
    return frame


class ReportPage(QWidget):
    def __init__(self, question, status, question_count, open_detail):
        super().__init__()
        self.open_detail = open_detail
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 18)
        layout.setSpacing(9)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.addWidget(label(question, "ResearchOverviewTitle", wrap=True))
        layout.addWidget(label(status, "ResearchOverviewMuted", wrap=True))
        self.semantic_layout = QVBoxLayout()
        self.semantic_layout.setSpacing(12)
        layout.addLayout(self.semantic_layout)
        self.questions = ReportFold("待探索问题", "question", f"{question_count} 组" if question_count else "暂无")
        layout.addWidget(self.questions)

    def add_markdown(self, markdown, scroll_area):
        # Keep incremental table and formula rendering for records without a layout.
        if "```mermaid" in markdown:
            # Mermaid completes asynchronously and needs the full document on redraw.
            browser = ResearchReportBrowser()
            browser.viewport().installEventFilter(scroll_area)
            browser.anchorClicked.connect(self.open_detail)
            self.semantic_layout.addWidget(browser)
            browser.set_markdown(markdown)
            return
        browser = ResearchConclusions(line_height=155)
        browser.viewport().installEventFilter(scroll_area)
        browser.setObjectName("ResearchConversation")
        browser.setStyleSheet("QTextBrowser { padding: 0; }")
        browser.anchorClicked.connect(self.open_detail)
        browser.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        browser.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        browser.document().documentLayout().documentSizeChanged.connect(
            lambda size: browser.setFixedHeight(int(size.height()) + 8))
        self.semantic_layout.addWidget(browser)
        browser.show_cards([("", markdown, True, "", "", False)])


class ResearchReportBrowser(MarkdownBrowser):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet("QTextBrowser { border: 0; background: transparent; padding: 0; }")
        self.setMinimumWidth(0)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._size_timer = QTimer(self)
        self._size_timer.setSingleShot(True)
        self._size_timer.timeout.connect(self._fit_content)
        self.document().documentLayout().documentSizeChanged.connect(self._schedule_size)
        self.mathUpdated.connect(self._schedule_size)
        self.document().setDocumentMargin(0)

    def html_fragment(self, text):
        return report_spacing(super().html_fragment(text))

    def _schedule_size(self, *_):
        self._size_timer.start(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._schedule_size()

    def _fit_content(self):
        # Leave room for Qt rounding percentage widths across table columns.
        self.document().setTextWidth(max(100, self.viewport().width() - 2))
        # Only the surrounding report scrolls, including over long tables.
        height = max(64, int(self.document().size().height()) + 8)
        if self.height() != height:
            self.setFixedHeight(height)
        # Qt can retain the previous wrap width's range after a splitter resize.
        self.verticalScrollBar().setRange(0, 0)

    def _replace_html(self, text):
        super()._replace_html(text)
        for frame in self.document().rootFrame().childFrames():
            if not isinstance(frame, QTextTable):
                continue
            fmt = frame.format()
            if frame.rows() == 1 and fmt.border() == 0:
                continue
            weights = []
            numeric = []
            for column in range(frame.columns()):
                values = []
                for row in range(frame.rows()):
                    cell = frame.cellAt(row, column)
                    cursor = cell.firstCursorPosition()
                    cursor.setPosition(cell.lastCursorPosition().position(),
                                       cursor.MoveMode.KeepAnchor)
                    values.append(cursor.selectedText())
                weights.append(max(8, min(32, max(map(len, values), default=8))))
                numeric.append(len(values) > 1 and all(re.fullmatch(
                    r"\s*[-+−]?[\d,.]+(?:\s*[%％])?\s*", value) for value in values[1:]))
            total = sum(weights)
            fmt.setWidth(QTextLength(QTextLength.Type.PercentageLength, 100))
            fmt.setColumnWidthConstraints([
                QTextLength(QTextLength.Type.PercentageLength, weight * 100 / total)
                for weight in weights])
            fmt.setCellPadding(8)
            frame.setFormat(fmt)
            for column, is_numeric in enumerate(numeric):
                for row in range(frame.rows()):
                    cell = frame.cellAt(row, column)
                    cursor = cell.firstCursorPosition()
                    end = cell.lastCursorPosition().position()
                    while cursor.position() <= end:
                        block = cursor.blockFormat()
                        block.setAlignment(Qt.AlignmentFlag.AlignRight if is_numeric
                                           else Qt.AlignmentFlag.AlignLeft)
                        cursor.setBlockFormat(block)
                        if not cursor.movePosition(cursor.MoveOperation.NextBlock):
                            break
        self._schedule_size()
