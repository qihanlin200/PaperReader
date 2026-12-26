"""Read-only OpenAPI definitions and GET results shared by the tool editor and library."""
from PySide6.QtCore import QRegularExpression, Qt, QTimer
from PySide6.QtGui import QColor, QFontDatabase, QSyntaxHighlighter, QTextOption
from PySide6.QtWidgets import (QApplication, QDialog, QFrame, QHBoxLayout, QPlainTextEdit,
                               QVBoxLayout)

from .capability_widgets import action, label, skill_heading
from .theme import theme_color, theme_css
from .typography import pixels
from .work_rail import menu_symbol_icon


class JsonColors(QSyntaxHighlighter):
    tokens = QRegularExpression(r'("(?:[^"\\]|\\.)*")(\s*:)?|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)|\b(true|false|null)\b')

    def __init__(self, document):
        super().__init__(document)
        self.key = QColor(theme_color("#86c6ff"))
        self.string = QColor(theme_color("#70dec5"))
        self.literal = QColor(theme_color("#efbd74"))

    def highlightBlock(self, text):
        if len(text) > 4096:
            return
        tokens = self.tokens.globalMatch(text)
        while tokens.hasNext():
            match = tokens.next()
            if match.hasCaptured(1):
                color = self.key if match.hasCaptured(2) else self.string
                self.setFormat(match.capturedStart(), match.capturedLength(1), color)
            else:
                self.setFormat(match.capturedStart(), match.capturedLength(), self.literal)


class PayloadView(QFrame):
    """Keep the complete payload for copying and opening outside the compact preview."""
    def __init__(self, title, *, expanded=False):
        super().__init__()
        self.title = title
        self.expanded = expanded
        self.data = ""
        self.setObjectName("ToolPayload")
        families = QFontDatabase.families()
        family = next((f for f in ("Menlo", "Consolas", "DejaVu Sans Mono") if f in families),
                      QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family())
        self.setStyleSheet(theme_css("""
            QFrame#ToolPayload { background:#0a111b; border:1px solid #30465c; border-radius:10px; }
            QPlainTextEdit#ToolCode { background:#0a111b; color:#d1ddeb; border:none; padding:4px 8px;
                font-family:"%s"; }
            QFrame#ToolDivider { background:#293f53; border:none; }
            QPushButton#ToolViewAction { background:transparent; color:#b5cde1; border:none; padding:3px 6px; }
            QPushButton#ToolViewAction:hover, QPushButton#ToolViewAction:focus { background:#20354a; color:#66ddda; }
            QPushButton#ToolViewAction:disabled { color:#7b8d9d; }
        """ % family))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 10)
        layout.setSpacing(5)
        bar = QHBoxLayout()
        bar.setContentsMargins(6, 0, 0, 0)
        bar.setSpacing(6)
        bar.addWidget(skill_heading(title))
        self.status = label("", "color:#66ddda;")
        bar.addWidget(self.status)
        bar.addStretch()
        self.copy = action("复制", self.copy_data, icon="copy")
        self.zoom = action("放大", self.open_full, icon="expand")
        for button in (self.copy, self.zoom):
            button.setObjectName("ToolViewAction")
            button.setAutoDefault(False)
            bar.addWidget(button)
        self.zoom.setVisible(not expanded)
        layout.addLayout(bar)
        divider = QFrame()
        divider.setObjectName("ToolDivider")
        divider.setFixedHeight(1)
        layout.addWidget(divider)
        self.empty = QFrame()
        empty = QVBoxLayout(self.empty)
        empty.setContentsMargins(32, 0, 32, 0)
        empty.setSpacing(12)
        empty.addStretch()
        icon = label("")
        icon.setPixmap(menu_symbol_icon("code-monitor", color="#66ddda", size=42).pixmap(42, 42))
        empty.addWidget(icon, 0, Qt.AlignmentFlag.AlignHCenter)
        self.hint = label("", "color:#a6b8ce;", wrap=True)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty.addWidget(self.hint)
        empty.addStretch()
        layout.addWidget(self.empty, 1)
        self.editor = QPlainTextEdit()
        self.editor.setObjectName("ToolCode")
        self.editor.setAccessibleName(title)
        self.editor.setReadOnly(True)
        self.editor.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.addWidget(self.editor, 1)
        self.colors = JsonColors(self.editor.document())
        self.reset_copy = QTimer(self)
        self.reset_copy.setSingleShot(True)
        self.reset_copy.timeout.connect(lambda: self.copy.setText("复制"))

    def display(self, data, *, is_json=True, status="", hint=""):
        self.data, self.is_json = data, is_json
        self.status.setText(status)
        self.copy.setEnabled(bool(data))
        self.zoom.setEnabled(bool(data))
        self.copy.setText("复制")
        text = data
        if not self.expanded and len(text) > 16000:
            text = text[:16000] + "\n… 放大查看完整内容"
        self.colors.setDocument(self.editor.document() if is_json and len(text) <= 256000 else None)
        scroll = self.editor.verticalScrollBar()
        position = scroll.value()
        self.hint.setText(hint)
        self.empty.setVisible(not data)
        self.editor.setVisible(bool(data))
        self.editor.setPlainText(text)
        scroll.setValue(position)

    def copy_data(self):
        QApplication.clipboard().setText(self.data)
        self.copy.setText("已复制")
        self.reset_copy.start(1500)

    def open_full(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(self.title)
        dialog.setSizeGripEnabled(True)
        size = self.screen().availableGeometry()
        dialog.resize(min(pixels(960), int(size.width() * .9)), min(pixels(730), int(size.height() * .86)))
        layout = QVBoxLayout(dialog)
        view = PayloadView(self.title, expanded=True)
        view.display(self.data, is_json=self.is_json, status=self.status.text())
        layout.addWidget(view)
        close = action("关闭", dialog.accept)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        dialog.exec()
        dialog.deleteLater()
