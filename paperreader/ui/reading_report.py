"""Reading reports with theme-aware section cards and responsive evidence tables."""
import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextLength, QTextTable

from paperreader.ui.markdown import MarkdownBrowser
from paperreader.ui.theme import theme_color


def report_cards(markup):
    """Style trusted rendered Markdown, never execute HTML supplied by a model."""
    # A section is a readable unit; keep its headings intact for the outline.
    background = theme_color('#101824')
    accent = theme_color('#66ddda')
    heading = re.compile(r'(<h2\b[^>]*>.*?</h2>)(.*?)(?=<h2\b|$)', re.S)

    def card(match):
        title = re.sub(r'<h2\b[^>]*>',
                       f'<h2 style="color:{accent}; margin-top:0; margin-bottom:12px;">',
                       match[1], count=1)
        return (f'<table width="100%" border="0" cellspacing="0" cellpadding="12" '
                f'bgcolor="{background}"><tr><td>{title}{match[2]}</td></tr></table>'
                '<p style="margin-top:0; margin-bottom:8px;"></p>')

    return heading.sub(card, markup)


class ReadingReportBrowser(MarkdownBrowser):
    def _replace_html(self, text):
        super()._replace_html(report_cards(text))

        def visit(frame):
            for child in frame.childFrames():
                if isinstance(child, QTextTable):
                    fmt = child.format()
                    fmt.setWidth(QTextLength(QTextLength.Type.PercentageLength, 100))
                    fmt.setAlignment(Qt.AlignmentFlag.AlignLeft)
                    if child.columns() > 1:
                        # Keep tables within the reading column, including long labels.
                        weights = []
                        for column in range(child.columns()):
                            values = []
                            for row in range(child.rows()):
                                cell = child.cellAt(row, column)
                                cursor = cell.firstCursorPosition()
                                cursor.setPosition(cell.lastCursorPosition().position(),
                                                   cursor.MoveMode.KeepAnchor)
                                values.append(len(cursor.selectedText()))
                            weights.append(max(6, min(30, max(values, default=6))))
                        total = sum(weights)
                        fmt.setColumnWidthConstraints([
                            QTextLength(QTextLength.Type.PercentageLength, 100 * value / total)
                            for value in weights])
                    child.setFormat(fmt)
                visit(child)
        visit(self.document().rootFrame())
