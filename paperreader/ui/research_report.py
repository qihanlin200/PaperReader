"""Research report content with full-width tables and content-sized height."""
import re

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QTextLength, QTextTable
from PySide6.QtWidgets import QFrame
from paperreader.ui.markdown import MarkdownBrowser


class ResearchReportBrowser(MarkdownBrowser):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet("QTextBrowser { border: 0; background: transparent; padding: 0; }")
        self.setMinimumWidth(0)
        self._size_timer = QTimer(self)
        self._size_timer.setSingleShot(True)
        self._size_timer.timeout.connect(self._fit_content)
        self.document().documentLayout().documentSizeChanged.connect(self._schedule_size)
        self.mathUpdated.connect(self._schedule_size)

    def _schedule_size(self, *_):
        self._size_timer.start(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._schedule_size()

    def _fit_content(self):
        self.document().setTextWidth(max(100, self.viewport().width()))
        height = min(640, max(64, int(self.document().size().height()) + 8))
        if self.height() != height:
            self.setFixedHeight(height)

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
